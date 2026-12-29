"""Made-by-us cards on the Weeks tracker, plus the Holiday Planner Pages shop listing.

Facts come from the existing /shop Etsy items. The Hobonichi tracker no longer
shows The Holiday Planner Pages card. Neither remaining card carries a price or sale line.
"""
import datetime as dt
import re
import unittest

import scripts.build_site as site


BANNED = ("$6.99", "20% off", "% off", "Cyber", "Oct 31", "Nov 30", "GSM", "fountain", "lay-flat",
          "lay flat", "layflat", "Traveler", "Traveller")


def card(doc, item_id):
    start = doc.find(f'id="made-by-us-{item_id}"')
    if start < 0:
        return ""
    start = doc.rfind("<aside", 0, start)
    end = doc.find("</aside>", start)
    return doc[start:end + len("</aside>")]


def after_stock(self, doc, item_id):
    html = card(doc, item_id)
    self.assertTrue(html, item_id)
    pos = doc.find(html)
    tracker = doc.find('id="tracker"')
    self.assertGreaterEqual(tracker, 0)
    self.assertGreater(pos, tracker, "card must not appear above the stock listings")
    last_stock = max(doc.rfind('id="rows"'), doc.rfind('<table class="stock">'),
                     doc.rfind("id=\"tracker\""))
    self.assertGreater(pos, last_stock)
    faq = doc.find('id="faq"')
    self.assertGreater(faq, pos, "card must sit below stock and above the FAQ")
    return html


def assert_plain_etsy(self, html, url):
    self.assertIn(url, html)
    self.assertEqual(html.count(url), 2)
    for href in re.findall(r'href="(https://www\.etsy\.com/[^"]*)"', html):
        self.assertEqual(href, url)
        self.assertNotIn("?", href)
        self.assertNotIn("tag=", href)


class MadeByUsCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.weeks = next(g for g in site.GROUPS if g["slug"] == "hobonichi-weeks-2027")
        cls.mega = next(g for g in site.GROUPS if g["slug"] == "hobonichi-weeks-mega-2027")
        cls.a6 = next(g for g in site.GROUPS if g["slug"] == "hobonichi-techo-2027-original-a6")
        cls.weeks_doc = site.build_group(cls.weeks)[1]
        cls.hobo_doc = site.build_hobo_tracker()
        cls.lines = next(e for e in site.SHOP_ETSY if e.get("id") == "lines-grid")
        cls.holiday = next(e for e in site.SHOP_ETSY if e.get("id") == "holiday-planner")

    def test_weeks_card_sits_below_stock_with_shop_facts(self):
        html = after_stock(self, self.weeks_doc, "lines-grid")
        self.assertIn("Made by us", html)
        self.assertIn(self.lines["title"], html)
        self.assertIn("/assets/shop/lines-for-the-grid-page.webp", html)
        self.assertIn(self.lines["alt"], html)
        self.assertIn("Printable tip-in liners in 13 undated layouts.", html)
        self.assertIn("Finished cut size is 85 × 175 mm, drawn for a narrow weekly planner "
                      "whose book is about 94 × 188 mm, including the Hobonichi Weeks.", html)
        self.assertIn("A digital download for personal use.", html)
        self.assertIn("Not a Hobonichi product, and not affiliated with or endorsed by Hobonichi.", html)
        self.assertIn("View on Etsy", html)
        assert_plain_etsy(self, html, self.lines["url"])
        for banned in BANNED:
            self.assertNotIn(banned, html)

    def test_holiday_card_is_off_the_hobonichi_tracker(self):
        self.assertNotIn('id="made-by-us-holiday-planner"', self.hobo_doc)
        self.assertNotIn(self.holiday["title"], self.hobo_doc)
        self.assertNotIn(self.holiday["url"], self.hobo_doc)
        shop = site.build_shop()[1]
        self.assertIn(self.holiday["title"], shop)
        self.assertIn(self.holiday["url"], shop)
        self.assertIn("/assets/shop/holiday-planner-pages-600.webp", shop)

    def test_cards_stay_off_other_pages(self):
        mega = site.build_group(self.mega)[1]
        a6 = site.build_group(self.a6)[1]
        home = site.build_index()
        for name, doc in (("mega", mega), ("a6", a6), ("home", home)):
            self.assertNotIn("made-by-us", doc, name)
            self.assertNotIn(self.lines["url"], doc, name)
            self.assertNotIn(self.holiday["url"], doc, name)

    def test_holiday_card_stays_off_the_tracker_before_and_after_jan_1(self):
        orig = site.site_today
        try:
            for day in (dt.date(2026, 12, 31), dt.date(2027, 1, 1)):
                site.site_today = lambda d=day: d
                doc = site.build_hobo_tracker()
                self.assertNotIn('id="made-by-us-holiday-planner"', doc)
                self.assertNotIn(self.holiday["title"], doc)
                self.assertNotIn(self.holiday["url"], doc)
        finally:
            site.site_today = orig
        # The Weeks card is not seasonal.
        self.assertIn('id="made-by-us-lines-grid"', self.weeks_doc)

    def test_card_phrases_come_from_shop_source(self):
        lines_src = " ".join((self.lines["sub"], self.lines["blurb"], *self.lines["details"]))
        holiday_src = " ".join((self.holiday["sub"], self.holiday["blurb"], *self.holiday["details"]))
        for phrase in ("Printable tip-in liners", "13 undated layouts",
                       "Finished cut size is 85 × 175 mm, drawn for a narrow weekly planner whose book is about 94 × 188 mm, including the Hobonichi Weeks",
                       "A digital download for personal use",
                       "Not a Hobonichi product, and not affiliated with or endorsed by Hobonichi"):
            self.assertIn(phrase, lines_src)
        for phrase in ("Printable holiday tip-ins",
                       "Narrow Weekly 85 × 175 mm, Pocket A6 95 × 138 mm, and Standard A5 138 × 198 mm",
                       "Ten undated pages", "A digital download for personal use",
                       "Not a physical planner, and not affiliated with any planner brand"):
            self.assertIn(phrase, holiday_src)
