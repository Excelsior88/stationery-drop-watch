"""Audit tidy-ups (owner "fix it all please", 2026-12-05): cutoff-guide count line, Lamy reviewed date, WTB dateModified."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


class AuditTidyups(unittest.TestCase):
    def test_cutoff_guide_explains_the_shop_total(self):
        html = (SITE / "last-day-to-order-for-christmas-delivery-2026" / "index.html").read_text(encoding="utf-8")
        self.assertRegex(html, r"<li>This guide covers all (\d+) shops we list\. We stock-check 34 of them, and the rest are listed as links, so \d+ posted plus \d+ not yet adds up to \1\.</li>")

    def test_lamy_reviewed_date_follows_lamy_json(self):
        verified = json.loads((ROOT / "lamy.json").read_text())["verified"]
        import datetime as dt
        d = dt.date.fromisoformat(verified)
        html = (SITE / "lamy-special-edition-release-calendar" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f"last reviewed {d.strftime('%b')} {d.day}, {d.year}", html)

    def test_where_to_buy_date_modified_follows_the_stock_check(self):
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import build_site as site
        html = site.build_where_to_buy()[1]
        check = site.iso_date_detroit(site.stock["run_finished"])
        recorded = site.guide_modified(site.build_where_to_buy)
        self.assertIn(f'"dateModified": "{max(recorded, check)}"', html)
        self.assertGreaterEqual(max(recorded, check), check)
        self.assertNotIn('"dateModified": "2026-10-29"', html)


if __name__ == "__main__":
    unittest.main()
