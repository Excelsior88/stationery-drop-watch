"""Footer tip link (owner approved, card t2550s11366, 2026-12-05): every shared-footer page links "Tip Drop Watch" to the Kit tip page."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
URL = "https://stationery-drop-watch.kit.com/products/keep-drop-watch-free"
LINK = f'<a href="{URL}">Tip Drop Watch</a>'


class TipFooterLink(unittest.TestCase):
    def test_every_shared_footer_page_has_the_tip_link_in_the_footer_nav(self):
        pages = [p for p in SITE.rglob("index.html") if 'class="foot-nav"' in p.read_text(encoding="utf-8")]
        self.assertGreater(len(pages), 20)
        for p in pages:
            nav = re.search(r'<nav class="foot-nav"[^>]*>(.*?)</nav>', p.read_text(encoding="utf-8"), flags=re.S)
            self.assertIsNotNone(nav, p)
            self.assertEqual(nav.group(1).count(LINK), 1, p)
            self.assertTrue(nav.group(1).endswith(LINK), p)

    def test_link_uses_the_existing_footer_nav_styling(self):
        css = (SITE / "assets" / "style.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.foot-nav a,\.foot-follow a\{[^}]*font-family:var\(--sans\)")


if __name__ == "__main__":
    unittest.main()
