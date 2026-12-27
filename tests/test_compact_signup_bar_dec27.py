"""Compact expandable signup bar (Dec 27, 2026).

The #alerts strip loads collapsed, expands from the summary / hash / watchlist,
and keeps the same form fields, cadence lock, and homepage title.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

CSS = (ROOT / "site" / "assets" / "style.css").read_text(encoding="utf-8")
APP = (ROOT / "site" / "assets" / "app.js").read_text(encoding="utf-8")
HOME = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
EVERYDAY = (ROOT / "site" / "everyday-notebooks" / "index.html").read_text(encoding="utf-8")


class CompactSignupBarTests(unittest.TestCase):
    def test_homepage_title_and_how_we_check_stay_put(self):
        built = site.build_index()
        for doc in (built, HOME):
            self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", doc)
            self.assertIn('<details class="how-check" id="how-we-check" open>', doc)
            self.assertIn("<summary>How we check stock</summary>", doc)

    def test_signup_bar_markup_is_collapsed_disclosure_with_compact_controls(self):
        docs = (site.signup(), site.signup_for(section="everyday", compact=True), HOME, EVERYDAY)
        for doc in docs:
            self.assertEqual(doc.count("kit-signup-form"), 1)
            self.assertIn('<details class="signup-disclosure">', doc)
            self.assertNotIn('<details class="signup-disclosure" open>', doc)
            self.assertIn("Get restock emails", doc)
            self.assertIn("Instant alerts or 8:30 PM ET daily roundup", doc)
            self.assertIn("Set up alerts", doc)
            self.assertIn("Close", doc)
            self.assertIn('class="signup-draft-badge"', doc)
            self.assertNotIn("Step 1", doc)
            self.assertNotIn("Step 2", doc)
            self.assertNotIn("Step 3", doc)
            self.assertNotIn('data-step="', doc)
            self.assertEqual(doc.count('name="tags[]"'), 6)
            self.assertIn('name="cadence" value="instant"', doc)
            self.assertIn('name="cadence" value="daily"', doc)
            self.assertIn('data-size="flexible"', doc)
            self.assertIn("Manage existing alerts", doc)
            self.assertIn('class="signup-summary"', doc)
            self.assertIn('class="draft-scope"', doc)
            self.assertIn('class="item-watch"', doc)

    def test_css_and_js_expand_hooks(self):
        self.assertIn(".signup-disclosure-summary{", CSS)
        self.assertIn("min-height:44px", CSS)
        self.assertIn(".signup-strip .strip-check{", CSS)
        self.assertIn("border-radius:999px", CSS)
        self.assertIn(".signup-strip .strip-cadence-options{display:grid;grid-template-columns:repeat(2, minmax(0, 1fr))", CSS)
        self.assertIn("grid-template-columns:repeat(2, minmax(0, 1fr))", CSS)
        self.assertIn("white-space:normal;overflow-wrap:anywhere", CSS)
        self.assertIn(".signup-email-row{", CSS)
        self.assertIn('querySelector("details.signup-disclosure")', APP)
        self.assertIn("signup-draft-badge", APP)
        self.assertIn('a[href="#alerts"]', APP)
        self.assertIn('" in draft"', APP)
        self.assertIn("daily.disabled = true", APP)
        self.assertIn("sdw-draft-cadence", APP)
