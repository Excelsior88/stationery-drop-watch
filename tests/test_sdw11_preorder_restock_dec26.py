"""SDW-11 (Dec 26, 2026): shared preorder restock rule for alerts and the site counter."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from restock_rule import BUYABLE, NOT_BUYABLE, is_restock_event  # noqa: E402
import scripts.build_site as site  # noqa: E402
import scripts.new_in_stock as new_in_stock  # noqa: E402


def event(frm, to):
    return {"from": frm, "to": to, "at": "2026-12-26T12:00:00+00:00",
            "store_id": "fixture", "store": "Fixture", "label": "Test", "url": "https://example.test/p"}


class SharedPreorderRestockRuleTests(unittest.TestCase):
    def test_shared_module_matches_build_site_export(self):
        self.assertIs(site.is_restock_event, is_restock_event)
        self.assertEqual(site.BUYABLE, BUYABLE)
        self.assertEqual(site.NOT_BUYABLE, NOT_BUYABLE)

    def test_sold_out_to_preorder_is_a_restock(self):
        ev = event("sold_out", "preorder")
        self.assertTrue(is_restock_event(ev))
        self.assertEqual(new_in_stock.fresh_in_stock([], [ev]), [ev])

    def test_coming_soon_to_preorder_is_a_restock(self):
        ev = event("coming_soon", "preorder")
        self.assertTrue(is_restock_event(ev))
        self.assertEqual(new_in_stock.fresh_in_stock([], [ev]), [ev])

    def test_in_stock_to_preorder_is_not_a_restock(self):
        ev = event("in_stock", "preorder")
        self.assertFalse(is_restock_event(ev))
        self.assertEqual(new_in_stock.fresh_in_stock([], [ev]), [])

    def test_preorder_to_in_stock_is_not_a_restock(self):
        ev = event("preorder", "in_stock")
        self.assertFalse(is_restock_event(ev))
        self.assertEqual(new_in_stock.fresh_in_stock([], [ev]), [])

    def test_sold_out_to_in_stock_still_alerts(self):
        ev = event("sold_out", "in_stock")
        self.assertTrue(is_restock_event(ev))
        self.assertEqual(new_in_stock.fresh_in_stock([], [ev]), [ev])

    def test_coming_soon_to_sold_out_is_not_a_restock(self):
        ev = event("coming_soon", "sold_out")
        self.assertFalse(is_restock_event(ev))
        self.assertEqual(new_in_stock.fresh_in_stock([], [ev]), [])


if __name__ == "__main__":
    unittest.main()
