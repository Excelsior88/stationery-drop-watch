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
        cards = re.findall(r'<li class="shop-card".*?</li>\n?(?=<li class="shop-card"|</ul>)', self.shop, re.S)
        found = [c for c in cards if f"/dp/{ASIN}" in c]
        self.assertEqual(len(found), 1)
        return found[0]

    def test_card_uses_plain_amazon_link_and_local_cover(self):
        card = self.card()
        self.assertIn("<h3>5-Minute Shutdown</h3>", card)
        self.assertIn(f'href="https://www.amazon.com/dp/{ASIN}" data-own-product', card)
        self.assertNotIn("tag=", card)
        self.assertIn(f'src="/assets/books/{ASIN}.jpg?v=1"', card)
        self.assertTrue((ROOT / f"site/assets/books/{ASIN}.jpg").is_file())
        self.assertIn("See price on Amazon", card)
        self.assertIsNone(re.search(r"\$\s?\d", card))

    def test_card_facts_match_the_amazon_listing(self):
        card = self.card()
        self.assertIn("Paperback · on Amazon", card)
        self.assertIn("5.83 x 8.27 in (A5) paperback, 128 pages", card)
        self.assertNotIn("bullet journal", card.lower())


if __name__ == "__main__":
    unittest.main()
