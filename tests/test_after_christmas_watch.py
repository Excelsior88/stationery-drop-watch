"""The after-Christmas restock watch guide: all-shops framing, one signup, and freshness checks."""
import datetime as dt
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_guide_freshness", ROOT / "scripts" / "check_guide_freshness.py")
fresh = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fresh)
PAGE = ROOT / "site" / "after-christmas-stationery-restock-watch" / "index.html"


class AfterChristmasWatchTests(unittest.TestCase):
    def test_page_covers_all_shops_and_leads_with_hobonichi(self):
        doc = PAGE.read_text()
        self.assertIn("Got a gift card or Christmas money?", doc)
        self.assertNotIn("Got a Hobonichi gift card", doc)
        self.assertLess(doc.index(">Hobonichi first</h2>"), doc.index(">Every shop we track</h2>"))
        self.assertIn("No New Year closure posted", doc)
        self.assertEqual(doc.count("kit-signup-form"), 1)
        self.assertNotRegex(doc, r"(?i)reddit")

    def test_freshness_flags_after_each_dated_wave(self):
        self.assertEqual([f for f in fresh.check(dt.date(2026, 12, 21)) if "After-Christmas" in f], [])
        for day in (dt.date(2026, 12, 22), dt.date(2027, 1, 31), dt.date(2027, 2, 1)):
            self.assertTrue(any("After-Christmas" in f for f in fresh.check(day)), day)


if __name__ == "__main__":
    unittest.main()
