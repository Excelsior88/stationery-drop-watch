"""The Dump First, Sort Later card on /shop links its free companion printables on The Print Drop (owner, Dec 10, 2026)."""
import re
import unittest

import scripts.build_site as site

URL = "https://theprintdrop.com/tip-ins/dump-first-sort-later"
LINE = (f'<p class="muted small shop-companion"><a href="{URL}" rel="noopener" target="_blank">'
        'Free companion printables</a> made to fit this journal are available on The Print Drop, '
        'our free tool for making custom planner pages.</p>')


def shop_cards():
    doc = site.build_shop()
    doc = doc[1] if isinstance(doc, tuple) else doc
    return re.findall(r'<li class="shop-card".*?</li>', doc, re.S)


class ShopCompanionPrintablesTests(unittest.TestCase):
    def test_only_dump_first_card_has_the_line(self):
        cards = shop_cards()
        with_line = [c for c in cards if "shop-companion" in c]
        self.assertEqual(len(with_line), 1)
        self.assertIn("<h3>Dump First, Sort Later</h3>", with_line[0])
        self.assertIn(LINE, with_line[0])
        self.assertEqual(sum(c.count(URL) for c in cards), 1)

    def test_card_keeps_its_amazon_link(self):
        card = next(c for c in shop_cards() if "<h3>Dump First, Sort Later</h3>" in c)
        self.assertIn('href="https://www.amazon.com/dp/B0HV12KYY5" data-own-product', card)

    def test_no_nofollow(self):
        card = next(c for c in shop_cards() if "<h3>Dump First, Sort Later</h3>" in c)
        self.assertNotIn("nofollow", card)


if __name__ == "__main__":
    unittest.main()
