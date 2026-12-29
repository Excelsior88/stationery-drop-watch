"""Visual Audit PR C (Dec 27, 2026): email-prefs search keeps unsaved choices,
item selection syncs Instant cadence, and malformed Kit reads fail closed.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFS = (ROOT / "site" / "functions" / "api" / "email-prefs.js").read_text(encoding="utf-8")
TAGS = (ROOT / "site" / "functions" / "api" / "_sdw-tags.js").read_text(encoding="utf-8")
CLIENT = (ROOT / "site" / "assets" / "email-prefs.js").read_text(encoding="utf-8")
HOME = (ROOT / "site" / "index.html").read_text(encoding="utf-8")


class VisualAuditPrCTests(unittest.TestCase):
    def test_homepage_title_unchanged(self):
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", HOME)

    def test_a1_search_filters_in_place_and_keeps_selected_items(self):
        self.assertIn('id="item-search"', PREFS)
        self.assertIn('id="selected-item-list"', PREFS)
        self.assertIn('id="eligible-catalog"', PREFS)
        self.assertIn('id="item-search-clear"', PREFS)
        self.assertIn('method="GET"', PREFS)
        self.assertIn("event.preventDefault()", CLIENT)
        self.assertIn("selected-item-list", CLIENT)
        self.assertIn("data-max-items", PREFS)
        self.assertIn("MAX_ITEMS", CLIENT)
        self.assertNotIn("location.search", CLIENT)
        self.assertNotIn("history.pushState", CLIENT)
        self.assertIn("sdw-draft-watchlist", CLIENT)
        self.assertIn("Add reviewed draft items", CLIENT)

    def test_a2_item_mode_forces_instant_and_live_summary(self):
        self.assertIn('id="prefs-summary"', PREFS)
        self.assertIn('id="prefs-cadence-daily"', PREFS)
        self.assertIn("Item alerts need Instant delivery", PREFS)
        self.assertIn("tracker checkboxes are paused", PREFS)
        self.assertIn("daily.disabled = true", CLIENT)
        self.assertIn("previousCadence", CLIENT)
        self.assertIn("previousTrackers", CLIENT)
        self.assertIn("Instant alerts", CLIENT)
        self.assertIn("draft-import-apply", CLIENT)
        self.assertIn('class="btn"', PREFS)
        self.assertIn('class="back-link"', PREFS)
        self.assertIn("background:#a8452e", PREFS)
        self.assertIn('data-size="flexible"', PREFS)

    def test_a3_kit_reads_fail_closed_on_malformed_payloads(self):
        self.assertIn("jsonOk", TAGS)
        self.assertIn("Array.isArray(listed.data.tags)", TAGS)
        self.assertIn("Array.isArray(listed.data.subscribers)", TAGS)
        self.assertIn("has_next_page", TAGS)
        self.assertIn("validKitId", TAGS)
        self.assertIn("retryLoadPage(token)", PREFS)
        self.assertIn("If that address is subscribed, a management link is on its way", PREFS)
        self.assertIn("unconfirmed", PREFS)
        self.assertIn("lookup_failed", PREFS)
        self.assertIn("manageConfirmed", PREFS)
        self.assertNotIn("cadenceConfirmed", PREFS)
        self.assertNotIn("purpose === \"cadence\"", PREFS)
        self.assertNotIn("While any watched item is checked, alerts stay Instant for those items only", PREFS)
        self.assertNotIn("Array.isArray(listed.data && listed.data.tags) ? listed.data.tags : []", TAGS)
        self.assertNotIn("Array.isArray(listed.data && listed.data.subscribers) ? listed.data.subscribers : []", TAGS)
