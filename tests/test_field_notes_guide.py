"""Field Notes Quarterly Editions guide: slug, registration, live counts, brand facts and content rules."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402


class FieldNotesGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fname, cls.doc = site.build_field_notes_guide()
        cls.text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cls.doc))
        cls.data = json.loads((ROOT / "content/field_notes_quarterly.json").read_text())

    def test_slug_and_registration(self):
        self.assertEqual(self.fname, "field-notes-quarterly-editions/")
        self.assertIn("https://stationerydropwatch.com/field-notes-quarterly-editions/", site.build_sitemap())
        self.assertIn('href="/field-notes-quarterly-editions/"', site.build_guides_index()[1])
        self.assertIn('href="/field-notes-quarterly-editions/"', site.build_index())
        self.assertIn("field-notes-quarterly-editions/", dict(site.GUIDES))

    def test_tracker_links_to_guide_and_back(self):
        self.assertIn('href="/field-notes-quarterly-editions/"', (ROOT / "site/field-notes-restock-tracker/index.html").read_text())
        self.assertIn('href="/field-notes-restock-tracker/"', self.doc)
        self.assertIn('href="#alerts"', self.doc)

    def test_title_and_description(self):
        title = re.search(r"<title>(.*?)</title>", self.doc).group(1)
        self.assertLessEqual(len(site.title_core(title.replace("&#x27;", "'"))), site.TITLE_LIMIT)
        desc = re.search(r'<meta name="description" content="(.*?)"', self.doc).group(1)
        self.assertLessEqual(len(desc), site.DESC_LIMIT)
        self.assertRegex(self.text, r"updated [A-Z][a-z]{2} \d{1,2}, 20\d\d")

    def test_stock_counts_are_live_not_hard_coded(self):
        rows = site.section_products("fieldnotes")
        q = [r for r in rows if site.FN_GUIDE_SLUG and next((c for c in site.stores["canonical"] if c["id"] == r["canonical"]), {}).get("fold") == "quarterly"]
        b = sum(r["status"] in site.BUYABLE for r in q)
        self.assertIn(f"{b} of {len(q)} Quarterly and limited-edition listings are in stock", self.text)
        daybook = [r for r in rows if r["canonical"] == "fn-daybook"]
        self.assertIn(f"{sum(r['status'] in site.BUYABLE for r in daybook)} of {len(daybook)} listings in stock", self.text)

    def test_shop_order_and_countries(self):
        us = self.doc[self.doc.index("United States ("):self.doc.index("<h3>Canada")]
        self.assertLess(us.index("Bosc Paper Supply Co."), us.index("Atlas Stationers"))
        self.assertNotIn("Laywine", self.doc)
        for shop in ("Take Note", "Wonder Pens"):
            self.assertIn(shop, self.text)
        self.assertIn("Toronto", self.text)

    def test_fact_sheet_figures(self):
        for s in ("66 of 73", "Domtar Lynx Opaque 60#T", "30,000 2-Packs", "36,000 3-Packs in all", "74th Quarterly Edition",
                  "Our lips are sealed until the launch", "FNC-73", "Jen Farrell of Starshaped Press"):
            self.assertIn(s, self.text, s)
        self.assertNotIn("Finch Opaque 60#T interior", self.text)

    def test_content_rules(self):
        low = self.text.lower()
        for banned in ("designphil", "midori", "traveler", "bullet journal", "amazon.", "amzn."):
            self.assertNotIn(banned, low, banned)
        self.assertNotRegex(self.text, r"\$\s?\d")
        self.assertNotRegex(self.text, r"£\s?\d")
        self.assertNotIn("official retailer", low)
        self.assertNotIn("authorized retailer", low)
        self.assertNotIn("authorized dealer", low)
        # the 1943 run size is not stated: the brand's own pages disagree
        row = self.doc[self.doc.index(">1943<"):]
        row = row[:row.index("</tr>")]
        self.assertNotIn("25,000", row)
        self.assertNotIn("30,000", row)

    def test_structured_data(self):
        lds = [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)<\/script>', self.doc, re.S)]
        types = {d["@type"]: d for d in lds}
        self.assertEqual({"BreadcrumbList", "Article", "FAQPage"}, set(types))
        for q in types["FAQPage"]["mainEntity"]:
            self.assertIn(q["name"], self.doc.replace("&#x27;", "'"))


if __name__ == "__main__":
    unittest.main()
