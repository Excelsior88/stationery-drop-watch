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

    def test_only_atlas_13_standard_colors_variant_level(self):
        rows = self.rows()
        self.assertEqual({sid for sid, _ in rows}, {"atlas"})
        self.assertEqual(len(rows), 13)
        for _sid, p in rows:
            self.assertTrue(p["url"].startswith("https://www.atlasstationers.com/products/rhodia-softcover-goalbook?variant="))
            self.assertEqual(p["url"].split("?variant=")[1], str(p["variant_id"]))
            self.assertNotRegex(p["source_title"], r"Gold|Copper|Titane")  # metallic editions left out

    def test_no_brand_site_and_no_official_claim(self):
        raw = (ROOT / "stores.json").read_text().lower()
        self.assertNotIn("rhodiapads", raw)
        self.assertNotIn("rhodia", " ".join(s["id"] + s["name"].lower() for s in self.cfg["stores"]))  # no Rhodia store entry
        self.assertIn("rhodia", site.RETAILER_ONLY_DOTGRID_BRANDS)
        self.assertNotIn("rhodia", {s.get("brand") for s in site.DOTGRID_SHOPS})
        self.assertIn("Rhodia", site.dotgrid_checked_brand_names())


if __name__ == "__main__":
    unittest.main()
