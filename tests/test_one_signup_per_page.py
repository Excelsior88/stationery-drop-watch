"""Owner standing rule: every page has at most one email signup form."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"

MAIN_PAGES_WITH_TOP_SIGNUP = (
    "index.html",
    "hobonichi-restock-tracker/index.html",
    "dot-grid-journal-restock-tracker/index.html",
    "everyday-notebooks/index.html",
    "field-notes-restock-tracker/index.html",
    "tomoe-river-planners/index.html",
    "limited-edition-fountain-pen-ink/index.html",
    "guides/index.html",
    "holiday-stationery-gift-guide-2026/index.html",
    "where-to-buy-diamine-inkvent-2026/index.html",
    "last-day-to-order-for-christmas-delivery-2026/index.html",
    "hobonichi-2027/index.html",
    "shop/index.html",
)


class OneSignupPerPageTests(unittest.TestCase):
    def test_every_built_html_page_has_at_most_one_kit_signup_form(self):
        pages = sorted(SITE.rglob("*.html"))
        self.assertGreater(len(pages), 50)
        extras = []
        bottoms = []
        for path in pages:
            html = path.read_text(encoding="utf-8")
            count = html.count("kit-signup-form")
            rel = path.relative_to(SITE).as_posix()
            if count > 1:
                extras.append(f"{rel} ({count})")
            if 'id="email-bottom"' in html or 'id="alerts-bottom"' in html:
                bottoms.append(rel)
        self.assertEqual(extras, [], "pages with more than one .kit-signup-form")
        self.assertEqual(bottoms, [], "pages that still render a bottom signup")

    def test_main_tracker_and_guide_pages_keep_their_top_signup(self):
        for rel in MAIN_PAGES_WITH_TOP_SIGNUP:
            html = (SITE / rel).read_text(encoding="utf-8")
            self.assertEqual(html.count("kit-signup-form"), 1, rel)
            self.assertIn('id="alerts"', html, rel)
            self.assertIn('id="email-top"', html, rel)
            self.assertIn('data-turnstile="1"', html, rel)
            self.assertIn('name="cadence"', html, rel)
            self.assertIn('name="tags[]"', html, rel)
            self.assertNotIn('id="email-bottom"', html, rel)
            self.assertNotIn('id="alerts-bottom"', html, rel)

    def test_homepage_title_is_unchanged(self):
        html = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertIn(
            "<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>",
            html,
        )


if __name__ == "__main__":
    unittest.main()
