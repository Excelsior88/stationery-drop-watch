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
    return dict(handle="blue", title="Blue", available=available, variants=[dict(id=7, available=available)])


def response(data):
    return SimpleNamespace(status_code=200, ok=True, headers={"content-type": "application/json"},
                           json=lambda: data)


def observe(data, *, url=URL, variant_id=None, expect_fetch=True):
    listing = dict(url=url, variant_id=variant_id)
    shop = dict(SHOP, products=[dict(SHOP["products"][0], **listing)])
    host = SimpleNamespace(get=Mock(return_value=response(data)))
    with patch.object(checker, "shop_currency", return_value=None):
        stock = checker.check_shopify_store(shop, host=host)[0]
    ink = ink_tracker.check_shop("paper", shop, [dict(INK, **listing)], {}, host=host)[0]
    assert [call.args for call in host.get.call_args_list] == ([(URL + ".js",)] * 2 if expect_fetch else [])
    return stock, ink


class RetailerEvidence(unittest.TestCase):
    def assert_no_transition(self, rows, prior):
        for row in rows:
            events = []
            checker.note_transition(dict(status=prior, status_since="earlier"), row, events, link_only=set())
            self.assertEqual(events, [])
            self.assertEqual(row["status"], "unknown")
            self.assertEqual(row["status_held"], prior)
            self.assertEqual(row["status_since"], "earlier")
            self.assertTrue(row["error"])
            self.assertNotIn("gone_now", row)

    def test_wrong_or_missing_handle_never_creates_a_sale_or_restock(self):
        for available, prior in ((False, "in_stock"), (True, "sold_out")):
            missing = product(available)
            del missing["handle"]
            for data in (missing, dict(missing, handle="other-ink"), dict(missing, handle="blue-large")):
                with self.subTest(data=data):
                    self.assert_no_transition(observe(data), prior)
                    self.assert_no_transition(observe(data, url=URL + "?variant=7", variant_id=7), prior)

    def test_variant_requires_the_exact_numeric_id_even_on_a_bare_product_url(self):
        for url in (URL, URL + "?variant=7"):
            for wrong in (8, "7", None):
                with self.subTest(url=url, wrong=wrong):
                    data = dict(product(True), variants=[dict(id=wrong, available=True)])
                    self.assert_no_transition(observe(data, url=url, variant_id=7), "sold_out")
            mixed = product(True)
            mixed["variants"] = [dict(id=8, available=True), dict(id=7, available=False)]
            for row in observe(mixed, url=url, variant_id=7):
                self.assertEqual(row["status"], "sold_out")
                self.assertEqual(row["total_variants"], 1)

    def test_variant_query_and_catalog_must_agree_before_fetching(self):
        for query, vid in (("?variant=8", 7), ("?variant=7", None), ("?variant=7&variant=8", 7),
                           ("", True), ("", "7"), ("", 0)):
            with self.subTest(query=query, vid=vid):
                rows = observe(product(True), url=URL + query, variant_id=vid, expect_fetch=False)
                self.assert_no_transition(rows, "sold_out")

    def test_wrong_product_cannot_create_or_consume_a_real_variant_restock(self):
        readings = [product(False), dict(product(True), handle="other"), product(True),
                    dict(product(False), handle="other"), product(True)]
        prior = [None, None]
        events = [[], []]
        for step, data in enumerate(readings):
            for feed, row in enumerate(observe(data, url=URL + "?variant=7", variant_id=7)):
                row["checked_at"] = f"2027-01-01T12:0{step}:00+00:00"
                checker.note_transition(prior[feed], row, events[feed], link_only=set())
                prior[feed] = row
        for changes in events:
            self.assertEqual([(e["from"], e["to"], e["at"]) for e in changes],
                             [("sold_out", "in_stock", "2027-01-01T12:02:00+00:00")])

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
