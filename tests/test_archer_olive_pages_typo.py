"""Archer and Olive's "192 Pags" variant title is shown as "192 Pages".

The shop's own product .js still says "Pags" (checked Dec 14, 2026). The checker
matches the row by variant id, then stores that shop title. Display cleaning
fixes the pages. Changing the stored title does not change the stock match.
"""
import json
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_site as site
import checker

ROOT = Path(__file__).resolve().parents[1]
DOT = "https://www.archerandolive.com/products/the-writers-desk-notebook?variant=48547990110363"
BLANK = "https://www.archerandolive.com/products/the-writers-desk-notebook?variant=48547990143131"
VID = 48547990110363


class ArcherOlivePagesTypoTests(unittest.TestCase):
    def test_source_titles_say_pages_and_display_corrects_the_shop_title(self):
        stores = json.loads((ROOT / "stores.json").read_text())
        titles = [p.get("source_title") or "" for store in stores["stores"] if store["id"] == "archerolive" for p in store["products"]]
        self.assertNotIn("192 Pags", "\n".join(titles))
        self.assertIn("The Writer's Desk | Notebook · A5: 192 Pages / Dot Grid", titles)
        self.assertIn("The Writer's Desk | Notebook · A5: 192 Pages / Blank", titles)
        raw = json.loads((ROOT / "data" / "stock.json").read_text())
        by_url = {row["url"]: row for row in raw["products"]}
        self.assertIn("192 Pags", by_url[DOT]["title"])
        self.assertIn("192 Pags", by_url[BLANK]["title"])
        shown = {row["url"]: row["title"] for row in site.stock["products"] if row["url"] in (DOT, BLANK)}
        self.assertEqual(shown[DOT], "The Writer's Desk | Notebook · A5: 192 Pages / Dot Grid")
        self.assertEqual(shown[BLANK], "The Writer's Desk | Notebook · A5: 192 Pages / Blank")

    def test_checker_matches_the_variant_id_not_the_title(self):
        js = {"title": "The Writer's Desk | Notebook", "tags": [], "variants": [{
            "id": VID, "title": "A5: 192 Pags / Dot Grid", "public_title": "A5: 192 Pags / Dot Grid",
            "available": False, "option1": "A5: 192 Pags", "option2": "Dot Grid",
        }]}
        status, available, total, title = checker.classify_shopify_variant(js, VID)
        self.assertEqual((status, available, total), ("sold_out", 0, 1))
        self.assertIn("192 Pags", title)
        self.assertIsNone(checker.classify_shopify_variant(js, VID + 1))
        self.assertEqual(site.display_title(title), title.replace("192 Pags", "192 Pages"))

    def test_tracker_pages_show_pages(self):
        groups = {g["slug"]: g for g in site.GROUPS}
        for slug in (site.DOTGRID_SLUG, site.AO_SLUG, site.EVERYDAY_SLUG):
            doc = site.build_group(groups[slug], None)[1]
            self.assertNotIn("192 Pags", doc, slug)
        everyday_brand = site.build_everyday_brand("archerandolive")[1]
        self.assertNotIn("192 Pags", everyday_brand)
        self.assertIn("192 Pages", site.build_group(groups[site.DOTGRID_SLUG], None)[1])
        self.assertIn("192 Pages", site.build_group(groups[site.AO_SLUG], None)[1])
        self.assertIn("192 Pages", everyday_brand)
        self.assertIn(DOT, site.build_group(groups[site.DOTGRID_SLUG], None)[1])
        self.assertIn(BLANK, everyday_brand)


if __name__ == "__main__":
    unittest.main()
