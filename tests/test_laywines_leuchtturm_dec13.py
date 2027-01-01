"""Dec 13, 2026: 29 verified Laywine's Leuchtturm1917 rows.

15 dotted variants on the dot grid tracker (Hardcover Medium A5 and Medium A5 120G)
and 14 ruled, squared and blank variants on Everyday notebooks.
"""
import json
import re
import unittest
from pathlib import Path

from reviewed_urls import reviewed_url

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

NEW_URLS = {
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696219660587",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=51393331790123",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=51393331855659",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=51393331822891",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=51393331757355",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696229490987",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696219758891",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696219791659",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696219889963",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=68311995679019",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=68311995744555",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=68311995810091",
    "https://laywines.com/products/leuchtturm1917-medium-a5-edition-120g-hardcover-notebook?variant=49747300614443",
    "https://laywines.com/products/leuchtturm1917-medium-a5-edition-120g-hardcover-notebook?variant=49747300679979",
    "https://laywines.com/products/leuchtturm1917-medium-a5-edition-120g-hardcover-notebook?variant=49747300778283",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696206618923",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=51393331659051",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=51393331724587",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=51393331691819",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=51393331626283",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696229458219",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696206651691",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696206749995",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696206815531",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=68311995711787",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=68311995777323",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=68311995842859",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696219726123",
    "https://laywines.com/products/leuchtturm1917-medium-hardcover-notebook-1?variant=49696219693355",
}
DOT = {"lt-hardcover-a5", "lt-120g-a5"}
EVERYDAY = {"lt-hardcover-a5-ruled", "lt-hardcover-a5-squared", "lt-hardcover-a5-blank"}
# Live checker rows may be "unknown" after a transient shop blip; that is a valid recorded status.
LIVE_STATUSES = {"in_stock", "preorder", "coming_soon", "sold_out", "unknown"}


class LaywinesLeuchtturmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.stock = {p["url"]: p for p in json.loads((ROOT / "data" / "stock.json").read_text())["products"]}
        cls.lay = next(s for s in cls.cfg["stores"] if s["id"] == "laywines")
        cls.expected_urls = {reviewed_url(url) for url in NEW_URLS}
        cls.rows = [p for p in cls.lay["products"] if p["url"] in cls.expected_urls]

    def test_twenty_nine_rows_match_variant_conventions(self):
        self.assertEqual(len(self.rows), 29)
        self.assertEqual({p["url"] for p in self.rows}, self.expected_urls)
        for p in self.rows:
            self.assertFalse(any(k.startswith("_") for k in p), p["url"])
            self.assertEqual(set(p) - {"section"}, {"canonical", "label", "type", "url", "variant_id", "source_title"})
            self.assertEqual(p["url"].split("?variant=")[1], str(p["variant_id"]))
            self.assertIsInstance(p["variant_id"], int)
            if p["canonical"] in DOT:
                self.assertNotIn("section", p)
                self.assertEqual(p["type"], "Dot grid notebook")
                self.assertIn(" · dotted · ", p["label"])
            else:
                self.assertIn(p["canonical"], EVERYDAY)
                self.assertEqual(p.get("section"), "everyday")
                self.assertIn(p["type"], {"Ruled notebook", "Squared notebook", "Blank notebook"})

    def test_checker_classified_every_new_row(self):
        for p in self.rows:
            rec = self.stock[p["url"]]
            self.assertEqual(rec["store_id"], "laywines")
            self.assertIn(rec["status"], LIVE_STATUSES, p["url"])
            if rec["status"] != "unknown":
                self.assertIsNone(rec.get("error"), p["url"])
                self.assertEqual(rec["method"], "shopify .js variant")
            if p.get("section"):
                self.assertEqual(rec.get("section"), "everyday")
            else:
                self.assertNotIn("section", rec)

    def test_partner_order_and_leuchtturm_shop_count(self):
        self.assertEqual(site.PARTNER_LEAD, ("bosc", "laywines"))
        self.assertEqual(site.N_STORES, 34)  # +4 indie Tomoe River planner brand stores, Dec 26, 2026
        self.assertEqual(site.leuchtturm_independent_count(), 13)
        for sec in ("dotgrid", "everyday"):
            shops = [s["id"] for s in site.section_shops(sec)]
            self.assertEqual(shops[:2], ["bosc", "laywines"], sec)
        for slug in (site.DOTGRID_SLUG, site.EVERYDAY_SLUG):
            group = next(g for g in site.GROUPS if g["slug"] == slug)
            doc = site.build_group(group)[1]
            select = doc.split('data-filter="store"', 1)[1].split("</select>", 1)[0]
            opts = re.findall(r'<option value="([^"]*)"', select)
            self.assertEqual(opts[1:3], ["bosc", "laywines"], slug)
            for body in re.findall(r"<tbody>(.*?)</tbody>", doc, re.S):
                ins = re.findall(r'<tr data-store="([^"]+)" data-status="in_stock"', body)
                if "bosc" in ins and "laywines" in ins:
                    self.assertLess(ins.index("bosc"), ins.index("laywines"), slug)


if __name__ == "__main__":
    unittest.main()
