"""Fixes from the Nov 29, 2026 site audit (owner yes t2180u).

- /shop drops the Etsy sale line after GIFT_SALE_ENDS (US Eastern), like the gift guide.
- The Print Drop card says "custom planner pages".
- The two dead Blesket Leuchtturm links are gone; Blesket stays link-only with its other links.
- The Teachers Pay Teachers ItemList has no Product items (the page shows no prices).
- The /for-shops User-Agent keeps its email literal (Cloudflare email obfuscation off).
- No site/CNAME; TpT images and the favicon get the one-day cache.
"""
import datetime as dt
import json
import re
import unittest
from pathlib import Path
from unittest import mock

import scripts.build_site as site

ROOT = Path(__file__).resolve().parents[1]
DEAD_BLESKET = (
    "https://blesket.com/products/leuchtturm1917-hardcover-notebook-dotted-120g-edition-medium-black",
    "https://blesket.com/products/leuchtturm1917-a5-bullet-journal-edition-2-black",
)


def shop_on(day):
    with mock.patch.object(site, "gift_today", lambda: day):
        fname, doc = site.build_shop()
        site.guard_release(fname + "index.html", doc)
        return doc


class ShopSaleLineEnds(unittest.TestCase):
    def test_shown_through_the_last_sale_day(self):
        for day in (dt.date(2026, 11, 29), site.GIFT_SALE_ENDS):
            doc = shop_on(day)
            self.assertIn(site.ETSY_PRICE[1], doc, day)

    def test_gone_the_day_after(self):
        for day in (site.GIFT_SALE_ENDS + dt.timedelta(days=1), dt.date(2027, 1, 15)):
            doc = shop_on(day)
            self.assertNotIn(site.ETSY_PRICE[1], doc, day)
            self.assertNotIn("Cyber sale", doc, day)
            self.assertNotIn("% off", doc, day)
            # every published Etsy card still shows its own regular price
            for item in site.etsy_listings():
                if site.etsy_listing_url(item):
                    self.assertIn(f"<strong>{item.get('price', site.ETSY_PRICE[0])}</strong> "
                                  f'<span class="muted small">Regular price</span>', doc)

    def test_shop_and_gift_guide_use_the_same_window(self):
        for day, running in ((site.GIFT_SALE_ENDS, True), (site.GIFT_SALE_ENDS + dt.timedelta(days=1), False)):
            with mock.patch.object(site, "gift_today", lambda: day):
                self.assertEqual(site.etsy_sale_running(), running)
                self.assertEqual(bool(site.gift_sale_note()), running)

    def test_the_date_is_us_eastern(self):
        # 03:30 UTC on Dec 2 is still Dec 1 in New York: the line stays until Eastern midnight.
        late = dt.datetime(2026, 12, 2, 3, 30, tzinfo=dt.timezone.utc)
        self.assertEqual(late.astimezone(site.ET).date(), site.GIFT_SALE_ENDS)


class PrintDropWording(unittest.TestCase):
    def test_card_says_custom_planner_pages(self):
        self.assertIn("custom planner pages", site.PRINT_DROP_COPY["body"])
        home = site.build_index()
        shop = shop_on(dt.date(2026, 11, 29))
        for doc in (home, shop):
            self.assertIn("A little studio for custom planner pages you make yourself and print at home.", doc)


class DeadBlesketLinks(unittest.TestCase):
    def test_removed_but_blesket_stays_link_only(self):
        stores = json.loads((ROOT / "stores.json").read_text())
        blesket = next(s for s in stores["stores"] if s["id"] == "blesket")
        self.assertTrue(blesket["link_only"])
        urls = [p.get("url") for p in blesket["products"]]
        for dead in DEAD_BLESKET:
            self.assertNotIn(dead, urls)
        self.assertIn("https://blesket.com/products/leuchtturm1917-medium-a5-hardcover-notebook-dotted-1?variant=39302362628130", urls)
        self.assertGreater(len(urls), 10)

    def test_no_page_links_them(self):
        for page in (ROOT / "site").rglob("*.html"):
            doc = page.read_text()
            for dead in DEAD_BLESKET:
                self.assertNotIn(dead, doc, page)


class TptStructuredData(unittest.TestCase):
    def test_item_list_has_no_product_items(self):
        doc = site.build_tpt_page()[1]
        blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S)]
        lists = [b for b in blocks if b.get("@type") == "ItemList"]
        self.assertEqual(len(lists), 1)
        items = lists[0]["itemListElement"]
        self.assertEqual(len(items), len(site.TPT_PRODUCTS))
        self.assertNotIn('"Product"', json.dumps(blocks))
        self.assertNotIn("offers", json.dumps(blocks))
        for i, (item, p) in enumerate(zip(items, site.TPT_PRODUCTS)):
            self.assertEqual(item["@type"], "ListItem")
            self.assertEqual(item["position"], i + 1)
            self.assertEqual(item["url"], p["url"])
            self.assertEqual(item["name"], p["title"])


class SmallFixes(unittest.TestCase):
    def test_for_shops_user_agent_is_not_obfuscated(self):
        doc = site.build_for_shops()[1]
        code = f"<code>{site.E(site.CHECKER_UA)}</code>"
        self.assertIn(f"<!--email_off-->{code}<!--/email_off-->", doc)

    def test_no_cname_file(self):
        src = (ROOT / "scripts/build_site.py").read_text()
        self.assertNotIn('(SITE / "CNAME").write_text', src)
        self.assertFalse((ROOT / "site/CNAME").exists())

    def test_tpt_images_and_favicon_cached_a_day(self):
        headers = (ROOT / "cloudflare/_headers").read_text()
        for rule in ("/assets/tpt/*", "/favicon.ico"):
            self.assertIn(f"{rule}\n  Cache-Control: public, max-age=86400\n", headers)


if __name__ == "__main__":
    unittest.main()


class WorkflowHygiene(unittest.TestCase):
    def test_no_oidc_token_and_pinned_wrangler(self):
        import yaml
        check = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
        self.assertNotIn("id-token", check["permissions"])
        self.assertEqual(check["permissions"]["contents"], "write")
        cf_src = (ROOT / ".github/workflows/cloudflare-pages.yml").read_text()
        cf = yaml.safe_load(cf_src)
        self.assertRegex(cf["env"]["WRANGLER_VERSION"], r"^4\.\d+\.\d+$")
        self.assertNotIn("wrangler@4 ", cf_src)
        self.assertEqual(cf_src.count('wrangler@"$WRANGLER_VERSION"'), 3)
        for wf in (ROOT / ".github/workflows").glob("*.yml"):
            for uses in re.findall(r"uses:\s*(\S+)", wf.read_text()):
                self.assertRegex(uses, r"@[0-9a-f]{40}$", (wf.name, uses))
