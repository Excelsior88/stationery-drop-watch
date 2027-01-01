"""Dec 12, 2026: Bosc Paper Supply Co. (Midland, Texas), authorized Archer and Olive and Leuchtturm1917 retailer. Written approval from the shop, Dec 12, 2026. See docs/bosc-paper-supply-2026-12-12.md."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Live checker rows may be "unknown" after a transient shop blip; that is a valid recorded status.
LIVE_STATUSES = {"in_stock", "preorder", "coming_soon", "sold_out", "unknown"}


class BoscPaperSupplyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.stock = {p["url"]: p for p in json.loads((ROOT / "data" / "stock.json").read_text())["products"]}
        cls.canon = {c["id"]: c for c in cls.cfg["canonical"]}
        cls.shop = next(s for s in cls.cfg["stores"] if s["id"] == "bosc")

    def test_shop_entry(self):
        s = self.shop
        self.assertEqual(s["name"], "Bosc Paper Supply Co.")
        self.assertEqual(s["url"], "https://boscpapersupplyco.com/")
        self.assertEqual(s["platform"], "shopify")
        self.assertFalse(s.get("link_only"))
        self.assertNotIn("LLC", s["name"] + s["note"])
        self.assertIn("Authorized", s["note"])
        self.assertIs(s.get("partner_priority"), True)  # reached out to us (owner t3019u, Dec 12, 2026)

    def test_partner_named_on_transparency_and_first_within_status(self):
        import re
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import build_site as site
        self.assertIn("bosc", site.PRIORITY_SHOPS)
        doc = (ROOT / "site" / "transparency" / "index.html").read_text()
        self.assertIn("Bosc Paper Supply Co. and Laywine&#x27;s", doc)
        # Leuchtturm1917 dotted design page: within in-stock rows, Bosc comes before the other shops
        page = (ROOT / "site" / "dot-grid-journal-restock-tracker" / "leuchtturm1917-hardcover-a5-dotted" / "index.html").read_text()
        for body in re.findall(r"<tbody>(.*?)</tbody>", page, re.S):
            stores = re.findall(r'<tr data-store="([^"]+)" data-status="in_stock"', body)
            if "bosc" in stores:
                self.assertEqual(stores[0], "bosc")
        design = next(d for d in site.DESIGNS if d["slug"] == "leuchtturm1917-hardcover-a5-dotted")
        expected = sum(r["store_id"] == "bosc" and r["status"] == "in_stock" and not r.get("gone_confirmed")
                       for r in site.design_listings(design))
        self.assertEqual(page.count('data-store="bosc" data-status="in_stock"'), expected)

    def test_all_29_products_are_checked_per_variant(self):
        # Field Notes rows (Dec 12, 2026) are covered by test_field_notes_dec12.py; these are the dot grid and Leuchtturm rows.
        rows = [p for p in self.shop["products"] if p.get("section") != "fieldnotes"]
        self.assertEqual(len({p["url"].split("?")[0] for p in rows}), 29)
        self.assertEqual(len(rows), 47)
        for p in rows:
            self.assertTrue(p["url"].startswith("https://boscpapersupplyco.com/products/"), p["url"])
            self.assertIn(p["canonical"], self.canon)
            self.assertIn(self.canon[p["canonical"]]["brand"], {"archerandolive", "leuchtturm1917"})
            self.assertIn(p["url"], self.stock)
            self.assertIn(self.stock[p["url"]]["status"], LIVE_STATUSES, p["url"])

    def test_no_designphil(self):
        blob = json.dumps(self.shop)
        for word in ("MIDORI", "Midori", "Traveler", "Designphil"):
            self.assertNotIn(word, blob)


if __name__ == "__main__":
    unittest.main()
