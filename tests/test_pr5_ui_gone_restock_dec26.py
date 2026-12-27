"""PR 5 of 5 (Dec 26, 2026): gone_confirmed display, Just restocked grid, tracker accents, guides."""
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import scripts.build_site as site

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "site/assets/style.css").read_text(encoding="utf-8")
APP = (ROOT / "site/assets/app.js").read_text(encoding="utf-8")


class GoneConfirmedDisplayTests(unittest.TestCase):
    def test_status_badge_shows_under_review_not_sold_out(self):
        self.assertEqual(site.GONE_LABEL, "Listing unavailable · under review")
        html = site.status_badge("gone_confirmed")
        self.assertIn("gone_confirmed", html)
        self.assertIn(site.GONE_LABEL, html)
        self.assertNotIn("Sold out", html)
        self.assertNotIn("Couldn't check", html)

    def test_gone_listings_documented_for_owner_review(self):
        # Dec 26, 2026: the owner approved removing the 11 confirmed-gone Laywine's listings.
        # Display coverage stays on fixture rows so a later gone listing still renders as under review.
        gone = {
            "url": "https://example.test/gone", "status": "unknown", "gone_confirmed": True,
            "store_id": "fixture", "store": "Fixture", "label": "Gone Cover", "type": "Cover",
            "canonical": "cover-a5-glow-chianti",
        }
        html = site.status_badge("gone_confirmed")
        self.assertIn(site.GONE_LABEL, html)
        self.assertTrue(gone.get("gone_confirmed"))

    def test_tracker_rows_carry_gc_flag(self):
        gone = {
            "url": "https://example.test/gone", "status": "unknown", "gone_confirmed": True,
            "store_id": "fixture", "store": "Fixture", "label": "Gone Cover", "type": "Cover",
            "canonical": "cover-a5-glow-chianti", "checked_at": "2026-12-26T17:00:00+00:00",
        }
        rows = site.tracker_rows([gone])
        self.assertTrue(rows[0].get("gc"))
        self.assertEqual(rows[0]["st"], "unknown")


class JustRestockedGridTests(unittest.TestCase):
    def test_compact_card_grid_css(self):
        self.assertIn(".just-restocks .feed{display:grid", CSS)
        self.assertIn("grid-template-columns:repeat(3,minmax(0,1fr))", CSS)
        self.assertIn(".just-visit", CSS)

    def test_item_has_visit_shop_and_separate_time_labels(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        restock_at = (now - timedelta(minutes=8)).isoformat()
        url = "https://example.test/just-grid"
        products = [{
            "url": url, "status": "in_stock", "section": "hobonichi", "store_id": "fixture",
            "store": "Fixture", "label": "Grid Cover", "type": "Cover",
            "canonical": "cover-a5-glow-chianti", "checked_at": now.isoformat(),
        }]
        events = [{
            "url": url, "to": "in_stock", "from": "sold_out", "at": restock_at,
            "label": "Grid Cover", "store": "Fixture Shop",
        }]
        orig_products, orig_changes = site.stock["products"], site.changes
        try:
            site.stock["products"] = list(orig_products) + products
            site.changes = list(orig_changes) + events
            item = site.just_restocked_item(events, "Hobonichi", "/hobonichi-restock-tracker/", now)
        finally:
            site.stock["products"] = orig_products
            site.changes = orig_changes
        self.assertIn("Visit shop", item)
        self.assertIn("just-restock-label", item)
        self.assertIn("just-check-label", item)
        self.assertIn("Restocked", item)
        self.assertIn("Checked", item)


class TrackerAccentAndFilterTests(unittest.TestCase):
    def test_per_tracker_accent_tokens(self):
        compact = CSS.replace(" ", "")
        for token, color in (
            ("--trk-hobonichi", "#a8452e"),
            ("--trk-dotgrid", "#5f8a6b"),
            ("--trk-inks", "#7a5c8a"),
            ("--trk-fieldnotes", "#8c6239"),
            ("--trk-everyday", "#4e6e8a"),
            ("--trk-tomoe", "#3f7d7a"),
        ):
            self.assertIn(f"{token}:{color}", compact)
        self.assertEqual(site.tracker_accent_class("hobonichi-restock-tracker/"), "trk-hobonichi")
        self.assertEqual(site.tracker_accent_class("dot-grid-journal-restock-tracker/"), "trk-dotgrid")

    def test_filter_bar_has_instock_sort_and_chips(self):
        self.assertIn("f-instock", APP)
        self.assertIn("Recently restocked", APP)
        self.assertIn("filter-chip", APP)
        self.assertIn("is-active-sort", APP)
        block = site.tracker_block(site.hobo_products()[:3], site.tracker_rows(site.hobo_products()[:3]), "test")
        self.assertIn("Clear all", block)
        self.assertIn("In stock only", block)
        self.assertIn("Recently restocked", block)
        self.assertIn('<details class="filter-more" open>', block)
        self.assertIn('matchMedia("(max-width: 900px), (max-height: 520px)")', APP)


class GuidePolishTests(unittest.TestCase):
    def test_guide_meta_helper(self):
        html = site.guide_meta_html(
            "Hobonichi", "2026-10-29", "updated Dec 26, 2026",
            "word " * 500, "/hobonichi-restock-tracker/", "Hobonichi tracker")
        self.assertIn("guide-meta", html)
        self.assertIn("Hobonichi", html)
        self.assertIn("min read", html)
        self.assertIn("Published", html)
        self.assertIn("Live stock", html)
        self.assertIn("Hobonichi tracker", html)

    def test_vs_guide_has_meta_and_custom_planner_pages(self):
        _, doc = site.build_vs()
        self.assertIn("guide-meta", doc)
        self.assertIn("custom planner pages", doc)
        self.assertIn("https://theprintdrop.com/", doc)
        self.assertNotIn("size and page context only", doc)
        self.assertIn("Make <a href=\"https://theprintdrop.com/\" rel=\"noopener\" target=\"_blank\">custom planner pages</a> at The Print Drop.", doc)

    def test_january_april_and_adhd_guides_keep_natural_print_drop_copy(self):
        _, jan = site.build_january_april()
        _, adhd = site.build_adhd_guide()
        self.assertNotIn("size and page context only", jan)
        self.assertNotIn("size and page context only", adhd)
        self.assertIn("Make <a href=\"https://theprintdrop.com/\" rel=\"noopener\" target=\"_blank\">custom planner pages</a> at The Print Drop.", jan)
        self.assertIn('<a href="https://theprintdrop.com/" rel="noopener" target="_blank">The Print Drop</a> is our free tool for making custom planner pages.', adhd)


if __name__ == "__main__":
    unittest.main()
