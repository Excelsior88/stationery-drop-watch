"""The Raised-Bed Garden Planner (Amazon B0HWCRKFQS, live Dec 16, 2026) has a /shop card like the other books."""
import html
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

ASIN = "B0HWCRKFQS"
CANONICAL = f"https://www.amazon.com/dp/{ASIN}"
URL = f"{CANONICAL}?tag=sdwbooks-20"
TIPINS = "theprintdrop.com/tip-ins/raised-bed-garden-planner"


def card_for(doc, title):
    i = doc.find(f"<h3>{title}</h3>")
    start = doc.rfind('<li class="shop-card"', 0, i)
    end = doc.find("</div></li>", i)
    return doc[start:end + len("</div></li>")]


class RaisedBedShopCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shop = site.build_shop()[1]
        cls.home = site.build_index()
        cls.card = card_for(cls.shop, "The Raised-Bed Garden Planner")

    def test_home_title_is_unchanged_and_the_book_stays_off_the_home_page(self):
        title = html.unescape(re.search(r"<title>(.*?)</title>", self.home).group(1))
        self.assertEqual(title, "Hobonichi, dot grid and ink restock tracker · Drop Watch")
        self.assertNotIn(ASIN, self.home)
        self.assertNotIn("Raised-Bed", self.home)

    def test_card_matches_the_other_printed_books(self):
        card = self.card
        self.assertIn("<h3>The Raised-Bed Garden Planner</h3>", card)
        self.assertIn("Paperback · on Amazon", card)
        self.assertEqual(card.count(URL), 2)
        self.assertIn(f'href="{URL}" data-own-product', card)
        self.assertIn("tag=sdwbooks-20", card)
        self.assertIn(
            '<p class="muted small shop-companion"><a href="https://theprintdrop.com/tip-ins/raised-bed-garden-planner" rel="noopener" target="_blank">'
            'Free companion printables</a> made to fit this planner are available on The Print Drop, '
            'our free tool for making custom planner pages.</p>',
            card)
        self.assertEqual(card.count(TIPINS), 1)
        self.assertNotIn("nofollow", card)
        self.assertIn("See price on Amazon", card)
        self.assertIsNone(re.search(r"\$\s?\d", card))
        self.assertIn("View on Amazon", card)
        self.assertIn(
            "A roomy 7 x 10 inch planner for home gardeners who grow in raised beds, start seeds indoors and plan around their frost or heat dates.",
            card)
        self.assertIn("It holds three full garden seasons in one book.", card)
        self.assertIn("<summary>Details</summary>", card)
        self.assertIn("Undated, write-in dates", card)
        self.assertIn("7 x 10 in paperback, 200 pages, cream paper, black and white interior", card)
        self.assertIn(f'src="/assets/books/{ASIN}.jpg"', card.split("<details", 1)[0])
        self.assertTrue((ROOT / f"site/assets/books/{ASIN}.jpg").is_file())

    def test_see_inside_uses_the_real_preview_pages(self):
        card = self.card
        self.assertIn("<summary>See inside</summary>", card)
        self.assertIn('class="inside-grid spreads"', card)
        for stem, caption in (
            ("my-garden-and-garden-layout-spread-p4-5", "My Garden and Garden Layout, pages 4-5"),
            ("soil-calculator-and-spacing-chart-spread-p6-7", "Soil and compost calculator and spacing chart, pages 6-7"),
            ("garden-week-spread-p40-41", "Garden week spread, pages 40-41"),
        ):
            self.assertIn(f'src="/assets/shop/inside/{ASIN}-{stem}.jpg"', card)
            self.assertIn(caption, card)
            self.assertTrue((ROOT / f"site/assets/shop/inside/{ASIN}-{stem}.jpg").is_file())
        self.assertNotIn(f"{ASIN}.jpg", card.split("See inside", 1)[-1])

    def test_sizes_table_and_itemlist_include_the_book_without_a_price(self):
        table = self.shop.split('<h2 id="sizes-and-formats">', 1)[1].split("</table>", 1)[0]
        row = table.split("The Raised-Bed Garden Planner", 1)[1].split("</tr>", 1)[0]
        self.assertIn("Paperback", row)
        self.assertIn("7 x 10 in", row)
        self.assertIn(">200<", row)
        self.assertIn("Black and white, cream paper", row)
        self.assertIn("Undated, write-in dates", row)
        self.assertIn(f'href="{URL}"', row)
        self.assertIn("tag=sdwbooks-20", row)
        blocks = [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', self.shop, re.S)]
        data = next(b for b in blocks if b["@type"] == "ItemList")
        self.assertEqual(data["numberOfItems"], len(data["itemListElement"]))
        item = next(el for el in data["itemListElement"] if el["name"] == "The Raised-Bed Garden Planner")
        self.assertEqual(item["url"], CANONICAL)
        self.assertEqual(item["image"], f"https://stationerydropwatch.com/assets/books/{ASIN}.jpg")
        book = item["item"]
        self.assertEqual(book["@type"], "Book")
        self.assertEqual(book["name"], "The Raised-Bed Garden Planner")
        self.assertEqual(book["author"]["name"], "Stationery Drop Watch")
        self.assertEqual(book["bookFormat"], "https://schema.org/Paperback")
        self.assertEqual(book["numberOfPages"], 200)
        self.assertNotIn("price", json.dumps(book).lower())
        self.assertIn("7 x 10 in: the Reading Journal and The Raised-Bed Garden Planner.", self.shop)


if __name__ == "__main__":
    unittest.main()
