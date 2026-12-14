"""The Dump First, Sort Later (owner, Dec 10, 2026) and 5-Minute Shutdown (Dec 14, 2026) cards on /shop link their free companion
printables on The Print Drop."""
import re
import unittest

import scripts.build_site as site

URL = "https://theprintdrop.com/tip-ins/dump-first-sort-later"
URL_5MIN = "https://theprintdrop.com/tip-ins/5-minute-shutdown"


def line(url):
    return (f'<p class="muted small shop-companion"><a href="{url}" rel="noopener" target="_blank">'
            'Free companion printables</a> made to fit this journal are available on The Print Drop, '
            'our free tool for making custom planner pages.</p>')


LINE = line(URL)


def shop_cards():
    doc = site.build_shop()
    doc = doc[1] if isinstance(doc, tuple) else doc
    return re.findall(r'<li class="shop-card".*?</li>', doc, re.S)


class ShopCompanionPrintablesTests(unittest.TestCase):
    def test_only_books_with_tip_ins_have_the_line(self):
        cards = shop_cards()
        with_line = [c for c in cards if "shop-companion" in c]
        self.assertEqual(len(with_line), 2)
        dump = next(c for c in with_line if "<h3>Dump First, Sort Later</h3>" in c)
        five = next(c for c in with_line if "<h3>5-Minute Shutdown</h3>" in c)
        self.assertIn(LINE, dump)
        self.assertIn(line(URL_5MIN), five)
        self.assertEqual(sum(c.count(URL) for c in cards), 1)
        self.assertEqual(sum(c.count(URL_5MIN) for c in cards), 1)

    def test_card_keeps_its_amazon_link(self):
        card = next(c for c in shop_cards() if "<h3>Dump First, Sort Later</h3>" in c)
        self.assertIn('href="https://www.amazon.com/dp/B0HV12KYY5" data-own-product', card)

    def test_no_nofollow(self):
        card = next(c for c in shop_cards() if "<h3>Dump First, Sort Later</h3>" in c)
        self.assertNotIn("nofollow", card)


if __name__ == "__main__":
    unittest.main()
