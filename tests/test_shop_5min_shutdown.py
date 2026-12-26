import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASIN = "B0HW2G7T4F"


class FiveMinuteShutdownCardTests(unittest.TestCase):
    """5-Minute Shutdown (Amazon B0HW2G7T4F, live Dec 14, 2026) has a /shop card like the other books."""

    @classmethod
    def setUpClass(cls):
        cls.shop = (ROOT / "site/shop/index.html").read_text()
        books = json.loads((ROOT / "content/editor_picks.json").read_text())["books"]
        cls.book = next(b for b in books if b["id"] == ASIN)

    def card(self):
        self.assertEqual(self.shop.count(f'<a class="shop-img" href="https://www.amazon.com/dp/{ASIN}?tag=sdwbooks-20"'), 1)
        start = self.shop.rfind('<li class="shop-card"', 0, self.shop.index(f'<a class="shop-img" href="https://www.amazon.com/dp/{ASIN}?tag=sdwbooks-20"'))
        nxt = self.shop.find('<li class="shop-card"', start + 1)
        end = self.shop.find('</ul>\n<h2', start)
        return self.shop[start:min(x for x in (nxt, end) if x != -1)]

    def test_card_uses_plain_amazon_link_and_local_cover(self):
        card = self.card()
        self.assertIn("<h3>5-Minute Shutdown</h3>", card)
        self.assertIn(f'href="https://www.amazon.com/dp/{ASIN}?tag=sdwbooks-20" data-own-product', card)
        self.assertIn("tag=sdwbooks-20", card)
        self.assertIn(f'src="/assets/books/{ASIN}.jpg?v=1"', card)
        self.assertTrue((ROOT / f"site/assets/books/{ASIN}.jpg").is_file())
        self.assertIn("See price on Amazon", card)
        self.assertIsNone(re.search(r"\$\s?\d", card))

    def test_card_facts_match_the_amazon_listing(self):
        card = self.card()
        self.assertIn("Paperback · on Amazon", card)
        self.assertIn("5.83 x 8.27 in (A5) paperback, 128 pages", card)
        self.assertNotIn("bullet journal", card.lower())

    def test_card_has_see_inside_spreads(self):
        card = self.card()
        self.assertIn("<summary>See inside</summary>", card)
        for stem in ("evening-unwind-menu-and-night-001-spread-p4-5", "night-spread-p6-7"):
            self.assertIn(f'src="/assets/shop/inside/{ASIN}-{stem}.jpg?v=1"', card)
            self.assertTrue((ROOT / f"site/assets/shop/inside/{ASIN}-{stem}.jpg").is_file())


if __name__ == "__main__":
    unittest.main()
