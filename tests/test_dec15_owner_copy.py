"""Owner, Dec 15, 2026: two copy changes.

The gift-guide stock cell for the six books we print says "Made by us, sold on Amazon".
The Archer and Olive "In stock now" cell keeps its count and live-stock link, shows a few
designs, and puts the full version list in a <details> element.
"""
import html
import re
import unittest
from unittest.mock import patch
from pathlib import Path

import scripts.build_site as site

ROOT = Path(__file__).resolve().parents[1]
LABEL = "Made by us, sold on Amazon"
OLD = "Ours; not stock-checked"
OWN = [
    "Our 2027 Planner, Blush or for Men, A5 paperback",
    "Our Habit & Mood Tracker Journal, A5 or 6x9 paperback",
    "Our Reading Journal",
    "Our Dump First, Sort Later journal",
    "Our 5-Minute Shutdown journal",
    "Level Up! My 2027 Planner, paperback",
]


def visible(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def stock_cells(doc):
    row = re.search(r'<tr><th scope="row">In stock now</th>(.*?)</tr>', doc).group(1)
    return re.findall(r"<td>(.*?)</td>", row)


class GiftGuideOwnLabel(unittest.TestCase):
    def setUp(self):
        self.doc = site.build_gift_guide()[1]
        self.table = self.doc[self.doc.index('<h2 id="prices">'):self.doc.index('<h2 id="hobonichi">')]

    def test_six_books_use_the_new_label_and_still_link_to_the_shop(self):
        self.assertEqual(self.table.count(LABEL), 6)
        self.assertNotIn(OLD, self.doc)
        self.assertNotIn("not stock-checked", self.doc)
        for name in OWN:
            row = next(r for r in self.table.split("<tr>") if html.escape(name) in r)
            cells = re.findall(r"<td>(.*?)</td>", row)
            self.assertEqual(visible(cells[1]), LABEL)
            self.assertIn('href="/shop/"', cells[0])
            self.assertNotIn("<a", cells[1])
            self.assertNotIn("amazon.com", cells[1])

    def test_printable_rows_are_unchanged(self):
        marker = ("Level Up! My 2027 Planner, paperback</a></td>"
                  f'<td><span class="muted small">{LABEL}</span></td></tr>')
        after = self.table.split(marker, 1)[1]
        self.assertNotIn(LABEL, after)
        self.assertIn("Instant download on Etsy", after)
        self.assertGreaterEqual(after.count("Instant download on Etsy"), 1)

    def test_published_page_matches(self):
        doc = (ROOT / "site/holiday-stationery-gift-guide-2026/index.html").read_text()
        self.assertEqual(doc.count(LABEL), 6)
        self.assertNotIn(OLD, doc)


class ArcherOliveDisclosure(unittest.TestCase):
    def setUp(self):
        self.doc = site.build_dotgrid_guide()[1]
        self.cells = stock_cells(self.doc)

    def labels(self):
        return [p["label"] for p in site.section_products("dotgrid")
                if p["store_id"] == "archerolive" and p["status"] in site.BUYABLE]

    def test_count_link_preview_and_full_list(self):
        # Exercise a long disclosure even when this shop cannot be checked.
        products = [dict(p, status="in_stock") if p["store_id"] == "archerolive" else p
                    for p in site.stock["products"]]
        with patch.object(site, "stock", dict(site.stock, products=products)):
            cell = stock_cells(site.build_dotgrid_guide()[1])[0]
            labels = self.labels()
        self.assertGreater(len(labels), site.AO_STOCK_PREVIEW)
        self.assertIn(f"<strong>{len(labels)} of ", cell)
        self.assertIn('href="/dot-grid-journal-restock-tracker/#ao-storybook-navy">live stock</a>', cell)
        self.assertEqual(cell.count("<details>"), 1)
        self.assertNotIn(" open", cell.split("<details>")[1][:20])
        summary = f"Show all {len(labels)} in-stock versions"
        self.assertIn(f'<summary class="muted small">{html.escape(summary)}</summary>', cell)
        full = html.escape("; ".join(labels))
        inner = cell.split("<details>", 1)[1]
        self.assertIn(f"In stock: {full}", inner)
        before = cell.split("<details>", 1)[0]
        reps, seen = [], set()
        for label in labels:
            design = label.split(" · ", 1)[0]
            if design in seen:
                continue
            seen.add(design)
            reps.append(label)
            if len(reps) == site.AO_STOCK_PREVIEW:
                break
        self.assertEqual(len(set(x.split(" · ", 1)[0] for x in reps)), site.AO_STOCK_PREVIEW)
        self.assertIn(html.escape("; ".join(reps)), before)
        self.assertNotIn(full, before)

    def test_other_columns_stay_inline(self):
        for cell in self.cells[1:]:
            self.assertNotIn("<details", cell)
            self.assertNotIn("<summary", cell)

    def test_published_page_has_the_disclosure_only_in_that_cell(self):
        doc = (ROOT / "site/best-dot-grid-journals/index.html").read_text()
        cells = stock_cells(doc)
        labels = self.labels()
        designs = {label.split(" · ", 1)[0] for label in labels}
        folded = len(labels) > min(len(designs), site.AO_STOCK_PREVIEW)
        self.assertEqual(cells[0].count("<details>"), int(folded))
        self.assertIn(f"<strong>{len(labels)} of ", cells[0])
        self.assertIn('href="/dot-grid-journal-restock-tracker/#ao-storybook-navy">live stock</a>', cells[0])
        if folded:
            self.assertIn(f"Show all {len(labels)} in-stock versions</summary>", cells[0])
        if labels:
            self.assertIn("In stock: " + html.escape("; ".join(labels)), cells[0])
        else:
            self.assertNotIn("In stock:", cells[0])
        for cell in cells[1:]:
            self.assertNotIn("<details", cell)


class Untouched(unittest.TestCase):
    def test_home_title_is_unchanged(self):
        title = re.search(r"<title>(.*?)</title>", site.build_index()).group(1)
        self.assertEqual(title, "Hobonichi, dot grid and ink restock tracker · Drop Watch")

    def test_old_label_is_gone_from_the_builder(self):
        src = (ROOT / "scripts/build_site.py").read_text()
        self.assertNotIn(OLD, src)
        self.assertEqual(src.count(LABEL), 1)
