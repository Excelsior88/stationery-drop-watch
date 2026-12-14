"""Japanese-edition Hobonichi guide for English speakers: facts, rules and registration."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402


class JapaneseEditionGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fname, cls.doc = site.build_japanese_edition()
        cls.text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cls.doc))

    def test_slug_and_registration(self):
        self.assertEqual(self.fname, "hobonichi-japanese-edition-for-english-speakers/")
        self.assertIn("https://stationerydropwatch.com/hobonichi-japanese-edition-for-english-speakers/", site.build_sitemap())
        self.assertIn('href="/hobonichi-japanese-edition-for-english-speakers/"', site.build_guides_index()[1])
        self.assertIn('href="/hobonichi-japanese-edition-for-english-speakers/"', site.build_index())

    def test_title_and_h1(self):
        self.assertIn("<h1>Using an April-start Japanese-edition Hobonichi if you don&#x27;t read Japanese</h1>", self.doc)
        title = re.search(r"<title>(.*?)</title>", self.doc).group(1)
        self.assertLessEqual(len(site.title_core(title.replace("&#x27;", "'"))), site.TITLE_LIMIT)
        self.assertIn("April-start", title)

    def test_not_published_note_and_stamp(self):
        self.assertIn("Spring 2027 details not published yet", self.text)
        self.assertIn("2027 January-start", self.text)
        self.assertRegex(self.text, r"updated [A-Z][a-z]{2} \d{1,2}, 20\d\d")

    def test_seo_head_and_backlink(self):
        import json
        self.assertIn('<meta property="og:type" content="article">', self.doc)
        self.assertIn('<link rel="canonical" href="https://stationerydropwatch.com/hobonichi-japanese-edition-for-english-speakers/">', self.doc)
        self.assertNotIn('name="robots"', self.doc)
        lds = [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', self.doc, re.S)]
        types = {d["@type"]: d for d in lds}
        self.assertEqual({"BreadcrumbList", "Article", "FAQPage"}, set(types))
        self.assertEqual(types["Article"]["datePublished"], "2026-12-10")
        self.assertTrue(types["Article"]["dateModified"] >= "2026-12-10")
        for q in types["FAQPage"]["mainEntity"]:  # every FAQ question in the schema is visible on the page
            self.assertIn(q["name"], self.doc.replace("&#x27;", "'"))
        _, jan = site.build_january_april()
        body = jan[jan.find("<h2>Should you get a January-start or April-start Hobonichi?</h2>"):jan.find("<h2>Which books come in April-start, and which don't?</h2>")]
        self.assertIn('href="/hobonichi-japanese-edition-for-english-speakers/"', body)

    def test_launch_time_and_eu_limit(self):
        self.assertIn("February 1, 2027 at 11:00 AM Japan time", self.text)
        self.assertIn("9:00 PM Eastern on Sunday, January 31", self.text)
        self.assertIn("can't be shipped to the EU region", self.text)
        self.assertIn("https://help.1101.com/hc/en-us/articles/5845229409054", self.doc)

    def test_content_rules(self):
        low = self.text.lower()
        for banned in ("designphil", "midori", "traveler", "bullet journal", "amazon.", "amzn.", "sticker sheet", "printed key"):
            self.assertNotIn(banned, low, banned)
        self.assertNotIn("amazon.", self.doc.lower())

    def test_no_link_only_shop_links(self):
        import json
        stores = json.loads((ROOT / "stores.json").read_text())
        stores = stores if isinstance(stores, list) else stores["stores"]
        for s in (x for x in stores if x.get("link_only")):
            host = re.sub(r"^https?://(www\.)?", "", s["url"]).split("/")[0]
            self.assertNotIn(host, self.doc)

    def test_checked_specs(self):
        for needle in ("15", "17", "71", "75", "464", "544", "240"):
            self.assertIn(needle, self.text)

    def test_no_prices(self):
        """Owner t2894u ("Kill the prices"): no yen or other price amounts anywhere on the guide, in the text or the schema."""
        for bad in ("¥", "yen", "JPY", "円", "What will the Spring 2027 books cost?"):
            self.assertNotIn(bad, self.doc, bad)
        self.assertIsNone(re.search(r"[$€£]\s?\d|\d,\d{3}\b", self.text))

    def test_question_headings_and_faqs(self):
        for h in ("Which Hobonichi books come in April-start?", "How is the Japanese edition different from the English edition?",
                  "Can you use a Japanese Hobonichi if you don't read Japanese?", "How do people who don't read Japanese use one?",
                  "When and where can you buy an April-start Hobonichi?"):
            self.assertIn(h, self.text)
        self.assertLess(self.doc.find("<h2>The short answer</h2>"), self.doc.find('id="not-published"'))


if __name__ == "__main__":
    unittest.main()
