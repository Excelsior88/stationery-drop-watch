"""Ask Clip floating widget was removed (owner approved Dec 26, 2026). Clip the mascot stays."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
APP = (SITE / "assets" / "app.js").read_text(encoding="utf-8")
CSS = (SITE / "assets" / "style.css").read_text(encoding="utf-8")


def built_pages():
    pages = []
    for path in sorted(SITE.rglob("*.html")):
        html = path.read_text(encoding="utf-8")
        if 'http-equiv="refresh"' in html:
            continue
        pages.append((path.relative_to(SITE).as_posix(), html))
    return pages


class AskClipRemovedTests(unittest.TestCase):
    def test_no_floating_ask_clip_widget_on_content_pages(self):
        pages = built_pages()
        self.assertGreater(len(pages), 50)
        present = [rel for rel, html in pages if 'id="ask-clip"' in html or "ask-clip-trigger" in html]
        self.assertEqual(present, [], "Ask Clip floating widget must be gone")

    def test_homepage_keeps_title_signup_and_clip_mascot(self):
        html = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", html)
        self.assertEqual(html.count("kit-signup-form"), 1)
        self.assertNotIn('id="ask-clip"', html)
        self.assertIn('class="clip"', html)
        self.assertIn("/assets/brand/clip.webp", html)

    def test_css_and_js_no_longer_ship_ask_clip(self):
        self.assertNotIn(".ask-clip{", CSS)
        self.assertNotIn("ask-clip-trigger", CSS)
        self.assertNotIn('document.getElementById("ask-clip")', APP)
        self.assertNotRegex(APP, r"https?://chatgpt\.com")

    def test_no_third_party_widget_scripts(self):
        html = (SITE / "index.html").read_text(encoding="utf-8")
        srcs = re.findall(r'<script[^>]+src="([^"]+)"', html)
        self.assertTrue(srcs)
        for src in srcs:
            self.assertTrue(src.startswith("/assets/"), src)


if __name__ == "__main__":
    unittest.main()
