"""Rhodia Goalbook (owner t2227u, Nov 29, 2026): retailer pages only, verified Rhodia retailers only.
Decision log: docs/decisions/brand-terms-rhodia-moleskine-2026-11-29.md"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402


class RhodiaGoalbookTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT / "stores.json").read_text())

    def rows(self):
        return [(s["id"], p) for s in self.cfg["stores"] for p in s["products"] if p["canonical"] == "rhodia-goalbook"]

    def test_canonical_is_dot_grid_brand_rhodia(self):
        c = next(c for c in self.cfg["canonical"] if c["id"] == "rhodia-goalbook")
        self.assertEqual((c["type"], c["brand"]), ("Dot grid notebook", "rhodia"))
        self.assertNotIn("A5", c["label"])  # Atlas's page gives no size, so we don't claim one

    def test_atlas_13_variant_rows(self):
        rows = [p for sid, p in self.rows() if sid == "atlas"]
        self.assertEqual(len(rows), 13)
        for p in rows:
            self.assertTrue(p["url"].startswith("https://www.atlasstationers.com/products/rhodia-softcover-goalbook?variant="))
            self.assertEqual(p["url"].split("?variant=")[1], str(p["variant_id"]))
            self.assertNotRegex(p["source_title"], r"Gold|Copper|Titane")  # metallic editions left out

    def test_goldspot_19_standard_a5_pages(self):
        """Owner t2232s9959 (12 colors matched to Atlas by Exaclair SKU), then t2234u/t2235u (the 7 other
        standard A5 colors Goldspot sells). No Rhodiarama metallics, no pen gift sets."""
        rows = [p for sid, p in self.rows() if sid == "goldspot"]
        self.assertEqual(len(rows), 19)
        for p in rows:
            self.assertTrue(p["url"].startswith("https://goldspot.com/products/rhodia-goalbook-"))
            self.assertNotIn("variant", p)
            self.assertRegex(p["source_title"], r"^Rhodia Goalbook A5 Dot Grid Notebook in .+ - 5\.75 x 8\.25$")
            self.assertNotRegex(p["source_title"] + p["url"], r"(?i)rhodiarama|titane|copper|gold\b|cross")
        colors = {p["source_title"].split(" in ", 1)[1].split(" - ")[0] for p in rows}
        self.assertEqual(colors, {"Iris", "Anise", "Black", "Midnight", "Orange", "Peacock", "Poppy", "Purple", "Sage",
                                  "Sapphire Blue", "Silver", "Turquoise",  # matched to Atlas
                                  "Raspberry", "Beige", "Tangerine", "Yellow", "Lilac", "Taupe", "White"})  # t2235u
        self.assertNotIn("Rosewood", colors)  # no Goldspot page

    def test_faq_and_about_list_rhodia_without_official(self):
        """Owner t2238s9987: the FAQ line and the About dot grid list include Rhodia, never marked official."""
        names = site.dotgrid_names()
        self.assertTrue(names.endswith("and Rhodia (at independent shops)"), names)
        self.assertNotIn("Rhodia (official)", names)
        self.assertEqual(names.count("(official)"), 3)  # Archer and Olive, Leuchtturm1917, Scribbles That Matter
        self.assertEqual(site.shop_names("dotgrid"), names)  # feeds the About list and the homepage FAQ line

    def test_only_verified_rhodia_retailers(self):
        self.assertEqual({sid for sid, _ in self.rows()}, {"atlas", "goldspot"})  # Dromgoole's not on Exaclair's list

    def test_dot_grid_sentence_says_two_independent_shops(self):
        listings = [{"store_id": sid, "canonical": "rhodia-goalbook"} for sid, _ in self.rows()]
        orig = site.section_products
        site.section_products = lambda sec: listings if sec == "dotgrid" else orig(sec)
        try:
            self.assertEqual(site.dotgrid_retailer_only_sentence(),
                             "We check Rhodia at 2 independent shops, not on the brand's own site.")
        finally:
            site.section_products = orig

    def test_ink_card_does_not_call_diamine_160th_limited(self):
        """Owner t2232s9959."""
        line = site.INK_HUB_LINE
        self.assertEqual(line, "Diamine Inkvent, Sailor Manyo, Wearingeul Christmas editions, Ferris Wheel Press collaborations and more, at shops on each brand's own dealer list.")
        self.assertNotIn("limited", line.lower())
        ink_names = " ".join(i["name"] for i in json.loads((ROOT / "inks.json").read_text())["inks"])
        for name in ("Diamine Inkvent", "Sailor Manyo", "Diamine 160th Anniversary"):
            self.assertIn(name, ink_names)

    def test_no_brand_site_and_no_official_claim(self):
        raw = (ROOT / "stores.json").read_text().lower()
        self.assertNotIn("rhodiapads", raw)
        self.assertNotIn("rhodia", " ".join(s["id"] + s["name"].lower() for s in self.cfg["stores"]))  # no Rhodia store entry
        self.assertIn("rhodia", site.RETAILER_ONLY_DOTGRID_BRANDS)
        self.assertNotIn("rhodia", {s.get("brand") for s in site.DOTGRID_SHOPS})
        self.assertIn("Rhodia", site.dotgrid_checked_brand_names())


if __name__ == "__main__":
    unittest.main()
