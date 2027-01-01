"""The checker still records Shopify prices (USD shops only); the holiday gift guide shows none of them.

Owner decision Dec 10, 2026: no prices on the gift guide. These tests pin both halves: the checker keeps
recording price data, and the guide never renders it.
"""
import copy
import html
import re
import unittest
from unittest import mock

import scripts.build_site as site
import scripts.checker as checker

MOOMIN = "Weeks, Moomin: At the Table (English)"


def text(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def row(doc, name):
    table = doc[doc.index('<h2 id="prices">'):doc.index('<h2 id="hobonichi">')]
    return text(next(r for r in table.split("<tr>") if html.escape(name) in r or name in r))


def fixture(canonical, status="in_stock", prices=None, currency="USD"):
    """stock.json copy: every listing of one canonical gets status; prices maps store_id -> cents."""
    data = copy.deepcopy(site.stock)
    for p in data["products"]:
        for k in ("price_cents", "price_max_cents", "currency"):
            p.pop(k, None)
        if p.get("canonical") == canonical:
            p["status"] = status
            if prices and p["store_id"] in prices:
                p.update(currency=currency, price_cents=prices[p["store_id"]])
    return data


def render(data):
    with mock.patch.object(site, "stock", data):
        return site.build_gift_guide()[1]


class _Resp:
    def __init__(self, js, ok=True):
        self.js, self.ok, self.status_code = js, ok, 200 if ok else 404
        self.headers = {"content-type": "application/json"}
        self.text = ""
    def json(self):
        return self.js


class CheckerRecordsPrices(unittest.TestCase):
    PRODUCT = {"handle": "w", "title": "Weeks", "available": True, "variants": [
        {"id": 1, "title": "A5", "available": True, "price": 3700},
        {"id": 2, "title": "B5", "available": False, "price": 4200},
        {"id": 3, "title": "A6", "available": True, "price": 3100}]}

    def store(self, **p):
        return {"id": "s", "name": "Shop", "url": "https://shop.example/", "platform": "shopify",
                "products": [dict(canonical="c", label="L", type="Weeks", url="https://shop.example/products/w", **p)]}

    def run_store(self, store, currency):
        product = self.PRODUCT

        class Host:
            def __init__(self, base):
                pass
            def get(self, url, check_robots=True):
                return _Resp({"currency": currency} if url.endswith("/meta.json") else product)

        with mock.patch.object(checker, "Host", Host):
            return checker.check_shopify_store(store)[0]

    def test_price_comes_from_the_same_product_data(self):
        self.assertEqual(checker.shopify_price(self.PRODUCT), (3100, 3700))  # available variants only
        self.assertEqual(checker.shopify_price(self.PRODUCT, 2), (4200, 4200))  # the tracked variant
        self.assertIsNone(checker.shopify_price({"variants": [{"id": 1, "price": None}]}))

    def test_usd_shop_records_price(self):
        rec = self.run_store(self.store(), "USD")
        self.assertEqual((rec["currency"], rec["price_cents"], rec["price_max_cents"]), ("USD", 3100, 3700))
        rec = self.run_store(self.store(variant_id=1), "USD")
        self.assertEqual(rec["price_cents"], 3700)
        self.assertNotIn("price_max_cents", rec)

    def test_non_usd_or_unknown_currency_records_no_price(self):
        for cur in ("CAD", "GBP", None):
            rec = self.run_store(self.store(), cur)
            self.assertNotIn("price_cents", rec, cur)
            self.assertNotIn("currency", rec, cur)


def stock_rows(doc):
    """Visible text of each row of the stock table, from its heading to the next section."""
    table = doc[doc.index('<h2 id="prices">'):doc.index('<h2 id="hobonichi">')]
    return [text(r) for r in table.split("<tr>")[1:]]


class GuideShowsNoPrices(unittest.TestCase):
    """Owner decision Dec 10, 2026: the gift guide shows no prices, whatever the checker recorded."""

    def shops(self):
        return sorted({p["store_id"] for p in site.stock["products"] if p.get("canonical") == "weeks-moomin-table"})

    def test_recorded_prices_are_not_rendered(self):
        data = fixture("weeks-moomin-table", prices={s: 3800 + i for i, s in enumerate(self.shops())})
        doc = render(data)
        self.assertNotRegex(text(doc), r"[$£€¥]\s?\d")
        self.assertNotIn("38.00", doc)
        self.assertIn(MOOMIN, row(doc, MOOMIN))

    def test_table_has_only_gift_and_stock_columns(self):
        doc = render(fixture("weeks-moomin-table"))
        table = doc[doc.index('<h2 id="prices">'):doc.index('<h2 id="hobonichi">')]
        self.assertIn("<th>Gift</th><th>Stock</th></tr>", table)
        self.assertNotIn("Price", table.replace('id="prices"', ""))
        self.assertTrue(all(r.count("</td>") == 2 for r in table.split("<tr>")[2:]))

    def test_checked_time_is_shown(self):
        doc = render(fixture("weeks-moomin-table"))
        self.assertIn("Stock checked " + site.time_tag(site.stock["run_finished"]), doc)


class EtsyPrintableRows(unittest.TestCase):
    def html(self, listings=None):
        if listings is not None:
            with mock.patch.object(site, "etsy_listings", lambda: listings):
                return site.build_gift_guide()[1]
        return site.build_gift_guide()[1]

    def test_printable_rows_exist_without_prices(self):
        happy = next(e for e in site.etsy_listings() if e.get("id") == "happy-mail")
        doc = self.html()
        rows = stock_rows(doc)
        printable = next(r for r in rows if "Our printables" in r)
        happy_row = next(r for r in rows if happy["title"] in r)
        for r in (printable, happy_row):
            self.assertIn("Instant download on Etsy", r)
            self.assertNotRegex(r, r"\d")
        self.assertNotIn("% off", text(doc))
        self.assertNotIn("Cyber", text(doc))

    def test_a_different_listing_price_still_gets_its_own_row_with_no_price(self):
        items = [dict(e) for e in site.etsy_listings()]
        happy = next(e for e in items if e.get("id") == "happy-mail")
        happy["price"] = "$4.50"
        doc = self.html(listings=items)
        self.assertNotIn("4.50", doc)
        self.assertTrue(any(happy["title"] in r for r in stock_rows(doc)))


if __name__ == "__main__":
    unittest.main()
