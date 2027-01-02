"""/shop AEO upgrade (owner approved Dec 12, 2026): no static prices, sizes table, FAQ, ItemList + FAQPage, llms.txt."""
import html
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

LD = re.compile(r'<script type="application/ld\+json">(.*?)<\/script>', re.S)


def ld_blocks(doc):
    return [json.loads(x) for x in LD.findall(doc)]


class ShopAeoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fname, cls.doc = site.build_shop()
        cls.body = LD.sub("", cls.doc)
        cls.llms = site.build_llms_txt()

    def test_no_dollar_prices_anywhere_on_shop(self):
        self.assertIsNone(re.search(r"\$\s?\d", self.doc))
        self.assertNotIn("List price", self.doc)
        self.assertNotIn("Regular price", self.doc)
        self.assertEqual(self.body.count("See price on Amazon"), 8)
        self.assertEqual(self.body.count("See price on Etsy"), len(site.etsy_listings()))

    def test_title_and_description(self):
        title = html.unescape(re.search(r"<title>(.*?)</title>", self.doc).group(1))
        desc = html.unescape(re.search(r'<meta name="description" content="(.*?)">', self.doc).group(1))
        self.assertEqual(title, "2027 Planners, Journals & Printables \u00b7 Drop Watch")
        self.assertLessEqual(len(title), site.TITLE_LIMIT)
        self.assertLessEqual(len(desc), site.DESC_LIMIT)
        self.assertIn("Amazon", desc)
        self.assertIn("Etsy", desc)
        self.assertIn("Teachers Pay Teachers", desc)

    def test_structured_data_has_breadcrumb_itemlist_faq_and_no_product_or_offer(self):
        types = [b["@type"] for b in ld_blocks(self.doc)]
        self.assertEqual(types, ["BreadcrumbList", "ItemList", "FAQPage"])
        raw = " ".join(LD.findall(self.doc))
        for banned in ('"Product"', '"Offer"', '"price"', "priceCurrency"):
            self.assertNotIn(banned, raw)
        items = ld_blocks(self.doc)[1]["itemListElement"]
        self.assertEqual(len(items), 8 + len(site.etsy_listings()) + 2)
        self.assertEqual(ld_blocks(self.doc)[1]["numberOfItems"], len(items))
        for it in items:
            self.assertTrue(it["name"] and it["url"].startswith("https://") and it["image"].startswith("https://stationerydropwatch.com/assets/"))
            self.assertNotIn("tag=", it["url"])
        urls = [it["url"] for it in items]
        self.assertIn("https://theprintdrop.com/", urls)
        self.assertIn(site.TPT_STORE, urls)

    def test_visible_faq_matches_faqpage_data_word_for_word(self):
        faq = ld_blocks(self.doc)[2]["mainEntity"]
        section = re.search(r'<section class="card faq" id="shop-faq">(.*?)</section>', self.doc, re.S).group(1)
        visible = re.findall(r"<summary>(.*?)</summary><p>(.*?)</p>", section, re.S)
        self.assertEqual(len(visible), 5)
        self.assertEqual(len(faq), 5)
        for (q, a), m in zip(visible, faq):
            self.assertEqual(html.unescape(q), m["name"])
            self.assertEqual(html.unescape(a), m["acceptedAnswer"]["text"])
        self.assertGreater(self.doc.find('id="shop-faq"'), self.doc.find('id="classroom-printables"'))

    def test_sizes_and_formats_table_covers_every_edition(self):
        table = self.doc.split('<h2 id="sizes-and-formats">', 1)[1].split("</table>", 1)[0]
        self.assertEqual(table.count("<tr><th scope=\"row\">"), 11)
        for asin in ("B0HRTLMZ1M", "B0HPBDNS7F", "B0HSTYDQ8K", "B0HQ5TLDK3", "B0HQ5X3C7D", "B0HWCRKFQS", "B0HV12KYY5", "B0HW2G7T4F", "B0HRTTCH4D", "B0HP9PXSR1", "B0HQW8273V"):
            self.assertIn(f'href="https://www.amazon.com/dp/{asin}?tag=sdwbooks-20"', table)
        self.assertEqual(table.count("Hardcover"), 1)
        self.assertIn("Sold and shipped by Amazon", self.doc)

    def test_copy_rules(self):
        for text in (self.doc, self.llms):
            low = html.unescape(text).lower()
            for banned in ("designphil", "midori", "traveler", "bullet journal", "never sells"):
                self.assertNotIn(banned, low)
            # "Arden" was an old author name. A word boundary keeps it banned without matching "garden".
            self.assertIsNone(re.search(r"\barden\b", low))

    def test_llms_txt(self):
        self.assertIsNone(re.search(r"\$\s?\d", self.llms))
        self.assertIn(site.url_for("shop/"), self.llms)
        self.assertIn(site.url_for(site.TPT_PAGE_PATH), self.llms)
        self.assertIn("https://theprintdrop.com/", self.llms)
        self.assertIn("custom planner pages", self.llms)
        self.assertIn(f"{site.N_STORES} shops", self.llms)
        self.assertNotIn("/faq/", self.llms)
        self.assertIn(site.url_for("index.html#good-to-know"), self.llms)
        for path in ("hobonichi-restock-tracker/", "dot-grid-journal-restock-tracker/", "everyday-notebooks/",
                     "field-notes-restock-tracker/", "tomoe-river-planners/", "limited-edition-fountain-pen-ink/", "guides/", "follow/", "transparency/"):
            self.assertIn(site.url_for(path), self.llms)
        self.assertEqual(self.llms.count("https://www.amazon.com/dp/"), 11)
        for e in site.etsy_listings():
            self.assertIn(site.etsy_listing_url(e), self.llms)

    def test_sitemap_and_tpt_title(self):
        self.assertGreaterEqual(site.shop_lastmod(), site.PRINT_DROP_LASTMOD)
        self.assertIn(f"https://stationerydropwatch.com/shop/</loc><lastmod>{site.SHOP_LASTMOD}T00:00:00+00:00</lastmod>", site.build_sitemap())
        _, tpt = site.build_tpt_page()
        title = html.unescape(re.search(r"<title>(.*?)</title>", tpt).group(1))
        self.assertTrue(title.endswith(" · Drop Watch"), title)
        self.assertLessEqual(len(site.title_core(title)), site.TITLE_LIMIT)


if __name__ == "__main__":
    unittest.main()
