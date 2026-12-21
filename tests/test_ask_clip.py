"""Static Ask Clip helper: one floating pill per shared-layout page, local Clip art, no scripts."""
import hashlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
SRC = (ROOT / "scripts" / "build_site.py").read_text(encoding="utf-8")
CSS = (SITE / "assets" / "style.css").read_text(encoding="utf-8")

HREF = "https://chatgpt.com/b/stationery-drop-watch"
LABEL = "Ask Clip: open our AI helper in ChatGPT (opens in a new tab)"
PILL = re.compile(r'<a class="ask-clip"[^>]*>.*?</a>', re.S)


def built_pages():
    return sorted(SITE.rglob("*.html"))


class AskClipMarkupTests(unittest.TestCase):
    def test_generator_emits_the_static_pill(self):
        self.assertIn('ASK_CLIP_HREF = "https://chatgpt.com/b/stationery-drop-watch"', SRC)
        self.assertIn(LABEL, SRC)
        self.assertIn("def ask_clip():", SRC)
        self.assertIn("{ask_clip()}", SRC)
        self.assertIn('rel="noopener noreferrer"', SRC)
        self.assertIn('target="_blank"', SRC)
        self.assertIn("assets/brand/clip.webp", SRC)
        self.assertNotIn("pip.webp", SRC.lower())
        self.assertNotIn("chatgpt.com/b/stationery-drop-watch/embed", SRC)

    def test_every_shared_layout_page_has_one_pill(self):
        pages = built_pages()
        self.assertGreater(len(pages), 50)
        missing = []
        extras = []
        redirects = 0
        for path in pages:
            html = path.read_text(encoding="utf-8")
            rel = path.relative_to(SITE).as_posix()
            if 'http-equiv="refresh"' in html:
                redirects += 1
                self.assertNotIn('class="ask-clip"', html, rel)
                continue
            found = PILL.findall(html)
            if len(found) != 1:
                (missing if not found else extras).append(f"{rel} ({len(found)})")
                continue
            pill = found[0]
            self.assertIn(f'href="{HREF}"', pill, rel)
            self.assertIn('target="_blank"', pill, rel)
            self.assertIn('rel="noopener noreferrer"', pill, rel)
            self.assertIn(f'title="{LABEL}"', pill, rel)
            self.assertIn(f'aria-label="{LABEL}"', pill, rel)
            self.assertIn(">Ask Clip</span>", pill, rel)
            self.assertIn('src="/assets/brand/clip.webp"', pill, rel)
            self.assertNotIn("pip", pill.lower(), rel)
            self.assertNotIn("<script", pill.lower(), rel)
            self.assertEqual(html.count("kit-signup-form") <= 1, True, rel)
        self.assertEqual(missing, [], "shared-layout pages missing Ask Clip")
        self.assertEqual(extras, [], "pages with more than one Ask Clip pill")
        self.assertGreater(redirects, 0)

    def test_homepage_title_and_single_signup_stay(self):
        html = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertIn(
            "<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>",
            html,
        )
        self.assertEqual(html.count("kit-signup-form"), 1)
        self.assertEqual(html.count('class="ask-clip"'), 1)
        self.assertNotIn("chatgpt.com/b/stationery-drop-watch.js", html)

    def test_css_is_local_print_hidden_and_uses_the_site_palette(self):
        self.assertIn(".ask-clip{", CSS)
        self.assertIn("position:fixed", CSS)
        self.assertIn("safe-area-inset-bottom", CSS)
        self.assertIn("safe-area-inset-right", CSS)
        self.assertIn("#c1553b", CSS)
        self.assertIn("#2d2a32", CSS)
        self.assertIn("#fffdf8", CSS)
        self.assertIn("var(--card)", CSS)
        self.assertIn("var(--ink)", CSS)
        self.assertIn("@media print{", CSS)
        print_block = CSS.split("@media print{", 1)[1]
        self.assertIn(".ask-clip{display:none}", print_block)
        self.assertNotIn("fonts.googleapis.com", CSS)
        self.assertNotIn("chatgpt.com", CSS)
        v = hashlib.md5((SITE / "assets" / "style.css").read_bytes()).hexdigest()[:8]
        self.assertIn(f'assets/style.css?v={v}"', (SITE / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
