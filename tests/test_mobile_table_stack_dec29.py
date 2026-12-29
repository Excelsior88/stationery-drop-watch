"""Mobile table stacking for product-page shop lists and the after-Christmas restock table.

Uses fixed fixture rows, not live stock. A quiet restock week must not fail the suite.
Desktop keeps the ordinary table. Narrow 320-360px widths are covered by the browser check.
"""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

CSS = (ROOT / "site" / "assets" / "style.css").read_text(encoding="utf-8")
STACK_COMMENT = '/* Product-page "Where we track it"'


def phone_stack_css(css):
    start = css.index(STACK_COMMENT)
    media = css.index("@media (max-width:640px){", start)
    i = media + len("@media (max-width:640px){")
    depth = 1
    while depth:
        if css[i] == "{":
            depth += 1
        elif css[i] == "}":
            depth -= 1
        i += 1
    return css[media:i]


def listing(**kw):
    row = {
        "store_id": "fixture-us",
        "store": "Fixture Shop",
        "status": "sold_out",
        "first_seen": "2026-10-25T21:40:49+00:00",
        "status_since": "2026-12-01T21:17:44+00:00",
    }
    row.update(kw)
    return row


class MobileTableStackTests(unittest.TestCase):
    def test_where_tracked_fixture_keeps_columns_and_phone_labels(self):
        html = site.design_where_html([
            listing(store_id="atlas", store="Atlas Stationers"),
            listing(
                store_id="buchan",
                store="Buchan's Kerrisdale Stationery Fixture Shop With A Very Long Name",
                first_seen="2026-11-10T01:26:51+00:00",
                status_since="2026-11-10T01:26:51+00:00",
            ),
        ], [])
        self.assertIn('<table class="stock where-tracked">', html)
        self.assertIn("<th>Shop</th><th>Country</th><th>Tracking since</th><th>Status</th>", html)
        self.assertIn('data-label="Country"', html)
        self.assertIn('data-label="Tracking since"', html)
        self.assertIn('data-label="Status"', html)
        self.assertIn("Buchan&#x27;s Kerrisdale Stationery Fixture Shop With A Very Long Name", html)
        self.assertNotIn("<th>Shop</th><th>Country</th><th>Tracking since</th><th>Status</th><th>", html)

    def test_empty_country_and_tracking_since_have_no_phone_label(self):
        html = site.design_where_html([
            listing(store_id="no-region-shop", store="Unlisted Region Shop", first_seen=None, status_since=None),
        ], [])
        self.assertIn("<td>Unlisted Region Shop</td>", html)
        self.assertIn("<td></td><td></td>", html)
        self.assertNotIn('data-label="Country"', html)
        self.assertNotIn('data-label="Tracking since"', html)
        self.assertIn('data-label="Status"', html)

    def test_recent_restock_fixture_has_phone_labels(self):
        html = site.recent_restock_table_html([
            (
                {"store_id": "takenote", "store": "Take Note", "at": "2026-12-28T21:51:08+00:00"},
                {"label": "Weeks · Fixture Bloom"},
            ),
        ], {"takenote": "Take Note"})
        self.assertIn('<table class="stock restock-recent">', html)
        self.assertIn("<th>Hobonichi item</th><th>Shop</th><th>Back in stock</th>", html)
        self.assertIn('data-label="Shop"', html)
        self.assertIn('data-label="Back in stock"', html)
        self.assertIn("Weeks · Fixture Bloom", html)

    def test_recent_restock_empty_case_is_a_sentence_not_a_table(self):
        html = site.recent_restock_table_html([], {})
        self.assertEqual(html, "<p>No Hobonichi restock from the last 7 days is still in stock right now.</p>")
        self.assertNotIn("<table", html)
        self.assertNotIn("restock-recent", html)

    def test_phone_css_stacks_only_those_tables(self):
        block = phone_stack_css(CSS)
        self.assertIn("table.stock.where-tracked", block)
        self.assertIn("table.stock.restock-recent", block)
        self.assertIn("display:block", block)
        self.assertIn("content:attr(data-label)", block)
        self.assertIn("clip:rect(0,0,0,0)", block)
        self.assertIn("td:empty{display:none;padding:0}", block)
        self.assertIn("white-space:normal", block)
        before = CSS[:CSS.index(STACK_COMMENT)]
        self.assertIn("table.stock{width:100%;border-collapse:collapse;font-size:.93rem}", before)
        self.assertIn("table.stock{table-layout:fixed}", before)
        self.assertIn(".table-wrap{overflow-x:hidden}", before)
        self.assertIn(".stock time{white-space:nowrap}", before)
        self.assertNotIn("table.stock.where-tracked tbody tr", before)
        self.assertNotIn("table.stock.restock-recent tbody tr", before)

    def test_browser_layout_at_narrow_and_desktop_widths(self):
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "mobile_table_stack_browser.mjs")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)


if __name__ == "__main__":
    unittest.main()
