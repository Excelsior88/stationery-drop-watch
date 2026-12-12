"""Tip line below the sign-up box and About sentence (owner approved, card t2552s11381, 2026-12-05)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
URL = "https://stationery-drop-watch.kit.com/products/keep-drop-watch-free"
LINK = f'<a href="{URL}">tip to help keep it free</a>'
LINE = f'<p class="muted tip-line">Drop Watch is free. If it\'s helped you, you can {LINK}.</p>'
ABOUT = f"<p>Running Drop Watch costs money, but it stays free for everyone. If it's helped you, you can {LINK}.</p>"
FOOT = f'<a href="{URL}">Tip Drop Watch</a>'


def pages_with_signup():
    return [p for p in SITE.rglob("index.html") if 'class="signup-strip' in p.read_text(encoding="utf-8")]


class TipSignupLine(unittest.TestCase):
    def test_every_signup_page_has_one_line_directly_below_the_top_box(self):
        pages = pages_with_signup()
        self.assertGreater(len(pages), 20)
        for p in pages:
            html = p.read_text(encoding="utf-8")
            self.assertEqual(html.count(LINE), 1, p)
            self.assertIsNotNone(re.search(r'<section class="signup-strip(?: signup-bar)?" id="alerts".*?</section>\n' + re.escape(LINE), html, flags=re.S), p)
            self.assertEqual(html.count(FOOT), 1, p)

    def test_home_and_hobonichi_tracker_have_the_line(self):
        for rel in ("index.html", "hobonichi-restock-tracker/index.html"):
            self.assertIn(LINE, (SITE / rel).read_text(encoding="utf-8"), rel)

    def test_about_has_the_sentence_as_its_own_paragraph_before_contact(self):
        html = (SITE / "about" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(html.count(ABOUT), 1)
        self.assertLess(html.index(ABOUT), html.index("<h2>Contact</h2>"))

    def test_line_is_body_size_and_muted(self):
        # Owner asked for a bit bigger (msg t2553u, 2026-12-05): 1rem instead of .small (.88rem).
        css = (SITE / "assets" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".muted{color:var(--ink-2)}", css)
        self.assertIn(".tip-line{font-size:1rem;line-height:1.5}", css)
        self.assertNotIn("small tip-line", LINE)
        # .prose p / .faq p are 1.125rem at 1200px+; this keeps the approved 1rem there too (audit 2026-12-05).
        self.assertIn("p.muted.tip-line{font-size:1rem}", css)

    def test_css_link_has_current_version(self):
        import hashlib
        v = hashlib.md5((SITE / "assets" / "style.css").read_bytes()).hexdigest()[:8]
        self.assertIn(f'assets/style.css?v={v}"', (SITE / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
