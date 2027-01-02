"""Dec 5, 2026 (owner approved): dead-link checks. (a) new stores.json URLs must be live at add time, (b) a listing whose page
and .js both 404 is 'gone' (still status unknown, never an announced change) and a confirmed one is recorded for the CEO,
(c) a gone Shopify listing gets candidate replacement URLs from the shop's own feed, never auto-applied."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import checker  # noqa: E402
import new_in_stock  # noqa: E402
import verify_new_listings as gate  # noqa: E402

T1, T2, T3 = "2026-12-06T10:00:00+00:00", "2026-12-06T10:30:00+00:00", "2026-12-06T11:00:00+00:00"
DEAD = "https://shop.example/products/hobonichi-techo-2027-weeks-eng-liberty-fabrics-floral-remedy-4580812709934"
STORE = {"id": "shop", "name": "Shop", "url": "https://shop.example/", "platform": "shopify", "cols": ["hobonichi"],
         "products": [{"canonical": "weeks-floral-remedy", "label": "Weeks · Liberty Fabrics: Floral Remedy", "type": "Weeks", "url": DEAD,
                       "source_title": "Hobonichi Techo 2027 Weeks ENG - Liberty Fabrics: Floral Remedy"}]}


class Resp:
    def __init__(self, code, body=None, ctype="application/json", text=""):
        self.status_code, self._b, self.headers, self.text = code, body, {"content-type": ctype}, text or json.dumps(body or {})
    ok = property(lambda s: s.status_code < 400)
    def json(self):
        if self._b is None: raise ValueError("no json")
        return self._b


class FakeHost:
    """Answers by URL suffix; unknown URLs 404. Records requests."""
    def __init__(self, routes):
        self.routes, self.seen, self.cache, self.base = routes, [], {}, "https://shop.example"
    def get(self, url, check_robots=True):
        self.seen.append(url)
        v = self.routes.get(url, Resp(404, text="nf", ctype="text/html"))
        if isinstance(v, BaseException): raise v
        return v


def run_store(routes, store=STORE):
    h = FakeHost(routes)
    with mock.patch.object(checker, "Host", lambda base: h), mock.patch.object(checker, "shop_currency", lambda *_: "USD"):
        return checker.check_shopify_store(store), h


class GoneDetectionTests(unittest.TestCase):
    def test_page_and_js_404_marks_gone_but_stays_unknown(self):
        rows, _ = run_store({})
        r = rows[0]
        self.assertEqual(r["status"], "unknown")
        self.assertTrue(r["gone_now"])
        self.assertIn("HTTP 404 on .js, HTTP 404 on page", r["error"])

    def test_410_counts_as_gone(self):
        rows, _ = run_store({DEAD + ".js": Resp(410, text="x"), DEAD: Resp(410, text="x", ctype="text/html")})
        self.assertTrue(rows[0]["gone_now"])

    def test_js_404_but_page_200_is_not_gone(self):
        rows, _ = run_store({DEAD: Resp(200, text="<html>no schema</html>", ctype="text/html")})
        self.assertNotIn("gone_now", rows[0])

    def test_timeout_403_and_500_are_not_gone(self):
        for js, page in ((OSError("timed out"), None), (Resp(403, text="x"), Resp(403, text="x", ctype="text/html")),
                         (Resp(500, text="x"), Resp(500, text="x", ctype="text/html"))):
            routes = {DEAD + ".js": js}
            if page: routes[DEAD] = page
            rows, _ = run_store(routes)
            self.assertNotIn("gone_now", rows[0], (js, page))
            self.assertEqual(rows[0]["status"], "unknown")

    def test_variant_listing_404_confirms_with_the_page(self):
        st = json.loads(json.dumps(STORE)); st["products"][0]["variant_id"] = 5
        rows, h = run_store({}, st)
        self.assertTrue(rows[0]["gone_now"])
        self.assertIn(DEAD, h.seen)
        rows, _ = run_store({DEAD: Resp(200, text="ok", ctype="text/html")}, st)
        self.assertNotIn("gone_now", rows[0])

    def test_working_listing_is_untouched(self):
        js = {"handle": DEAD.rsplit("/", 1)[1], "title": "X", "available": True,
              "variants": [{"id": 1, "available": True, "title": "Default Title", "price": 100}]}
        rows, _ = run_store({DEAD + ".js": Resp(200, js)})
        self.assertEqual(rows[0]["status"], "in_stock")
        self.assertNotIn("gone_now", rows[0])


class GoneStateTests(unittest.TestCase):
    def rec(self, at, gone=True):
        r = {"store_id": "shop", "store": "Shop", "canonical": "c", "label": "L", "url": DEAD, "checked_at": at, "status": "unknown", "error": "HTTP 404"}
        if gone: r["gone_now"] = True
        return r

    def test_first_run_is_gone_not_confirmed_second_run_confirms_and_keeps_first_seen(self):
        r1 = checker.note_gone(None, self.rec(T1))
        self.assertEqual((r1["gone"], r1["first_seen_gone"], r1["gone_confirmed"]), (True, T1, False))
        self.assertNotIn("gone_now", r1)
        r2 = checker.note_gone(r1, self.rec(T2))
        self.assertEqual((r2["first_seen_gone"], r2["gone_confirmed"]), (T1, True))
        r3 = checker.note_gone(r2, self.rec(T3))
        self.assertEqual((r3["first_seen_gone"], r3["gone_confirmed"]), (T1, True))

    def test_a_verified_recovery_resets_everything(self):
        r1 = checker.note_gone(None, self.rec(T1)); r2 = checker.note_gone(r1, self.rec(T2))
        r3 = checker.note_gone(r2, dict(self.rec(T3, gone=False), status="in_stock", error=None))
        for k in ("gone", "first_seen_gone", "gone_confirmed", "gone_now"):
            self.assertNotIn(k, r3)
        r4 = checker.note_gone(r3, self.rec("2026-12-06T11:30:00+00:00"))
        self.assertEqual((r4["first_seen_gone"], r4["gone_confirmed"]), ("2026-12-06T11:30:00+00:00", False))

    def test_error_preserves_confirmed_removal_but_breaks_a_single_missing_streak(self):
        first = checker.note_gone(None, self.rec(T1))
        failed = checker.note_gone(first, dict(self.rec(T2, False), error="timeout"))
        self.assertNotIn("gone", failed)
        self.assertFalse(checker.note_gone(failed, self.rec(T3))["gone_confirmed"])
        old = checker.note_gone(first, self.rec(T2))
        ledger = checker.update_dead_links({}, [old], [STORE], T2)
        for error in ("HTTP 503", "invalid product", "timeout", "HTTP 403"):
            row = checker.note_gone(old, dict(self.rec(T3, False), error=error))
            self.assertEqual((row["gone"], row["gone_confirmed"], row["first_seen_gone"]), (True, True, T1))
            self.assertEqual(checker.note_transition(old, row, [], link_only=set()), [])
            lookup = mock.Mock()
            self.assertEqual(ledger, checker.update_dead_links(
                ledger, [row], [STORE], T3, catalog_for=lookup, unverified={DEAD}))
            lookup.assert_not_called()
            back = dict(self.rec("2026-12-06T11:30:00+00:00", False), status="in_stock", error=None)
            self.assertEqual(checker.note_transition(row, checker.note_gone(row, back), [], link_only=set()), [])
            self.assertNotIn("gone", back)

    def test_gone_row_never_becomes_a_change_or_an_alert(self):
        old = {"status": "sold_out", "checked_at": T1, "first_seen": T1, "status_since": T1}
        r = checker.note_gone(old, self.rec(T2))
        changes = checker.note_transition(old, r, [])
        self.assertEqual(changes, [])
        self.assertEqual(r["status"], "unknown")
        # coming back after being gone: unknown -> in_stock is not announced either (same as any unknown row)
        back = {"store_id": "shop", "store": "Shop", "label": "L", "url": DEAD, "checked_at": T3, "status": "in_stock"}
        self.assertEqual(checker.note_transition(r, checker.note_gone(r, back), []), [])
        self.assertEqual(new_in_stock.fresh_in_stock([], []), [])

    def test_gone_fields_do_not_change_the_visitor_status_summary(self):
        r = checker.note_gone(None, self.rec(T1))
        self.assertEqual(r["status"], "unknown")   # build_site renders "unknown" as the existing "Couldn't check"

    def test_status_changed_ignores_only_timestamps(self):
        src = (ROOT / "scripts/status_changed.py").read_text()
        self.assertIn('"data/dead-links.json"', src)
        for k in ("last_seen_gone", "candidates_checked_at"):
            self.assertIn(f'"{k}"', src)
        self.assertNotIn('"first_seen_gone"', src.split("VOLATILE")[1].split("\n")[0])


CATALOG = [
    {"handle": "hobonichi-techo-2027-weeks-eng-liberty-fabrics-floral-remedy-4580812709999", "title": "Hobonichi Techo 2027 Weeks ENG - Liberty Fabrics: Floral Remedy",
     "variants": [{"sku": "4580812709934", "barcode": None, "available": True}]},
    {"handle": "hobonichi-techo-2027-weeks-jpn-liberty-fabrics-floral-remedy-4580812709514", "title": "Hobonichi Techo 2027 Weeks JPN - Liberty Fabrics: Floral Remedy",
     "variants": [{"sku": "4580812709514", "available": False}]},
    {"handle": "hobonichi-techo-2027-weeks-eng-moomin-at-the-table-4580812709842", "title": "Hobonichi Techo 2027 Weeks ENG - Moomin: At the Table",
     "variants": [{"sku": "4580812709842", "available": True}]},
    {"handle": "hobonichi-techo-a6-original-planner-cover-liberty-floral-remedy", "title": "A6 Cover Floral Remedy",
     "variants": [{"sku": "x", "available": True}]},
]


class CandidateTests(unittest.TestCase):
    def row(self):
        return {"url": DEAD, "label": "Weeks · Liberty Fabrics: Floral Remedy", "title": "Hobonichi Techo 2027 Weeks ENG - Liberty Fabrics: Floral Remedy"}

    def test_jan_match_is_first_and_design_matches_follow_with_flags(self):
        c = checker.find_candidates(STORE, self.row(), CATALOG)
        self.assertEqual(c[0]["url"], "https://shop.example/products/hobonichi-techo-2027-weeks-eng-liberty-fabrics-floral-remedy-4580812709999")
        self.assertEqual(c[0]["matched_on"], "JAN/SKU match")
        by = {x["url"].rsplit("/", 1)[1]: x for x in c}
        jpn = by["hobonichi-techo-2027-weeks-jpn-liberty-fabrics-floral-remedy-4580812709514"]
        self.assertEqual((jpn["matched_on"], jpn["flags"]), ("design name match", ["edition differs"]))
        cover = by["hobonichi-techo-a6-original-planner-cover-liberty-floral-remedy"]
        self.assertIn("size differs", cover["flags"])
        self.assertNotIn("moomin", " ".join(by))
        self.assertIn("product type differs", checker.mismatch_flags("Hobonichi Techo 2027 Weeks ENG - Bow & Tie: Sheep",
                                                                       "Hobonichi Techo Small Drawer Pouch (Bow & Tie: Sheep)"))
        self.assertEqual(checker.mismatch_flags("Hobonichi Techo 2027 Weeks ENG - X", "Hobonichi Techo 2027 Weeks ENG - X"), [])

    def test_dead_url_and_already_tracked_urls_are_excluded_and_list_is_capped(self):
        st = json.loads(json.dumps(STORE))
        st["products"].append({"url": "https://shop.example/products/hobonichi-techo-2027-weeks-jpn-liberty-fabrics-floral-remedy-4580812709514"})
        cat = CATALOG + [{"handle": DEAD.rsplit("/", 1)[1], "title": "Floral Remedy", "variants": [{"sku": "4580812709934"}]}]
        urls = [x["url"] for x in checker.find_candidates(st, self.row(), cat)]
        self.assertNotIn(DEAD, urls)
        self.assertFalse(any(u.endswith("4580812709514") for u in urls))
        many = [{"handle": f"floral-remedy-{i}", "title": "Floral Remedy", "variants": []} for i in range(20)]
        self.assertEqual(len(checker.find_candidates(STORE, self.row(), many)), checker.CANDIDATE_MAX)

    def test_catalog_reader_pages_the_tracked_collection_and_stops(self):
        page = {"products": [{"handle": f"p{i}"} for i in range(250)]}
        h = FakeHost({"https://shop.example/collections/hobonichi/products.json?limit=250&page=1": Resp(200, page),
                      "https://shop.example/collections/hobonichi/products.json?limit=250&page=2": Resp(200, {"products": [{"handle": "last"}]})})
        cat = checker.shopify_catalog(STORE, host=h)
        self.assertEqual(len(cat), 251)
        self.assertFalse(any("/products.json?" in u and "collections" not in u for u in h.seen))


class DeadLinksRecordTests(unittest.TestCase):
    def row(self, confirmed=True, url=DEAD):
        return {"store_id": "shop", "store": "Shop", "canonical": "weeks-floral-remedy", "label": "Weeks · Liberty Fabrics: Floral Remedy", "url": url,
                "title": "Hobonichi Techo 2027 Weeks ENG - Liberty Fabrics: Floral Remedy", "status": "unknown", "error": "HTTP 404 on .js, HTTP 404 on page",
                "gone": True, "first_seen_gone": T1, "gone_confirmed": confirmed}

    def test_unconfirmed_gone_is_not_recorded(self):
        d = checker.update_dead_links({}, [self.row(False)], [STORE], T1, catalog_for=lambda s: CATALOG)
        self.assertEqual(d["listings"], {})
        self.assertEqual(d["events"], [])

    def test_confirmed_gone_opens_one_pending_event_with_candidates_then_only_moves_last_seen(self):
        calls = []
        def cat(s): calls.append(s["id"]); return CATALOG
        d1 = checker.update_dead_links({}, [self.row()], [STORE], T2, catalog_for=cat)
        e = d1["listings"][DEAD]
        self.assertEqual((e["status"], e["first_seen_gone"], e["confirmed_at"]), ("gone", T1, T2))
        self.assertEqual(e["candidates"][0]["matched_on"], "JAN/SKU match")
        self.assertEqual([(x["kind"], x["review"]) for x in d1["events"]], [("gone", "pending")])
        d2 = checker.update_dead_links(d1, [self.row()], [STORE], T3, catalog_for=cat)
        self.assertEqual(len(d2["events"]), 1)
        self.assertEqual(d2["listings"][DEAD]["last_seen_gone"], T3)
        self.assertEqual(calls, ["shop"])  # standing alert does not re-search the shop inside 24 h
        later = "2026-12-07T11:00:00+00:00"
        checker.update_dead_links(d2, [self.row()], [STORE], later, catalog_for=cat)
        self.assertEqual(calls, ["shop", "shop"])

    def test_clears_when_back_or_removed_and_never_for_other_states(self):
        d1 = checker.update_dead_links({}, [self.row()], [STORE], T2, catalog_for=lambda s: [])
        back = dict(self.row(), gone=False, gone_confirmed=False, status="in_stock"); back.pop("first_seen_gone")
        d2 = checker.update_dead_links(d1, [back], [STORE], T3, catalog_for=lambda s: [])
        self.assertEqual((d2["listings"][DEAD]["status"], d2["listings"][DEAD]["cleared_because"]), ("cleared", "listing no longer gone"))
        d3 = checker.update_dead_links(d1, [], [STORE], T3, catalog_for=lambda s: [])
        self.assertEqual(d3["listings"][DEAD]["cleared_because"], "listing removed from stores.json")

    def test_catalog_failure_still_records_the_alert(self):
        def boom(s): raise RuntimeError("shop down")
        d = checker.update_dead_links({}, [self.row()], [STORE], T2, catalog_for=boom)
        self.assertEqual(d["listings"][DEAD]["candidates"], [])
        self.assertEqual(d["listings"][DEAD]["status"], "gone")

    def test_non_shopify_store_gets_no_candidate_search(self):
        st = dict(STORE, platform="hobonichi")
        called = []
        d = checker.update_dead_links({}, [self.row()], [st], T2, catalog_for=lambda s: called.append(1) or CATALOG)
        self.assertEqual((called, d["listings"][DEAD]["candidates"]), ([], []))

    def test_write_prints_a_warning_and_writes_file_only_when_needed(self):
        tmp = Path(tempfile.mkdtemp()) / "dead-links.json"
        out = []
        with mock.patch("builtins.print", lambda *a, **k: out.append(" ".join(map(str, a)))):
            checker.write_dead_links([STORE], [self.row(False)], T1, path=tmp, catalog_for=lambda s: CATALOG)
            self.assertFalse(tmp.exists())
            checker.write_dead_links([STORE], [self.row()], T2, path=tmp, catalog_for=lambda s: CATALOG)
        self.assertTrue(tmp.exists())
        self.assertTrue(any(o.startswith("::warning::dead link:") and DEAD in o for o in out), out)
        self.assertEqual(json.loads(tmp.read_text())["events"][0]["kind"], "gone")

    def test_default_dead_links_path_follows_patched_root(self):
        """checker.main() must not write the repo's real data/dead-links.json when tests patch ROOT."""
        repo_file = ROOT / "data" / "dead-links.json"
        before = repo_file.read_bytes() if repo_file.exists() else None
        tmp = Path(tempfile.mkdtemp())
        (tmp / "data").mkdir()
        with mock.patch.object(checker, "ROOT", tmp):
            self.assertEqual(checker.dead_links_path(), tmp / "data" / "dead-links.json")
            checker.write_dead_links([STORE], [self.row()], T2, catalog_for=lambda s: CATALOG)
        self.assertTrue((tmp / "data" / "dead-links.json").exists())
        after = repo_file.read_bytes() if repo_file.exists() else None
        self.assertEqual(before, after)

    def test_dead_links_file_is_not_published(self):
        src = (ROOT / "scripts/build_site.py").read_text()
        self.assertNotIn("dead-links", src)


class NewListingGateTests(unittest.TestCase):
    def cfg(self, *urls, link_only=False, platform="shopify"):
        return {"stores": [{"id": "shop", "name": "Shop", "url": "https://shop.example/", "platform": platform, "link_only": link_only,
                            "products": [{"url": u, "label": "L"} for u in urls]}]}

    def test_only_added_urls_are_checked_and_link_only_and_blocked_are_exempt(self):
        base = self.cfg("https://shop.example/products/a")
        new = self.cfg("https://shop.example/products/a", "https://shop.example/products/b")
        self.assertEqual([p["url"] for _, p in gate.added_listings(base, new)], ["https://shop.example/products/b"])
        self.assertEqual(gate.added_listings(base, self.cfg("https://shop.example/products/b", link_only=True)), [])
        self.assertEqual(gate.added_listings(base, self.cfg("https://shop.example/products/b", platform="blocked")), [])
        self.assertEqual(len(gate.added_listings({}, new)), 2)

    def verify(self, routes, product=None, sleeps=None):
        store = self.cfg("u")["stores"][0]
        product = product or {"url": "https://shop.example/products/b"}
        h = FakeHost(routes)
        return gate.verify_listing(store, product, h, sleep=(sleeps.append if sleeps is not None else lambda s: None)), h

    GOOD = {"title": "B", "variants": [{"id": 7, "available": True}]}

    def test_200_product_json_passes_and_url_query_is_dropped_for_js(self):
        (res, _), h = self.verify({"https://shop.example/products/b.js": Resp(200, self.GOOD)}, {"url": "https://shop.example/products/b?variant=7", "variant_id": 7})
        self.assertEqual(res, "ok")
        self.assertEqual(h.seen, ["https://shop.example/products/b.js"])

    def test_404_and_410_fail_hard_without_retrying(self):
        for code in (404, 410):
            (res, detail), h = self.verify({"https://shop.example/products/b.js": Resp(code, text="x")})
            self.assertEqual(res, "gone", detail)
            self.assertEqual(len(h.seen), 1)

    def test_200_without_product_json_and_missing_variant_fail(self):
        (res, _), _ = self.verify({"https://shop.example/products/b.js": Resp(200, None, ctype="text/html", text="<html>")})
        self.assertEqual(res, "bad")
        (res, _), _ = self.verify({"https://shop.example/products/b.js": Resp(200, self.GOOD)}, {"url": "https://shop.example/products/b", "variant_id": 99})
        self.assertEqual(res, "bad")

    def test_403_timeout_and_5xx_are_unverified_not_failures_and_5xx_retries(self):
        (res, _), h = self.verify({"https://shop.example/products/b.js": Resp(403, text="x")})
        self.assertEqual((res, len(h.seen)), ("unverified", 1))
        sleeps = []
        (res, detail), h = self.verify({"https://shop.example/products/b.js": OSError("timed out")}, sleeps=sleeps)
        self.assertEqual((res, len(h.seen), sleeps), ("unverified", gate.RETRIES, [gate.BACKOFF, gate.BACKOFF * 2]))
        (res, _), h = self.verify({"https://shop.example/products/b.js": Resp(503, text="x")})
        self.assertEqual((res, len(h.seen)), ("unverified", gate.RETRIES))
        self.assertEqual(gate.failures([("s", "u", "unverified", "")]), [])

    def test_transient_error_then_success_passes(self):
        h = FakeHost({})
        answers = iter([OSError("reset"), Resp(200, self.GOOD)])
        def get(url, check_robots=True):
            h.seen.append(url); v = next(answers)
            if isinstance(v, BaseException): raise v
            return v
        h.get = get
        res, _ = gate.verify_listing(self.cfg("u")["stores"][0], {"url": "https://shop.example/products/b"}, h, sleep=lambda s: None)
        self.assertEqual((res, len(h.seen)), ("ok", 2))

    def test_robots_block_is_unverified(self):
        h = FakeHost({"https://shop.example/products/b.js": PermissionError(checker.ROBOTS_DISALLOWED)})
        res, detail = gate.verify_listing(self.cfg("u")["stores"][0], {"url": "https://shop.example/products/b"}, h)
        self.assertEqual(res, "unverified")
        self.assertIn("robots", detail)

    def test_hobonichi_checks_the_page(self):
        store = {"id": "1101", "platform": "hobonichi", "url": "https://www.1101.com/store/techo/en/"}
        h = FakeHost({"https://www.1101.com/store/techo/en/2027/pc/detail_cover/x/": Resp(200, text="ok", ctype="text/html")})
        self.assertEqual(gate.verify_listing(store, {"url": "https://www.1101.com/store/techo/en/2027/pc/detail_cover/x/"}, h)[0], "ok")
        self.assertEqual(gate.verify_listing(store, {"url": "https://www.1101.com/nope/"}, h)[0], "gone")

    def test_verify_listings_uses_one_host_per_shop_and_never_requests_a_link_only_host(self):
        made = []
        def factory(base):
            made.append(base); return FakeHost({"https://shop.example/products/a.js": Resp(200, self.GOOD), "https://shop.example/products/b.js": Resp(404, text="x")})
        pairs = [(self.cfg("u")["stores"][0], {"url": "https://shop.example/products/a"}), (self.cfg("u")["stores"][0], {"url": "https://shop.example/products/b"})]
        res = gate.verify_listings(pairs, host_factory=factory, sleep=lambda s: None)
        self.assertEqual([(r[1].rsplit("/", 1)[1], r[2]) for r in res], [("a", "ok"), ("b", "gone")])
        self.assertEqual(len(made), 1)
        self.assertEqual(len(gate.failures(res)), 1)
        # real Host refuses link-only shops before any request
        cfg = json.loads((ROOT / "stores.json").read_text())
        lo = next(s for s in cfg["stores"] if s.get("link_only"))
        with self.assertRaises(checker.LinkOnlyHostError):
            checker.Host(lo["url"].rstrip("/"))

    def test_main_exit_codes(self):
        base = self.cfg("https://shop.example/products/a")
        new = self.cfg("https://shop.example/products/a", "https://shop.example/products/b")
        with mock.patch.object(gate, "_git_show", return_value=base), \
             mock.patch.object(gate, "verify_listings", return_value=[("shop", "https://shop.example/products/b", "gone", "HTTP 404")]), \
             mock.patch.object(Path, "read_text", return_value=json.dumps(new)):
            self.assertEqual(gate.main(["--base-ref", "origin/main"]), 1)
        with mock.patch.object(gate, "_git_show", return_value=base), \
             mock.patch.object(gate, "verify_listings", return_value=[("shop", "u", "unverified", "timeout")]), \
             mock.patch.object(Path, "read_text", return_value=json.dumps(new)):
            self.assertEqual(gate.main(["--base-ref", "origin/main"]), 0)
        with mock.patch.object(gate, "_git_show", return_value=None):
            self.assertEqual(gate.main(["--base-ref", "nope"]), 0)

    def test_workflow_and_builder_use_the_gate(self):
        wf = (ROOT / ".github/workflows/verify-new-listings.yml").read_text()
        self.assertIn("scripts/verify_new_listings.py --base-ref", wf)
        self.assertIn("pull_request:", wf)
        self.assertIn("stores.json", wf)
        self.assertIn("verify_listings", (ROOT / "build_stores.py").read_text())


if __name__ == "__main__":
    unittest.main()
