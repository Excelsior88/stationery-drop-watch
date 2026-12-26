"""A checker run that started before new catalog listings landed must not drop them."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import keep_unseen_catalog_stock as keep  # noqa: E402
import build_site as site  # noqa: E402


class KeepUnseenCatalogStockTests(unittest.TestCase):
    def test_missing_catalog_rows_are_copied_from_main(self):
        stores = {"stores": [
            {"id": "sterlingink", "products": [{"url": "https://sterling-ink.com/products/a", "section": "tomoe"}]},
            {"id": "yoseka", "products": [{"url": "https://yosekastationery.com/products/b"}]},
        ]}
        run = {"products": [{"url": "https://yosekastationery.com/products/b", "status": "in_stock"}],
               "summary": {"in_stock": 1, "preorder": 0, "coming_soon": 0, "sold_out": 0, "unknown": 0}}
        main = {"products": [
            {"url": "https://yosekastationery.com/products/b", "status": "sold_out"},
            {"url": "https://sterling-ink.com/products/a", "status": "in_stock", "section": "tomoe"},
            {"url": "https://example.com/gone", "status": "sold_out"},
        ]}
        merged, n = keep.merge(run, main, stores)
        self.assertEqual(n, 1)
        urls = [row["url"] for row in merged["products"]]
        self.assertEqual(urls, ["https://yosekastationery.com/products/b", "https://sterling-ink.com/products/a"])
        self.assertEqual(merged["products"][0]["status"], "in_stock")  # this run's check wins
        self.assertEqual(merged["summary"]["in_stock"], 2)

    def test_link_only_and_already_checked_rows_are_left_alone(self):
        stores = {"stores": [
            {"id": "jetpens", "link_only": True, "products": [{"url": "https://www.jetpens.com/x"}]},
            {"id": "atlas", "products": [{"url": "https://www.atlasstationers.com/products/c"}]},
        ]}
        run = {"products": [{"url": "https://www.atlasstationers.com/products/c", "status": "sold_out"}]}
        main = {"products": [
            {"url": "https://www.jetpens.com/x", "status": "in_stock"},
            {"url": "https://www.atlasstationers.com/products/c", "status": "in_stock"},
        ]}
        merged, n = keep.merge(run, main, stores)
        self.assertEqual(n, 0)
        self.assertEqual(merged["products"], run["products"])


class CatalogTrackerNavTests(unittest.TestCase):
    def test_tomoe_stays_with_the_other_restock_trackers(self):
        labels = [label for _, label in site.NAV_TRACKERS]
        self.assertIn("Tomoe River planners", labels)
        self.assertEqual(labels[labels.index("Field Notes") + 1], "Tomoe River planners")
        self.assertEqual(site.SECTIONS["tomoe"]["nav"], "Tomoe River planners")
        self.assertEqual(site.SECTIONS["tomoe"]["slug"], "tomoe-river-planners")
        self.assertIn("tomoe", site.LIVE)
        home = (ROOT / "site" / "index.html").read_text()
        self.assertIn('href="/tomoe-river-planners/">Tomoe River planners</a>', home)
        self.assertIn("https://stationerydropwatch.com/tomoe-river-planners/</loc>",
                      (ROOT / "site" / "sitemap.xml").read_text())


if __name__ == "__main__":
    unittest.main()
