"""Mobile table stacking for product-page shop lists and the after-Christmas restock table.

VIS-01 / VIS-03: the four-column "Where we track it" table clips and overlaps on phones.
VIS-02: the after-Christmas "Recently restocked Hobonichi" times clip on phones.
Desktop keeps the ordinary table. Narrow 320-360px widths are covered by the browser check.
"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

CSS = (ROOT / "site" / "assets" / "style.css").read_text(encoding="utf-8")
MIDNIGHT = (ROOT / "site" / "hobonichi-weeks-2027" / "midnight-blue" / "index.html").read_text(encoding="utf-8")
LEUCHTTURM = (
    ROOT / "site" / "dot-grid-journal-restock-tracker" / "leuchtturm1917-hardcover-a5-dotted" / "index.html"
).read_text(encoding="utf-8")
AFTER = (ROOT / "site" / "after-christmas-stationery-restock-watch" / "index.html").read_text(encoding="utf-8")


def where_table(doc):
    m = re.search(r'<section class="card" id="where">[\s\S]*?</section>', doc)
    return m.group(0) if m else ""


class MobileTableStackTests(unittest.TestCase):
    def test_where_tracked_markup_keeps_columns_and_adds_phone_labels(self):
        built = None
        for d in site.DESIGNS:
            if d.get("slug") == "midnight-blue" and "weeks-2027" in (d.get("parent") or ""):
                _, built = site.build_design(d)
                break
        self.assertIsNotNone(built)
        for doc in (built, MIDNIGHT, LEUCHTTURM):
            table = where_table(doc)
            self.assertIn('<table class="stock where-tracked">', table)
            self.assertIn("<th>Shop</th><th>Country</th><th>Tracking since</th><th>Status</th>", table)
            self.assertIn('data-label="Country"', table)
            self.assertIn('data-label="Tracking since"', table)
            self.assertIn('data-label="Status"', table)
            self.assertIn("Where we track it", table)
            # Shop order is still the first cell of each row; labels are attributes, not extra columns.
            self.assertNotIn("<th>Shop</th><th>Country</th><th>Tracking since</th><th>Status</th><th>", table)

    def test_long_shop_name_stays_in_the_where_table(self):
        table = where_table(MIDNIGHT)
        self.assertIn("Buchan", table)
        self.assertIn("Kerrisdale Stationery", table)
        self.assertIn("Hobonichi Online Store (official)", table)

    def test_after_christmas_recent_table_has_phone_labels(self):
        self.assertIn('<table class="stock restock-recent">', AFTER)
        self.assertIn("<th>Hobonichi item</th><th>Shop</th><th>Back in stock</th>", AFTER)
        self.assertIn('data-label="Shop"', AFTER)
        self.assertIn('data-label="Back in stock"', AFTER)
        # Other tables on that guide stay ordinary stock tables.
        self.assertGreaterEqual(AFTER.count('<table class="stock">'), 3)

    def test_phone_css_stacks_only_those_tables(self):
        self.assertIn("table.stock.where-tracked", CSS)
        self.assertIn("table.stock.restock-recent", CSS)
        start = CSS.index('Product-page "Where we track it"')
        block = CSS[start:]
        self.assertIn("@media (max-width:640px)", block)
        self.assertIn("display:block", block)
        self.assertIn("content:attr(data-label)", block)
        self.assertIn("clip:rect(0,0,0,0)", block)
        self.assertIn("white-space:normal", block)
        # Site-wide phone table rules stay in place for the other tables.
        self.assertIn("table.stock{table-layout:fixed}", CSS)
        self.assertIn(".table-wrap{overflow-x:hidden}", CSS)
        self.assertIn(".stock time{white-space:nowrap}", CSS)
        # Stacking is phone-only: the desktop table rules are unchanged.
        self.assertIn("table.stock{width:100%;border-collapse:collapse;font-size:.93rem}", CSS)
        self.assertNotIn("table.stock.where-tracked{display:block", CSS.split("@media (max-width:640px)")[0])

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

