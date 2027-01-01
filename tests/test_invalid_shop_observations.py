"""An unreadable response cannot create either side of a restock."""
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

from scripts import checker, ink_tracker


URL = "https://paper.example/products/blue"
SHOP = dict(id="paper", name="Paper", platform="shopify", url="https://paper.example",
            products=[dict(url=URL, label="Blue", type="Paper", canonical="blue")])
INK = dict(ink_id="blue", ink="Blue", brand="Example", hidden=False, url=URL)


def product(available):
    return dict(title="Blue", available=available, variants=[dict(id=7, available=available)])


def response(data):
    return SimpleNamespace(status_code=200, ok=True, headers={"content-type": "application/json"},
                           json=lambda: data)


def observe(data):
    host = SimpleNamespace(get=Mock(return_value=response(data)))
    with patch.object(checker, "shop_currency", return_value=None):
        stock = checker.check_shopify_store(SHOP, host=host)[0]
    ink = ink_tracker.check_shop("paper", SHOP, [INK], {}, host=host)[0]
    assert host.get.call_count == 2
    return stock, ink


class RetailerEvidence(unittest.TestCase):
    def test_both_feeds_reject_invalid_products(self):
        for data in ({}, [], {"available": "false"}, product(1), product(None), product("false"),
                     dict(product(False), available=True), dict(product(True), variants=[]),
                     dict(product(True), variants=[None]), dict(product(True), variants=[dict(id=7)])):
            with self.subTest(data=data):
                for row in observe(data):
                    self.assertEqual(row["status"], "unknown")
                    self.assertTrue(row["error"])

    def test_failed_observations_never_create_events_or_hide_a_real_restock(self):
        for index in range(2):
            before, events = None, []
            readings = [{}, {"available": "false"}, product(True), {}, product(True),
                        product(False), product("false"), product(True), product(True)]
            for i, data in enumerate(readings):
                row = observe(data)[index]
                row["checked_at"] = f"2027-01-01T12:0{i}:00+00:00"
                checker.note_transition(before, row, events, link_only=set())
                before = row
            self.assertEqual([(r["from"], r["to"]) for r in events],
                             [("in_stock", "sold_out"), ("sold_out", "in_stock")])
            self.assertEqual(events[-1]["at"], "2027-01-01T12:07:00+00:00")

    def test_duplicate_or_string_variant_evidence_cannot_prove_stock(self):
        for variants in ([dict(id=7, available=True)] * 2, [dict(id=7, available="false")]):
            with self.assertRaises(ValueError):
                checker.classify_shopify_variant(dict(product(True), variants=variants), 7)

    def test_bad_official_item_is_isolated_from_its_neighbor(self):
        store = dict(SHOP, products=[dict(SHOP["products"][0], source_key=key, url=URL+key)
                                    for key in ("bad", "good")])
        good = dict(soldout=0, sales={"x": dict(soldout=0, unreleased=0)})
        for bad in ([], {}, dict(good, sales={"x": {}}), dict(good, sales={"x": 0}),
                    dict(good, sales=[]), dict(good, soldout="0")):
            host = SimpleNamespace(get=Mock(return_value=response({"items": {"bad": bad, "good": good}})))
            with patch.object(checker, "Host", return_value=host):
                rows = checker.check_hobonichi(store)
            self.assertEqual([r["status"] for r in rows], ["unknown", "in_stock"])
            self.assertEqual(host.get.call_count, 1)
