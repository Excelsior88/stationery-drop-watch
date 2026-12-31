"""Offline fixtures for unreadable Shopify endpoints and dead-link review."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import checker
import review_listings

SHOP = "https://shop.example"
URL = SHOP + "/products/planner"
ITEM = {"label": "2027 Planner · Black", "type": "Planner", "url": URL}
STORE = {"name": "Shop", "platform": "shopify", "id": "shop", "url": SHOP, "products": [ITEM]}
VARIANT = dict(ITEM, url=URL + "?variant=7", variant_id=7)


def response(url, body="", status=200, content="text/html; charset=utf-8"):
    r = requests.Response()
    r.status_code, r.url, r._content = status, url, body.encode()
    r.headers["content-type"] = content
    return r


def offer(status, url=URL):
    return {"@type": "Offer", "url": url, "availability": status}


def markup(offers, url=URL):
    obj = {"@context": "https://schema.org", "@type": "Product", "url": url, "offers": offers}
    return '<script type="application/ld+json">' + json.dumps(obj) + "</script>"


def check(html, product=ITEM, js_status=404, **page_kwargs):
    store = dict(STORE, products=[product])
    with mock.patch.object(checker, "Host") as host, mock.patch.object(checker, "shop_currency", return_value="USD"):
        h = host.return_value
        h.robots_paused = False
        h.get.side_effect = [response(URL + ".js", status=js_status), response(body=html, **{"url": URL, **page_kwargs})]
        rows = checker.check_shopify_store(store)
        return rows[0], [call.args[0] for call in h.get.call_args_list]


class FallbackTests(unittest.TestCase):
    def test_exact_offer_in_compact_or_escaped_json_ld_costs_no_extra_requests(self):
        for value, status in (("InStock", "in_stock"), ("PreOrder", "preorder"),
                              ("https://schema.org/OutOfStock", "sold_out"), ("BackOrder", "preorder")):
            row, calls = check(markup(offer(value)).replace("https://", r"https:\/\/"))
            self.assertEqual(calls, [URL + ".js", URL])
            self.assertEqual(row["status"], status)
            self.assertEqual(row["method"], "html schema.org")
            self.assertNotIn("price_cents", row)

    def test_unrelated_content_cannot_trigger_a_restock(self):
        page = '<a href="https://schema.org/InStock">Related product</a>' + markup(offer("https://schema.org/InStock"), URL + "-2")
        row, _ = check(page)
        self.assertEqual(row["status"], "unknown")
        prior = dict(row, status="sold_out", status_since="2026-12-29T12:00:00+00:00")
        self.assertEqual(checker.note_transition(prior, row, [], set()), [])
        self.assertEqual(row["status_held"], "sold_out")
        self.assertEqual(row["status_since"], prior["status_since"])

    def test_exact_recovery_after_a_hold_preserves_transition_rules(self):
        old = {"status": "unknown", "status_held": "sold_out"}
        row, _ = check(markup(offer("PreOrder")))
        events = checker.note_transition(old, row, [], set())
        self.assertEqual([(e["from"], e["to"], e["url"]) for e in events], [("sold_out", "preorder", URL)])
        self.assertEqual(checker.note_transition(row, check(markup(offer("PreOrder")))[0], [], set()), [])

    def test_no_assumption_from_redirect_bad_content_or_unrelated_page(self):
        for attrs in (dict(url=SHOP + "/"), dict(url="https://other.example/products/planner"),
                      dict(status=403), dict(status=429), dict(content="application/json")):
            row, _ = check(markup(offer("InStock")), **attrs)
            self.assertEqual(row["status"], "unknown")
            self.assertNotIn("gone_now", row)

    def test_missing_malformed_ambiguous_or_wrong_offers_stay_unknown(self):
        for html in ("", "<script type='application/ld+json'>{</script>", markup(None),
                     markup(offer("InStock", URL + "-2")), markup(offer("Unknown")), markup({"@type": "Offer", "availability": "InStock"}),
                     markup(offer("https://example.org/InStock")), markup(offer("InStock", VARIANT["url"])),
                     markup([offer("InStock"), offer("SoldOut")]), markup([offer("InStock"), {}]),
                     markup(offer("InStock")) + markup(offer("PreOrder")),
                     markup(offer("InStock")).replace("@context", "context"),
                     markup(offer("InStock")).replace("Product", "ItemList"),
                     markup(offer("InStock")).replace("Offer", "AggregateOffer")):
            with self.subTest(html=html):
                self.assertEqual(check(html)[0]["status"], "unknown")

    def test_variant_can_use_only_its_own_explicit_offer(self):
        html = markup([offer("InStock", URL + "?variant=8"), offer("SoldOut", VARIANT["url"])])
        row, calls = check(html, VARIANT, js_status=410)
        self.assertEqual(calls, [URL + ".js", URL])
        self.assertEqual((row["status"], row["url"]), ("sold_out", VARIANT["url"]))
        self.assertEqual(check(markup(offer("PreOrder", VARIANT["url"])), VARIANT)[0]["status"], "preorder")

    def test_unidentified_or_conflicting_variant_cannot_inherit_stock(self):
        for offers in (offer("InStock"), offer("InStock", URL + "?variant=8"),
                       offer("InStock", VARIANT["url"] + "&variant=8"),
                       [offer("InStock", VARIANT["url"]), offer("SoldOut", VARIANT["url"])]):
            row, _ = check(markup(offers), VARIANT)
            self.assertEqual(row["status"], "unknown")
            self.assertIn("HTTP 200 on page", row["error"])
            self.assertNotIn("gone_now", row)

    def test_invalid_variant_configuration_cannot_fall_back_to_product_stock(self):
        for item in (dict(ITEM, url=VARIANT["url"]), dict(VARIANT, variant_id=8),
                     dict(VARIANT, variant_id=True), dict(VARIANT, variant_id="7"),
                     dict(VARIANT, url=VARIANT["url"] + "&variant=8")):
            row, calls = check(markup(offer("InStock", VARIANT["url"])), item)
            self.assertEqual(calls, [])
            self.assertEqual(row["status"], "unknown")
            if type(item.get("variant_id")) is int:
                self.assertIn(f"variant {item['variant_id']} ", row["error"])
            else:
                self.assertEqual(row["error"], "variant ID missing or invalid")

    def test_invalid_variant_still_contributes_to_scan_progress(self):
        # The configuration guard must use the same completion path as an HTTP failure.
        products = [dict(VARIANT, url=f"{URL}-{i}?variant=7", variant_id=8) for i in range(20)]
        counts = []
        with mock.patch.object(checker, "Host") as host, mock.patch.object(checker, "shop_currency", return_value="USD"):
            host.return_value.robots_paused = False
            # The pre-checkpoint branch has no callback. Require it on every build with #381.
            checkpoints = (ROOT / "scripts" / "stock_checkpoint.py").exists()
            options = {"progress": lambda done: counts.append(len(done))} if checkpoints else {}
            rows = checker.check_shopify_store(dict(STORE, products=products), **options)
        host.return_value.get.assert_not_called()
        self.assertEqual(counts, [10, 20] if checkpoints else [])
        self.assertEqual([r["url"] for r in rows], [p["url"] for p in products])
        self.assertTrue(all(r["status"] == "unknown" and "variant 8" in r["error"] for r in rows))

    def test_denial_or_throttle_does_not_expand_requests(self):
        for code in (401, 403, 429, 503):
            for item in (ITEM, VARIANT):
                row, calls = check(markup(offer("InStock", item["url"])), item, js_status=code)
                self.assertEqual(calls, [URL + ".js"])
                self.assertEqual(row["status"], "unknown")

    def test_missing_page_stays_unknown_and_still_requires_confirmation(self):
        row, _ = check(markup(offer("InStock", VARIANT["url"])), VARIANT, status=410)
        first = checker.note_gone(None, row)
        self.assertFalse(first["gone_confirmed"])
        second = checker.note_gone(first, check("", VARIANT, status=404)[0])
        self.assertTrue(second["gone_confirmed"])
        self.assertEqual(second["status"], "unknown")


class SuggestionTests(unittest.TestCase):
    def test_exact_variant_keeps_query_and_ignores_available_sibling(self):
        new = {"handle": "new-name", "title": "2027 Planner", "variants": [
            {"id": 7, "available": False}, {"id": 8, "available": True}]}
        before = copy.deepcopy(new)
        suggestions = checker.find_candidates(STORE, VARIANT, [new])
        self.assertEqual(len(suggestions), 1)
        self.assertEqual(suggestions[0]["url"], SHOP + "/products/new-name?variant=7")
        self.assertEqual(suggestions[0]["matched_on"], "variant ID match")
        self.assertFalse(suggestions[0]["available"])
        self.assertEqual(before, new)

    def test_color_or_year_match_is_insufficient_for_a_variant(self):
        same_color = {"handle": "black", "title": "2027 Planner Black", "variants": [{"id": 8, "available": True}]}
        self.assertEqual(checker.find_candidates(STORE, VARIANT, [same_color]), [])
        self.assertEqual(checker.find_candidates(STORE, VARIANT, [dict(same_color, variants=[{"id": 7}, {"id": 7}])]), [])
        self.assertEqual(checker.find_candidates(STORE, dict(VARIANT, url=VARIANT["url"] + "&variant=8"), [same_color]), [])

    def test_identifier_requires_explicit_matching_evidence(self):
        cand = {"url": SHOP + "/products/moved?variant=7", "title": ITEM["label"], "matched_on": "variant ID match"}
        verdict = review_listings.candidate_evidence
        self.assertEqual(verdict(VARIANT, cand), "missing_variant_proof")
        self.assertEqual(verdict(VARIANT, dict(cand, variant_id=8)), "missing_variant_proof")
        self.assertEqual(verdict(VARIANT, dict(cand, variant_id=7)), "identifier_for_review")
        self.assertEqual(verdict(ITEM, dict(cand, url=URL + "-new")), "missing_variant_proof")
        jan = dict(cand, url=URL + "-new", matched_on="JAN/SKU match")
        self.assertEqual(verdict(ITEM, jan), "name_only")

    def test_catalog_handle_cannot_insert_another_query_or_path(self):
        for handle in ("x?variant=123", "../x", "//other.example", None):
            self.assertEqual(checker.find_candidates(STORE, ITEM, [{"handle": handle, "title": "Black"}]), [])

    def test_name_suggestions_flag_incompatible_products(self):
        self.assertIn("year differs", checker.mismatch_flags("2027 A6 English", "2026 A6 English"))
        self.assertIn("product type differs", checker.mismatch_flags("Chicago Notebooks", "Chicago Flag Notepad"))
        flags = checker.mismatch_flags("B6 Hardcover Squared", "B5 Flexcover Plain")
        self.assertEqual(flags, ["size differs", "binding differs", "ruling differs"])
        c = checker.find_candidates(STORE, ITEM, [{"handle": "black", "title": "Black"}])
        self.assertIn("only design words match", c[0]["flags"])


class InventoryTests(unittest.TestCase):
    def test_snapshot_review_is_offline_read_only_and_skips_cleared_evidence(self):
        def unknown(product, **extra):
            return dict(product, status="unknown", store_id="shop", **extra)
        stock = {"run_finished": "now", "products": [
            unknown(VARIANT, gone_confirmed=True, first_seen_gone="then"),
            unknown(ITEM, error="HTTP 404 on .js, HTTP 200 on page, no availability markup"),
            unknown(dict(VARIANT, url=URL + "?variant=8"), error="HTTP 404 on .js"),
            unknown(ITEM, error="named variants do not share one availability"),
            unknown(ITEM, gone=True), unknown(ITEM, error="TimeoutError"), dict(ITEM, status="in_stock")]}
        entry = {"status": "gone", "store_id": "shop", "candidates": [
            {"url": URL + "-new", "title": "Black", "matched_on": "design name match"}]}
        dead = {"listings": {URL: dict(entry, status="cleared"), VARIANT["url"]: entry}}
        before = copy.deepcopy((stock, dead))
        with mock.patch.object(checker, "Host", side_effect=AssertionError("no requests")):
            report = review_listings.report(stock, dead)
        self.assertEqual(before, (stock, dead))
        self.assertEqual((report["listings"], report["unknown"]), (7, 6))
        self.assertEqual(report["counts"], dict.fromkeys(review_listings.ACTIONS, 1))
        self.assertEqual(report["candidate_counts"], {"missing_variant_proof": 1})
        entry["status"] = "cleared"
        self.assertFalse(review_listings.report(stock, dead)["candidate_counts"])
