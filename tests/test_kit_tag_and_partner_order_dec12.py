"""Dec 12, 2026 (owner t3019u): Kit tag for the Everyday notebooks tracker, and partner shops (stores.json
"partner_priority": true) listed first within the same stock status."""
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

EVERYDAY_TAG = ("everyday-notebooks", "27283429", "Everyday notebooks")
FIELDNOTES_TAG = ("field-notes", "27299974", "Field Notes")


class EverydayKitTagTests(unittest.TestCase):
    def test_tag_is_in_the_site_list(self):
        self.assertIn(EVERYDAY_TAG, site.KIT_TAGS)
        self.assertEqual(site.SECTION_KIT_TAG["everyday"], "everyday-notebooks")
        self.assertIn(FIELDNOTES_TAG, site.KIT_TAGS)
        self.assertEqual(site.SECTION_KIT_TAG["fieldnotes"], "field-notes")
        self.assertEqual([sec for sec in site.LIVE if sec not in site.SECTION_KIT_TAG], [])
        for sec in site.LIVE + ["hobonichi"]:
            if sec in site.SECTION_KIT_TAG:
                self.assertIn(site.SECTION_KIT_TAG[sec], {s for s, _, _ in site.KIT_TAGS}, sec)

    def test_subscribe_function_allows_exactly_the_site_tags(self):
        js = (ROOT / "site/functions/api/subscribe.js").read_text()
        allowed = dict(re.findall(r'"(\d+)": "([^"]+)"', re.search(r"const TAGS = \{(.*?)\};", js).group(1)))
        self.assertEqual(allowed, {tid: name for _, tid, name in site.KIT_TAGS})

    def test_everyday_page_ticks_only_its_own_tag(self):
        doc = (ROOT / "site/everyday-notebooks/index.html").read_text()
        self.assertIn("Get an email when everyday notebooks restock", doc)
        top = doc[doc.index('id="alerts"'):doc.index("</section>", doc.index('id="alerts"'))]
        ticked = re.findall(r'value="(\d+)" id="alerts-tag-([a-z-]+)" checked>', top)
        self.assertEqual(ticked, [("27283429", "everyday-notebooks")])

    def test_every_box_offers_the_everyday_tag(self):
        doc = (ROOT / "site/index.html").read_text()
        self.assertIn('value="27283429" id="alerts-tag-everyday-notebooks" checked>', doc)
        self.assertIn('value="27299974" id="alerts-tag-field-notes" checked>', doc)
        self.assertIn('value="27864106" id="alerts-tag-tomoe-river-planners" checked>', doc)
        self.assertIn("limited-edition inks, everyday notebooks, Field Notes and Tomoe River planners", site.LIST_LINE)


def _listing(store, sid, status, label="Book"):
    return dict(store=store, store_id=sid, status=status, url=f"https://example.com/{sid}/{status}", label=label,
                title=label, type="Book", status_since="2026-12-12T12:00:00+00:00")


class PartnerOrderTests(unittest.TestCase):
    PARTNER = frozenset({"zz-partner"})
    LS = [_listing("Alpha Paper", "aa-alpha", "sold_out"), _listing("Zebra Partner", "zz-partner", "sold_out"),
          _listing("Beta Pens", "bb-beta", "in_stock"), _listing("Zebra Partner", "zz-partner", "in_stock"),
          _listing("Gamma Ink", "cc-gamma", "in_stock")]

    def order(self, html, names=("Alpha Paper", "Beta Pens", "Gamma Ink", "Zebra Partner")):
        hits = sorted((m.start(), n) for n in names for m in re.finditer(re.escape(n), html))
        return [n for _, n in hits]

    @staticmethod
    def shops(cmp_html):
        return re.findall(r'class="compare-shop"><a [^>]*>([^<]+)</a>', cmp_html)

    def test_laywines_is_a_partner_in_stores_json(self):
        cfg = json.loads((ROOT / "stores.json").read_text())
        lay = next(s for s in cfg["stores"] if s["id"] == "laywines")
        self.assertIs(lay.get("partner_priority"), True)
        self.assertIn("laywines", site.PRIORITY_SHOPS)
        for s in cfg["stores"]:
            self.assertIn(s.get("partner_priority", False), (True, False), s["id"])

    def test_status_table_partner_first_within_status_only(self):
        with mock.patch.object(site, "PRIORITY_SHOPS", self.PARTNER):
            html = site.status_rows(self.LS)
        # in stock: partner first, then the rest by name; sold out after every in-stock row, partner first again
        self.assertEqual(self.order(html), ["Zebra Partner", "Beta Pens", "Gamma Ink", "Zebra Partner", "Alpha Paper"])
        self.assertLess(html.index('data-status="in_stock"'), html.index('data-status="sold_out"'))

    def test_without_partners_order_is_by_name(self):
        with mock.patch.object(site, "PRIORITY_SHOPS", frozenset()):
            html = site.status_rows(self.LS)
        self.assertEqual(self.order(html), ["Beta Pens", "Gamma Ink", "Zebra Partner", "Alpha Paper", "Zebra Partner"])

    def test_compare_product_and_shop_table(self):
        rows = [dict(g="x", gn="Thing", p="Thing", t="Book", s=l["store"], sid=l["store_id"], st=l["status"], u=l["url"])
                for l in self.LS]
        with mock.patch.object(site, "PRIORITY_SHOPS", self.PARTNER):
            cmp_html = site.compare_product(rows)
            table = site._shop_table(self.LS)
        self.assertEqual(self.shops(cmp_html), ["Zebra Partner", "Beta Pens", "Gamma Ink", "Zebra Partner", "Alpha Paper"])
        # shop table: one row per shop, ranked by its best status; the partner leads the in-stock shops
        self.assertEqual(self.order(table)[0], "Zebra Partner")
        self.assertEqual(self.order(table)[-1], "Alpha Paper")

    def test_link_only_partner_leads_the_link_rows_but_stays_after_checked_rows(self):
        links = [_listing("Alpha Paper", "aa-alpha", "link_only"), _listing("Zebra Partner", "zz-partner", "link_only")]
        with mock.patch.object(site, "PRIORITY_SHOPS", self.PARTNER):
            html = site.link_status_rows(links)
            cmp_html = site.compare_product(
                [dict(g="x", gn="T", p="T", t="Book", s=l["store"], sid=l["store_id"], st=l["status"], u=l["url"])
                 for l in [_listing("Alpha Paper", "aa-alpha", "sold_out")] + links])
        self.assertEqual(self.order(html), ["Zebra Partner", "Alpha Paper"])
        self.assertEqual(self.shops(cmp_html), ["Alpha Paper", "Zebra Partner", "Alpha Paper"])

    def test_tracker_rows_flag_partners_and_app_js_sorts_on_it(self):
        prods = [p for p in site.stock["products"] if p["store_id"] == "laywines"][:2] + \
                [p for p in site.stock["products"] if p["store_id"] == "1101"][:1]
        self.assertTrue(prods)
        rows = site.tracker_rows(prods)
        for r in rows:
            self.assertEqual(r.get("pr"), 2 if r["sid"] == "laywines" else None, r["sid"])
        js = (ROOT / "site/assets/app.js").read_text()
        self.assertIn("(order[displayStatus(a)] - order[displayStatus(b)]) || ((b.pr || 0) - (a.pr || 0)) || a.s.localeCompare(b.s)", js)
        bosc = site.tracker_rows([p for p in site.stock["products"] if p["store_id"] == "bosc"][:1])
        self.assertEqual(bosc[0].get("pr"), 3)

    def test_transparency_explains_the_order(self):
        doc = (ROOT / "site/transparency/index.html").read_text()
        self.assertIn('id="shop-order"', doc)
        self.assertIn("Laywine&#x27;s", doc)
        self.assertIn("don&rsquo;t charge for this", doc)
        # Dec 12, 2026 (owner t3027u): reworded from "it never puts a shop above one with a better status".
        self.assertIn("in-stock shops always appear ahead of sold-out ones", doc)
        self.assertNotIn("never puts a shop above", doc)
        for page in ("faq", "about", "transparency"):
            low = (ROOT / f"site/{page}/index.html").read_text().lower()
            self.assertNotIn("alphabetical", low, page)
            self.assertNotIn("no particular order", low, page)


if __name__ == "__main__":
    unittest.main()
