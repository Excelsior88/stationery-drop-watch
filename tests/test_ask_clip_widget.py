"""Ask Clip floating widget: shared layout, Clip art, disclaimer, ChatGPT link, no cookies."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
APP = (SITE / "assets" / "app.js").read_text(encoding="utf-8")
CSS = (SITE / "assets" / "style.css").read_text(encoding="utf-8")
DISCLAIMER = (
    "This is an experimental feature hosted and maintained by ChatGPT, and requires a ChatGPT login. "
    "It is an AI and may make mistakes. Please contact "
)
MAILTO = '<a href="mailto:admin@stationerydropwatch.com">admin@stationerydropwatch.com</a>'
HREF = "https://chatgpt.com/b/stationery-drop-watch"


def built_pages():
    pages = []
    for path in sorted(SITE.rglob("*.html")):
        html = path.read_text(encoding="utf-8")
        if 'http-equiv="refresh"' in html:
            continue
        pages.append((path.relative_to(SITE).as_posix(), html))
    return pages


class AskClipWidgetTests(unittest.TestCase):
    def test_every_content_page_has_the_widget(self):
        pages = built_pages()
        self.assertGreater(len(pages), 50)
        missing = [rel for rel, html in pages if 'id="ask-clip"' not in html]
        self.assertEqual(missing, [], "pages missing the Ask Clip widget")

    def test_homepage_widget_copy_and_link(self):
        html = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", html)
        self.assertEqual(html.count("kit-signup-form"), 1)
        self.assertIn('class="ask-clip-trigger"', html)
        self.assertIn('aria-expanded="false"', html)
        self.assertIn('aria-controls="ask-clip-panel"', html)
        self.assertIn(">Ask Clip</span>", html)
        self.assertIn('id="ask-clip-title">Ask Clip</p>', html)
        self.assertIn(">Experimental</span>", html)
        self.assertIn(DISCLAIMER, html)
        self.assertIn(MAILTO, html)
        self.assertIn("for any additional questions.", html)
        self.assertIn(
            f'<a class="btn ask-clip-cta" href="{HREF}" target="_blank" rel="noopener noreferrer">Open in ChatGPT</a>',
            html,
        )
        self.assertIn('src="/assets/brand/clip.webp"', html)
        widget = html.split('id="ask-clip"', 1)[1].split("<script", 1)[0]
        self.assertNotIn("pip", widget.lower())
        self.assertNotIn("<script", widget)
        self.assertGreaterEqual(widget.count("clip.webp"), 2)

    def test_css_print_palette_and_safe_area(self):
        self.assertIn(".ask-clip{", CSS)
        self.assertIn("#c1553b", CSS)
        self.assertIn(".ask-clip-cta{display:inline-block;background:#a8452e}", CSS)
        self.assertNotIn(".ask-clip-cta{display:inline-block;background:#c1553b}", CSS)
        self.assertIn("env(safe-area-inset-bottom", CSS)
        self.assertIn("env(safe-area-inset-right", CSS)
        self.assertIn("@media print{.ask-clip{display:none!important}}", CSS)
        self.assertIn(".signup-strip button[type=submit]", CSS)
        self.assertIn("padding-right:calc(14px + 7.6rem)", CSS)
        self.assertIn(".hero .signup-strip{padding-right:calc(14px + 7.6rem)", CSS)
        self.assertIn("Ask Clip pill off signup checkboxes", CSS)
        self.assertNotIn("fonts.googleapis", CSS)
        self.assertNotIn("@import", CSS)

    def test_js_opens_and_closes_without_storage(self):
        self.assertIn('document.getElementById("ask-clip")', APP)
        self.assertIn('aria-expanded', APP)
        self.assertIn('e.key !== "Escape"', APP)
        self.assertIn("pointerdown", APP)
        for needle in ("localStorage", "sessionStorage", "document.cookie", "indexedDB"):
            self.assertNotIn(needle, APP, needle)
        self.assertTrue(APP.isascii())
        self.assertNotRegex(APP, r"https?://chatgpt\.com")

    def test_no_third_party_widget_scripts(self):
        html = (SITE / "index.html").read_text(encoding="utf-8")
        srcs = re.findall(r'<script[^>]+src="([^"]+)"', html)
        self.assertTrue(srcs)
        for src in srcs:
            self.assertTrue(src.startswith("/assets/"), src)


if __name__ == "__main__":
    unittest.main()
