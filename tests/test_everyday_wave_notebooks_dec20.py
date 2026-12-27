"""Dec 20, 2026: Wave 1 Hobonichi notebooks and Wave 2 everyday notebook lines.

Year-round notebooks sit on Everyday notebooks, not the Hobonichi Techo tracker.
Tomoe River rows are Sanzen / Sakae TP notebooks only. Designphil brands stay off.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"

WAVE = {
    "hobo-graph-a5", "hobo-graph-a6", "hobo-lined-a5", "hobo-lined-a6", "hobo-blank-a5", "hobo-blank-a6",
    "hobo-moomin-a5", "hobo-moomin-a6",
    "stalogy-365-a5", "stalogy-half-a5",
    "mnemo-a5-lined", "tomoe-a5-plain", "yusari-a5-lined", "iroful-a5-dot", "life-a5-grid",
}
DESIGNPHIL = re.compile(r"designphil|midori|\bmd paper\b|traveler'?s company|travelers company", re.I)
# Live checker rows may be "unknown" after a transient shop blip; that is a valid recorded status.
LIVE_STATUSES = {"in_stock", "preorder", "coming_soon", "sold_out", "unknown"}


class EverydayWaveNotebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.stock = json.loads((ROOT / "data" / "stock.json").read_text())
        cls.canon = {c["id"]: c for c in cls.cfg["canonical"]}
        cls.rows = [(s, p) for s in cls.cfg["stores"] for p in s["products"] if str(p.get("canonical", "")).startswith(
            ("hobo-graph-", "hobo-lined-", "hobo-blank-", "hobo-moomin-", "hobo-kubota-", "hobo-makino-",
             "hobo-ishikawa-", "hobo-shibata-", "hobo-fireside-", "stalogy-", "mnemo-", "tomoe-", "yusari-",
             "iroful-", "life-"))]
        cls.saved = {p["url"]: p for p in cls.stock["products"]}

    def test_wave_canonicals_are_everyday(self):
        for cid in WAVE:
            c = self.canon[cid]
            self.assertEqual(c["section"], "everyday")
            self.assertTrue(c.get("brand"))

    def test_rows_are_checked_and_not_designphil(self):
        self.assertGreaterEqual(len(self.rows), 400)
        for s, p in self.rows:
            self.assertEqual(p.get("section"), "everyday")
            self.assertFalse(s.get("link_only"))
            self.assertIn(p["url"], self.saved)
            self.assertIn(self.saved[p["url"]]["status"], LIVE_STATUSES, p["url"])
            blob = " ".join([p.get("label") or "", p.get("source_title") or "", p["url"]])
            self.assertIsNone(DESIGNPHIL.search(blob), p["url"])
            if str(p.get("canonical", "")).startswith("tomoe-"):
                self.assertNotIn("papermouse", s["id"])

    def test_laywines_has_wave_coverage(self):
        lay = [p for s, p in self.rows if s["id"] == "laywines"]
        cans = {p["canonical"] for p in lay}
        for cid in ("hobo-moomin-a5", "stalogy-365-a5", "stalogy-half-a5", "mnemo-a5-lined", "yusari-a5-lined", "yusari-b5-lined"):
            self.assertIn(cid, cans)

    def test_everyday_page_lists_new_brands_and_hobonichi_tracker_does_not(self):
        page = (SITE / "everyday-notebooks" / "index.html").read_text()
        hobo = (SITE / "hobonichi-restock-tracker" / "index.html").read_text()
        for name in ("Hobonichi", "Stalogy", "Maruman Mnemosyne", "Tomoe River", "Sterling Ink", "Aura Estelle", "Wonderland 222", "Nakabayashi Yu-Sari", "Sakae Iroful", "LIFE"):
            self.assertIn(name, page)
        self.assertIn('id="brand-hobonichi"', page)
        self.assertNotIn("hobo-graph-a5", hobo)
        self.assertNotRegex(page.lower(), r"midori|traveler'?s company|designphil|bullet journal")
        home = (SITE / "index.html").read_text()
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", home)


if __name__ == "__main__":
    unittest.main()
