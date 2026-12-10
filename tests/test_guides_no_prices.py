"""The holiday gift guide and the Inkvent guide show no prices anywhere (owner decision Dec 10, 2026).

Checks the built HTML (visible text, meta description, og/twitter descriptions, JSON-LD), that the FAQPage
schema matches the visible FAQ, and that the data file feeding the Inkvent guide holds no price fields,
so a rebuild cannot put prices back.
"""
import html
import json
import re
import unittest
from pathlib import Path

import scripts.build_site as site

ROOT = Path(__file__).resolve().parents[1]
# A currency symbol or code next to a number, or a number next to a currency word.
AMOUNT = re.compile(r"(?:US\$|CA\$|A\$|NZ\$|[$£€¥]|\b(?:USD|GBP|EUR|JPY|CAD|AUD)\b)\s?\d|\d\s?(?:USD|GBP|EUR|JPY|CAD|AUD|yen|dollars|pounds)\b", re.I)
PRICE_WORDS = re.compile(r"\b(?:prices?|priced|pricing|list price|marked down)\b", re.I)


def built():
    return {"gift": site.build_gift_guide()[1], "inkvent": site.build_inkvent()[1]}


class NoPricesOnTheseGuides(unittest.TestCase):
    docs = None

    @classmethod
    def setUpClass(cls):
        cls.docs = built()

    def test_no_currency_amount_anywhere_in_the_html(self):
        for name, doc in self.docs.items():
            self.assertEqual(AMOUNT.findall(html.unescape(doc)), [], name)

    def test_no_price_wording_in_visible_text_meta_or_schema(self):
        for name, doc in self.docs.items():
            main = doc[doc.index("<main"):doc.index("</main>")] if "<main" in doc else doc
            visible = html.unescape(re.sub(r"<[^>]+>", " ", main))
            self.assertEqual(PRICE_WORDS.findall(visible), [], name)
            for tag in re.findall(r'<meta (?:name|property)="(?:description|og:description|twitter:description)" content="([^"]*)"', doc):
                self.assertEqual(PRICE_WORDS.findall(html.unescape(tag)), [], name)
            for ld in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S):
                self.assertEqual(PRICE_WORDS.findall(ld), [], name)
                self.assertNotIn('"offers"', ld)
                self.assertNotIn("priceCurrency", ld)

    def test_faqpage_schema_matches_the_visible_faq(self):
        for name, doc in self.docs.items():
            ld = [json.loads(m) for m in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S)]
            faq = next(d for d in ld if d.get("@type") == "FAQPage")
            faq_html = doc[doc.index('id="faq"'):]
            visible = [html.unescape(q) for q in re.findall(r"<summary>(.*?)</summary>", faq_html)]
            self.assertEqual([q["name"] for q in faq["mainEntity"]], visible, name)
            self.assertFalse([q for q in visible if "price" in q.lower()], name)

    def test_gift_guide_has_no_price_column_or_price_faq(self):
        doc = self.docs["gift"]
        self.assertNotIn("<th>Price</th>", doc)
        self.assertNotIn("Are the prices current?", doc)

    def test_inkvent_tables_have_no_price_column(self):
        doc = self.docs["inkvent"]
        self.assertNotIn("US price", doc)
        self.assertNotRegex(doc, r"<th>Price")

    def test_inkvent_data_file_holds_no_price_fields(self):
        data = json.loads((ROOT / "content/inkvent_2026.json").read_text())
        bad = [k for k in data if re.search(r"price|gbp|usd|cents|vat", k, re.I)]
        self.assertEqual(bad, [])
        self.assertEqual(AMOUNT.findall(json.dumps(data)), [])

    def test_built_files_have_no_prices_either(self):
        for slug in (site.GIFT_SLUG, site.INKVENT_SLUG):
            p = ROOT / "site" / slug / "index.html"
            if p.exists():
                self.assertEqual(AMOUNT.findall(html.unescape(p.read_text())), [], slug)


if __name__ == "__main__":
    unittest.main()
