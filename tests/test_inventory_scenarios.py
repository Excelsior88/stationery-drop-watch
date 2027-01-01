"""Controlled examples. No requests or writes to checker state."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import build_site as site, ink_tracker, mass_block_guard
from listing_rows import assert_listing_rows
from test_inventory_snapshot import index_rows
from reviewed_urls import APPROVED_MOVES, check_moves, reviewed_url

CASES = json.loads((Path(__file__).parent / "fixtures/inventory/scenarios.json").read_text())


class InventoryScenarios(unittest.TestCase):
    def test_fox_red_status_is_per_listing_and_only_confirmed_removals_lose_links(self):
        other = dict(CASES["listing"], **CASES["mixed"])
        for observation in CASES["observations"]:
            with self.subTest(observation=observation):
                row = dict(CASES["listing"], **observation)
                rows = [row, other]
                doc = site.status_rows(rows)
                assert_listing_rows(self, doc, rows)
                expected = "gone_confirmed" if row.get("gone_confirmed") else row["status"]
                self.assertEqual(site.listing_facet(row)["st"], expected)
                self.assertEqual(site.listing_facet(other)["st"], "in_stock")
                urls = [item["url"] for item in site.listing_item_list("Test", rows)["itemListElement"]]
                self.assertEqual(urls, [other["url"]] if row.get("gone_confirmed") else [row["url"], other["url"]])

    def test_table_rejects_missing_rows_wrong_targets_and_dead_links(self):
        row = dict(CASES["listing"], status="unknown")
        gone = dict(row, gone=True, gone_confirmed=True)
        for broken, expected in (("", row), (site.status_rows([row]).replace("variant=17", "variant=18"), row),
                                 (site.status_rows([row]), gone), (site.status_rows([gone]), row)):
            with self.subTest(broken=broken), self.assertRaises(AssertionError):
                assert_listing_rows(self, broken, [expected])

    def test_duplicate_and_malformed_observations_are_detected(self):
        row = dict(CASES["listing"], status="in_stock")
        for rows in ([row, row], [dict(row, canonical="")], [dict(row, status="maybe")],
                     [dict(row, gone=True)], [dict(row, gone_confirmed=True)],
                     [dict(row, checked_at="2025-01-01T00:00:00+00:00")]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                index_rows(rows, "canonical")

    def test_titles(self):
        for raw, display in CASES["renamed"]:
            self.assertEqual(site.display_title(raw), display)

    def test_outage_is_contained_and_recovery_clears_the_hold(self):
        for case in CASES["outages"]:
            self.assertEqual(mass_block_guard.decide(*case["stock"], *case["ink"])[0], case["hold"], case)

    def test_retirement_while_last_observation_is_still_saved(self):
        row = CASES["retiring"]
        retired = {}
        now = "2026-03-02T00:00:00+00:00"
        self.assertEqual(ink_tracker.retire([row, dict(row, status="unknown")], retired, now), [])
        self.assertEqual(ink_tracker.retire([row], retired, now), [row["ink_id"]])
        with patch.object(site, "INK_ROWS", [row]), patch.object(site, "INK_RETIRED", retired), \
                patch.object(site, "INK_CHANGES", []):
            doc = site.build_inks()[1]
            self.assertIn("<h2>No longer tracked</h2>", doc)
            self.assertIn(row["ink"], doc)
            self.assertNotIn(f'id="ink-{row["ink_id"]}"', doc)
            self.assertNotIn(f'href="{row["url"]}"', doc)

    def test_handle_changes_require_review_and_preserve_shop_product_and_variant(self):
        row, new = CASES["listing"], CASES["moved"]
        old, shop, product = row["url"], row["store_id"], row["canonical"]
        moved = dict(row, url=new, status="in_stock")
        item = dict(url=new, canonical=product, variant_id=17)
        store = dict(id=shop, platform="shopify", products=[item])
        cfg = dict(stores=[store])
        with patch.dict(APPROVED_MOVES, {}, clear=True):
            self.assertNotEqual(reviewed_url(old), new)
            APPROVED_MOVES[old] = (new, shop, product)
            self.assertEqual(reviewed_url(old), new)
            check_moves(cfg, [moved])
            for changes in (dict(variant_id=18), dict(canonical="wrong")):
                with patch.dict(item, changes), self.assertRaises(AssertionError):
                    check_moves(cfg, [moved])
            for rows in ([], [dict(moved, store_id="other")], [dict(moved, canonical="wrong")]):
                with self.assertRaises(AssertionError):
                    check_moves(cfg, rows)
            for bad in (new.replace("paper.test", "wrong.test"), new.replace("17", "19"),
                        new.replace("https:", "http:"), new + "#fragment", old):
                APPROVED_MOVES[old] = (bad, shop, product)
                with self.subTest(bad=bad), self.assertRaises(AssertionError):
                    reviewed_url(old)
