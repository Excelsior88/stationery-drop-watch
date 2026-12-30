"""Fixes from the Nov 29, 2026 site audit (owner yes t2180u).

- /shop shows each Etsy card's regular price, with no discount line.
- The Print Drop card says "custom planner pages".
- The two dead Blesket Leuchtturm links are gone; Blesket stays link-only with its other links.
- The Teachers Pay Teachers ItemList has no Product items (the page shows no prices).
- The /for-shops User-Agent keeps its email literal (Cloudflare email obfuscation off).
- No site/CNAME; TpT images and the favicon get the one-day cache.
"""
import json
import re
import unittest
from pathlib import Path

import scripts.build_site as site

ROOT = Path(__file__).resolve().parents[1]
DEAD_BLESKET = (
    "https://blesket.com/products/leuchtturm1917-hardcover-notebook-dotted-120g-edition-medium-black",
    "https://blesket.com/products/leuchtturm1917-a5-bullet-journal-edition-2-black",
)


def shop_doc():
    fname, doc = site.build_shop()
    site.guard_release(fname + "index.html", doc)
    return doc


class ShopPriceLine(unittest.TestCase):
    def test_etsy_cards_send_people_to_etsy_for_the_price(self):
        # Dec 12, 2026 (owner): no static dollar prices on /shop, Amazon or Etsy.
        doc = shop_doc()
        self.assertNotIn("Cyber", doc)
        self.assertNotIn("% off", doc)
        self.assertNotIn("<strong>$", doc)
        self.assertEqual(doc.count("See price on Etsy"), len([i for i in site.etsy_listings() if site.etsy_listing_url(i)]))


class PrintDropWording(unittest.TestCase):
    def test_card_says_custom_planner_pages(self):
        self.assertIn("custom planner pages", site.PRINT_DROP_COPY["body"])
        home = site.build_index()
        shop = shop_doc()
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
        self.assertNotIn("id-token", check["jobs"]["check"]["permissions"])
        self.assertEqual(check["jobs"]["check"]["permissions"]["contents"], "write")
        self.assertEqual(check["jobs"]["test"]["permissions"]["contents"], "read")
        cf_src = (ROOT / ".github/workflows/cloudflare-pages.yml").read_text()
        cf = yaml.safe_load(cf_src)
        self.assertRegex(cf["env"]["WRANGLER_VERSION"], r"^4\.\d+\.\d+$")
        self.assertNotIn("wrangler@4 ", cf_src)
        self.assertEqual(cf_src.count('wrangler@"$WRANGLER_VERSION"'), 1)
        self.assertNotIn("pages project create", cf_src)
        for wf in (ROOT / ".github/workflows").glob("*.yml"):
            for uses in re.findall(r"uses:\s*(\S+)", wf.read_text()):
                if wf.name == "check-and-deploy.yml" and uses == "./.github/workflows/cloudflare-pages.yml":
                    # GitHub pins a local reusable workflow to the calling commit.
                    continue
                self.assertRegex(uses, r"@[0-9a-f]{40}$", (wf.name, uses))
