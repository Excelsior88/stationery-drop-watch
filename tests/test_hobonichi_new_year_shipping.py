"""Hobonichi's Dec 16, 2026 New Year shipping notice (perm Ob5V6v0Hrm).

The Christmas guide is rebuilt on morning refreshes. The note lives in
hobonichi_new_year_xmas_note(), which build_christmas_cutoffs() calls, so a
refresh that rewrites shop rows does not drop it. December 27 is a year-end
order date in that notice, not a Christmas delivery cutoff.
"""
import inspect
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site

NOTICE = "https://www.1101.com/store/techo/en/information/#Ob5V6v0Hrm"
TITLE = "Notice of shipping and inquiries during the New Year Holidays"


class HobonichiNewYearShippingTests(unittest.TestCase):
    def test_ordering_direct_states_the_notice(self):
        cal = site.build_hobonichi()
        block = cal.split('id="ordering-direct"', 1)[1].split("</section>", 1)[0]
        self.assertIn("from December 26, 2026 to January 5, 2027 Japan time, the Hobonichi Store is closed", block)
        self.assertIn("Orders for items in stock are still accepted while the Hobonichi Online Store is closed", block)
        self.assertIn("Orders received during the closure are shipped in the order they were received", block)
        self.assertIn("nothing is shipped until all items in the order are available", block)
        self.assertIn("the final shipment of the year is December 29 (for orders placed by December 27)", block)
        self.assertIn("shipments after the holidays are from January 4 onward", block)
        self.assertIn("after 5:00 PM on December 25 Japan time are answered starting January 6th", block)
        self.assertIn('href="#s-new-year">[Hobonichi]</a>', block)
        self.assertIn(f'<li id="s-new-year"><a href="{NOTICE}"', cal)
        self.assertIn(TITLE, cal)
        # The year-round shopping-guide dispatch line stays; the holiday bullet is the exception.
        self.assertIn("1–3 business days", cal)

    def test_christmas_guide_keeps_a_separate_note_and_not_a_cutoff_row(self):
        self.assertIn("hobonichi_new_year_xmas_note()", inspect.getsource(site.build_christmas_cutoffs))
        html = site.build_christmas_cutoffs()[1]
        note = re.search(r'<section class="card" id="hobonichi-new-year">.*?</section>', html, re.S).group(0)
        self.assertIn("Hobonichi posted a New Year shipping schedule, not a Christmas cutoff", note)
        self.assertIn("not a Christmas delivery cutoff", note)
        self.assertIn("From December 26, 2026 to January 5, 2027 Japan time, the Hobonichi Store is closed", note)
        self.assertIn('href="#src-xmas-21">[21]</a>', note)
        self.assertIn('href="/hobonichi-2027/#ordering-direct"', note)
        self.assertNotIn("December 27", note)
        self.assertIn(f'id="src-xmas-21"><a href="{NOTICE}"', html)
        self.assertIn("https://greenstarpaperie.com/", html)
        self.assertIn("https://www.atlasstationers.com/pages/shipping", html)
        shops = re.search(r'<section class="card" id="shops">.*?</section>', html, re.S).group(0)
        self.assertNotIn('data-store="1101"', shops)
        self.assertNotIn("December 27", shops)
        self.assertNotIn("1101", site.XMAS_POSTED_IDS)
        not_posted = re.search(r'<section class="card" id="not-posted">.*?</section>', html, re.S).group(0)
        self.assertIn('data-store="1101"', not_posted)
        self.assertIn("New Year shipping schedule", not_posted)
        self.assertIn("See the note above.", not_posted)
        # The note sits between the Christmas table and the not-posted fold, and it is not a second fold.
        self.assertLess(html.index('id="shops"'), html.index('id="hobonichi-new-year"'))
        self.assertLess(html.index('id="hobonichi-new-year"'), html.index('id="not-posted"'))
        self.assertEqual(len(re.findall(r'<details class="guide-fold"', html)), 1)

    def test_japanese_edition_shipping_line_names_the_closure(self):
        doc = site.build_japanese_edition()[1]
        self.assertIn("From December 26, 2026 to January 5, 2027 Japan time, the Hobonichi Store is closed", doc)
        self.assertIn("Orders for items in stock are still accepted during that closure", doc)
        self.assertIn(NOTICE, doc)
        self.assertIn('href="/hobonichi-2027/#ordering-direct"', doc)
        self.assertIn("Most items ship within 1 to 3 business days", doc)

    def test_home_title_unchanged(self):
        home = site.build_index()
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", home)


if __name__ == "__main__":
    unittest.main()
