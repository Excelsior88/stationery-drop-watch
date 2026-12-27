"""Dec 26, 2026: Tomoe River notebooks from Sterling Ink, Aura Estelle and Wonderland 222.

These sit on Everyday notebooks, not the indie planner tracker. No new shops.
Aura Pocket and A6 are tracked per color because those named variants disagree.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"

STERLING_URLS = [
    "https://sterling-ink.com/products/a6-260-page-grid-notebooks-ready-to-ship",
    "https://sterling-ink.com/products/weeks-size-260-page-grid-notebooks",
    "https://sterling-ink.com/products/n1-260-page-grid-notebook",
    "https://sterling-ink.com/products/passport-260-page-grid-notebooks-without-page-numbers",
    "https://sterling-ink.com/products/passport-272-page-grid-notebook",
    "https://sterling-ink.com/products/passport-520-page-grid-notebook",
    "https://sterling-ink.com/products/a6-520-page-grid-notebook",
    "https://sterling-ink.com/products/a6-272-page-grid-notebook",
    "https://sterling-ink.com/products/n2-520-page-grid-notebook",
    "https://sterling-ink.com/products/n2-272-page-grid-notebook",
    "https://sterling-ink.com/products/n1-272-page-grid-notebook",
    "https://sterling-ink.com/products/n1-520-page-grid-notebook",
    "https://sterling-ink.com/products/n1-520-page-lined-notebook",
    "https://sterling-ink.com/products/n1-272-page-lined-notebook",
    "https://sterling-ink.com/products/b6-slim-jibun-techo-mini-size-520-page-grid-notebook",
    "https://sterling-ink.com/products/b6-slim-jibun-techo-mini-size-272-page-grid-notebook",
    "https://sterling-ink.com/products/b6-520-page-lined-notebook",
    "https://sterling-ink.com/products/b6-272-page-lined-notebook",
    "https://sterling-ink.com/products/b6-520-page-grid-notebook",
    "https://sterling-ink.com/products/b6-272-page-grid-notebook",
    "https://sterling-ink.com/products/b6-260-page-grid-notebook-without-page-numbers",
    "https://sterling-ink.com/products/pocket-520-page-lined-notebook",
    "https://sterling-ink.com/products/pocket-272-page-lined-notebook",
    "https://sterling-ink.com/products/pocket-520-page-grid-notebook",
    "https://sterling-ink.com/products/pocket-272-page-grid-notebook",
    "https://sterling-ink.com/products/a5-slim-272-page-grid-notebook-1",
    "https://sterling-ink.com/products/a5-slim-520-page-grid-notebook",
    "https://sterling-ink.com/products/a5-520-page-grid-notebook",
    "https://sterling-ink.com/products/a5-520-page-lined-notebook",
    "https://sterling-ink.com/products/a5-272-page-lined-notebooks",
    "https://sterling-ink.com/products/a5-272-page-grid-notebooks",
    "https://sterling-ink.com/products/a5-260-page-grid-notebooks-without-page-numbers",
    "https://sterling-ink.com/products/b5-520-page-grid-notebooks-with-page-numbers-1",
    "https://sterling-ink.com/products/b5-272-page-grid-notebooks-with-page-numbers-1",
]
AURA_URLS = [
    "https://www.auraestelle.com/products/simple-grid-companion-planner-weeks",
    "https://www.auraestelle.com/products/simple-grid-companion-planner-pocket",
    "https://www.auraestelle.com/products/simple-grid-companion-planner-a6",
    "https://www.auraestelle.com/products/simple-grid-companion-planner-b6",
    "https://www.auraestelle.com/products/simple-grid-companion-planner-standard",
    "https://www.auraestelle.com/products/companion-plus-planner-b6",
    "https://www.auraestelle.com/products/companion-plus-planner-a5",
]
W222_URLS = [
    "https://wonderland222.com/products/w1-notebook-2027-edition-grid-96",
    "https://wonderland222.com/products/a6-notebook-2027-edition-trp-sanzen-grid-96",
    "https://wonderland222.com/products/a6-notebook-2027-edition-grid-368",
    "https://wonderland222.com/products/b6-notebook-2027-edition-grid-192",
    "https://wonderland222.com/products/b6-notebook-2027-edition-grid-368",
    "https://wonderland222.com/products/a5-notebook-2027-edition-grid-192",
    "https://wonderland222.com/products/a5-notebook-2027-edition-368",
]
SHOPS = {"sterlingink", "auraestelle", "wonderland222"}
BRANDS = {"sterling-ink", "aura-estelle", "wonderland-222"}
# Live checker rows may be "unknown" after a transient shop blip; that is a valid recorded status.
LIVE_STATUSES = {"in_stock", "preorder", "coming_soon", "sold_out", "unknown"}


class EverydayIndieTomoeNotebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.canon = {c["id"]: c for c in cls.cfg["canonical"]}
        cls.rows = [(s, p) for s in cls.cfg["stores"] for p in s["products"]
                    if p.get("section") == "everyday" and s["id"] in SHOPS]
        cls.stock = {p["url"]: p for p in json.loads((ROOT / "data" / "stock.json").read_text())["products"]}
        cls.by_id = {s["id"]: s for s in cls.cfg["stores"]}

    def test_forty_eight_notebooks_on_existing_official_stores(self):
        self.assertEqual({s["id"] for s, _ in self.rows}, SHOPS)
        bases = {p["url"].split("?")[0] for _, p in self.rows}
        self.assertEqual(bases, set(STERLING_URLS + AURA_URLS + W222_URLS))
        self.assertEqual(len(STERLING_URLS), 34)
        self.assertEqual(len(AURA_URLS), 7)
        self.assertEqual(len(W222_URLS), 7)
        brands = {self.canon[p["canonical"]]["brand"] for _, p in self.rows}
        self.assertEqual(brands, BRANDS)
        for s, p in self.rows:
            c = self.canon[p["canonical"]]
            self.assertEqual(c["section"], "everyday")
            self.assertEqual(p["section"], "everyday")
            self.assertIn(p["url"], self.stock)
            self.assertIn(self.stock[p["url"]]["status"], LIVE_STATUSES, p["url"])
            self.assertEqual(self.stock[p["url"]]["section"], "everyday")
        self.assertEqual(len(self.cfg["stores"]), 40)
        self.assertEqual([s["id"] for s in self.cfg["stores"] if s.get("link_only")],
                         ["kinousa", "kinosg", "blesket", "milligram", "notebooktherapy"])

    def test_planner_tracker_still_has_only_planner_rows_for_these_stores(self):
        tomoe = [p for s in self.cfg["stores"] if s["id"] in SHOPS for p in s["products"] if p.get("section") == "tomoe"]
        self.assertTrue(tomoe)
        self.assertTrue(all(p["type"] in {"Planner", "Planner set"} for p in tomoe))
        page = (SITE / "tomoe-river-planners" / "index.html").read_text()
        for url in STERLING_URLS + W222_URLS:
            self.assertNotIn(url, page)
        everyday = (SITE / "everyday-notebooks" / "index.html").read_text()
        self.assertIn('id="brand-sterling-ink"', everyday)
        self.assertIn('id="brand-aura-estelle"', everyday)
        self.assertIn('id="brand-wonderland-222"', everyday)
        self.assertIn("Add to watchlist", everyday)
        for cid in ("si-nb-a6-260-grid", "ae-nb-simple-grid-pocket", "w222-nb-2027-a5-grid-368"):
            self.assertIn(f'data-alert-item="{cid}"', everyday)
        home = (SITE / "index.html").read_text()
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", home)
        self.assertEqual(everyday.count("kit-signup-form"), 1)

    def test_aura_disagreeing_colors_are_tracked_per_variant(self):
        aura = [p for s, p in self.rows if s["id"] == "auraestelle"]
        pocket = [p for p in aura if p["canonical"] == "ae-nb-simple-grid-pocket"]
        a6 = [p for p in aura if p["canonical"] == "ae-nb-simple-grid-a6"]
        self.assertEqual(len(pocket), 2)
        self.assertEqual(len(a6), 2)
        for p in pocket + a6:
            self.assertIn("variant_id", p)
            self.assertEqual(p["url"].split("?variant=")[1], str(p["variant_id"]))


if __name__ == "__main__":
    unittest.main()
