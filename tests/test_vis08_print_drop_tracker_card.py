"""VIS-08: the Hobonichi tracker shows one Print Drop promo, in the former holiday-card slot.

The compact strip is folded into that full card. Other Etsy cards and other
Print Drop placements stay as they were. The free studio and optional paid plan share one card.
"""
import datetime as dt
import re
import unittest
from pathlib import Path

import scripts.build_site as site

ROOT = Path(__file__).resolve().parents[1]
PIP = ROOT / "site" / "assets" / "brand" / "pip-drop-planner.webp"
URL = "https://theprintdrop.com/"
HOLIDAY_URL = "https://www.etsy.com/listing/4616108634/holiday-planner-printable-tip-ins-gift"
LINES_URL = "https://www.etsy.com/listing/4614089507/lines-for-the-grid-page-printable-tip-in"


def card(doc, marker='id="the-print-drop"'):
    start = doc.find(marker)
    if start < 0:
        return ""
    start = doc.rfind("<aside", 0, start)
    end = doc.find("</aside>", start)
    return doc[start:end + len("</aside>")]


def print_drop_promos(doc):
    return len(re.findall(r'id="the-print-drop"', doc))


class Vis08PrintDropTrackerCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hobo = site.build_hobo_tracker()
        cls.home = site.build_index()
        cls.shop = site.build_shop()[1]
        cls.weeks = next(site.build_group(g)[1] for g in site.GROUPS if g["slug"] == "hobonichi-weeks-2027")
        cls.inks = site.build_inks()[1]
        cls.card = card(cls.hobo)

    def test_exactly_one_print_drop_promo_on_the_hobonichi_tracker(self):
        self.assertEqual(print_drop_promos(self.hobo), 1)
        self.assertEqual(self.hobo.count('class="card print-drop-compact"'), 0)
        self.assertEqual(self.hobo.count('class="card print-drop-card print-drop-pip"'), 1)
        self.assertIn('id="the-print-drop"', self.card)
        self.assertNotIn("The Holiday Planner Pages", self.hobo)
        self.assertNotIn(HOLIDAY_URL, self.hobo)

    def test_card_sits_in_the_former_holiday_slot_below_stock_above_faq(self):
        pos = self.hobo.find(self.card)
        tracker = self.hobo.find('id="tracker"')
        faq = self.hobo.find('id="faq"')
        self.assertGreater(pos, tracker)
        self.assertGreater(faq, pos)
        last_stock = max(self.hobo.rfind('id="rows"'), self.hobo.rfind('<table class="stock">'), tracker)
        self.assertGreater(pos, last_stock)

    def test_card_explains_free_and_pro_and_keeps_the_strip_link(self):
        html = self.card
        self.assertIn("custom planner pages", html)
        self.assertIn("Make custom planner pages", html)
        self.assertIn("The Print Drop", html)
        self.assertIn("free without an account", html)
        self.assertIn("paid Pro plan", html)
        self.assertIn(site.PRINT_DROP_TRACKER_COPY["body"], html)
        self.assertIn(site.PRINT_DROP_TRACKER_COPY["note"], html)
        hrefs = re.findall(r'href="([^"]*)"', html)
        self.assertEqual(hrefs, [URL, URL])
        self.assertIn('rel="noopener"', html)
        self.assertIn('target="_blank"', html)
        self.assertIn('class="btn"', html)
        self.assertNotIn("?utm", html)
        self.assertNotIn("Stillpage", html)
        self.assertNotIn("Planner Studio", html)
        self.assertNotIn("Hobonichi", html)
        for banned in ("$", "beta", "month", "membership", "subscri", "founder"):
            self.assertNotIn(banned, html)
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF]", html))

    def test_pip_is_the_approved_local_art(self):
        self.assertTrue(PIP.is_file())
        self.assertIn(site.PRINT_DROP_PIP, self.card)
        self.assertIn('alt="Pip, The Print Drop mascot, with a planner"', self.card)
        self.assertNotIn(site.PRINT_DROP_ICON, self.card)
        from PIL import Image
        im = Image.open(PIP)
        self.assertEqual(im.size, (512, 512))

    def test_anchor_still_lands_on_the_new_card(self):
        self.assertEqual(self.hobo.count('id="the-print-drop"'), 1)
        built = (ROOT / "site" / "hobonichi-restock-tracker" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(built.count('id="the-print-drop"'), 1)
        self.assertIn('id="the-print-drop"', card(built))
        app = (ROOT / "site" / "assets" / "app.js").read_text(encoding="utf-8")
        self.assertIn('el.classList.contains("print-drop-pip") ? el : null', app)

    def test_offer_does_not_switch_by_date(self):
        orig = site.site_today
        try:
            site.site_today = lambda: dt.date(2027, 1, 1)
            doc = site.build_hobo_tracker()
        finally:
            site.site_today = orig
        html = card(doc)
        self.assertEqual(print_drop_promos(doc), 1)
        self.assertIn("custom planner pages", html)
        self.assertEqual(html, self.card)
        self.assertNotIn("beta", html.lower())
        self.assertNotIn("$", html)

    def test_other_etsy_and_print_drop_placements_are_untouched(self):
        self.assertEqual(print_drop_promos(self.home), 1)
        self.assertIn('class="card print-drop-card"', self.home)
        self.assertNotIn("print-drop-pip", self.home)
        self.assertIn(site.PRINT_DROP_ICON, card(self.home))
        self.assertEqual(print_drop_promos(self.shop), 1)
        self.assertIn('class="card print-drop-card"', self.shop)
        self.assertNotIn("print-drop-pip", self.shop)
        self.assertIn("The Holiday Planner Pages", self.shop)
        self.assertIn(HOLIDAY_URL, self.shop)
        self.assertEqual(self.weeks.count('class="card print-drop-compact"'), 1)
        self.assertIn('id="made-by-us-lines-grid"', self.weeks)
        self.assertIn(LINES_URL, self.weeks)
        self.assertEqual(self.inks.count('class="card print-drop-compact"'), 1)
        self.assertNotIn("print-drop-pip", self.inks)
        shop_holiday = self.shop[self.shop.find("The Holiday Planner Pages"):]
        self.assertIn(HOLIDAY_URL, shop_holiday)


if __name__ == "__main__":
    unittest.main()
