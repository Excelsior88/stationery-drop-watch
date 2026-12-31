"""PR 1 audit fixes: SDW-02, SDW-16, SDW-17, SDW-19, SDW-21."""
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
import datetime as dt
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import catalog  # noqa: E402
import checker  # noqa: E402
import deliver_webhook  # noqa: E402
import new_in_stock as nis  # noqa: E402
import require_fresh_pages_artifact as guard  # noqa: E402


def _serve(handler_fn):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            handler_fn(self)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _send(handler, status, body=b"", content_type="text/plain"):
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class WebhookDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pending = self.tmp / "pending.json"
        self.change = {
            "at": "2026-12-26T08:00:00+00:00",
            "store_id": "atlas",
            "url": "https://shop.example/weeks",
            "label": "Weeks",
            "from": "sold_out",
            "to": "in_stock",
        }
        self.payload = {"source": "stationery-drop-watch", "changes": [self.change]}

    def _opener(self, status=200, error=None, retry_after=None):
        def open_(req, timeout=10):
            if error:
                raise error
            if status >= 400:
                headers = {"Retry-After": retry_after} if retry_after else {}
                raise urllib.error.HTTPError(req.full_url, status, "no", headers, io.BytesIO(b""))
            class Resp:
                def __init__(self):
                    self.status = status
                    self.headers = {}
                def getcode(self):
                    return status
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False
            return Resp()
        return open_

    def test_http_error_is_not_success_and_event_stays_pending(self):
        ok, status, error = deliver_webhook.deliver(
            self.payload, "https://hooks.example/drop", "key",
            pending_path=self.pending, opener=self._opener(503))
        self.assertFalse(ok)
        self.assertEqual(status, 503)
        pending = json.loads(self.pending.read_text())
        self.assertEqual(len(pending["events"]), 1)
        self.assertEqual(pending["events"][0]["id"], nis.event_id(self.change))
        self.assertFalse(pending["events"][0]["exhausted"])

    def test_timeout_stays_pending(self):
        ok, status, error = deliver_webhook.deliver(
            self.payload, "https://hooks.example/drop", "key",
            pending_path=self.pending, opener=self._opener(error=TimeoutError("timed out")))
        self.assertFalse(ok)
        self.assertIsNone(status)
        self.assertEqual(len(json.loads(self.pending.read_text())["events"]), 1)

    def test_transport_does_not_save_or_print_exception_text(self):
        marker = "private-transport-marker"
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            ok, _, error = deliver_webhook.deliver(
                self.payload, "https://hooks.example/drop", "key",
                pending_path=self.pending, opener=self._opener(error=OSError(marker)))
        self.assertFalse(ok)
        self.assertNotIn(marker, self.pending.read_text() + out.getvalue() + error)
        self.assertNotIn(marker, checker.failure_reason(TimeoutError(marker)))
        self.assertNotIn(marker, checker.failure_reason(ValueError(marker)))
        self.assertEqual(checker.failure_reason(PermissionError(checker.ROBOTS_DISALLOWED)),
                         checker.ROBOTS_DISALLOWED)

    def test_2xx_marks_delivered_and_clears_pending(self):
        deliver_webhook.deliver(
            self.payload, "https://hooks.example/drop", "key",
            pending_path=self.pending, opener=self._opener(503))
        ok, status, error = deliver_webhook.deliver(
            self.payload, "https://hooks.example/drop", "key",
            pending_path=self.pending, opener=self._opener(204))
        self.assertTrue(ok)
        self.assertEqual(status, 204)
        self.assertEqual(json.loads(self.pending.read_text())["events"], [])

    def test_permanent_rejection_is_exhausted_and_visible(self):
        with patch("builtins.print") as printed:
            ok, status, error = deliver_webhook.deliver(
                self.payload, "https://hooks.example/drop", "key",
                pending_path=self.pending, opener=self._opener(401))
        self.assertFalse(ok)
        row = json.loads(self.pending.read_text())["events"][0]
        self.assertTrue(row["exhausted"])
        self.assertTrue(row["permanent"])
        text = " ".join(str(call.args[0]) for call in printed.call_args_list)
        self.assertIn("::error::", text)
        self.assertIn(nis.event_id(self.change), text)

    def test_pending_events_survive_into_the_next_fresh_list(self):
        deliver_webhook.save_pending({"events": [{
            "id": nis.event_id(self.change),
            "change": self.change,
            "attempts": 1,
            "exhausted": False,
        }]}, self.pending)
        merged = nis.merge_pending([], deliver_webhook.pending_changes(self.pending))
        self.assertEqual(merged, [self.change])

    def test_webhook_body_includes_stable_ids(self):
        body = nis.webhook_body([self.change], "2026-12-26T08:00:00+00:00")
        self.assertEqual(body["changes"][0]["id"], nis.event_id(self.change))
        self.assertEqual(nis.event_id(self.change), nis.event_id(dict(self.change)))


class RobotsOutageTests(unittest.TestCase):
    def setUp(self):
        self._delay = patch.object(checker, "DELAY", 0)
        self._delay.start()
        self.addCleanup(self._delay.stop)
        self.cache = Path(tempfile.mkdtemp()) / "robots-cache.json"
        self._cache = patch.object(checker, "robots_cache_path", lambda: self.cache)
        self._cache.start()
        self.addCleanup(self._cache.stop)
        checker.ROBOTS_PAUSED.clear()
        self.addCleanup(checker.ROBOTS_PAUSED.clear)

    def _host(self, robots_status, robots_body=b"", product_hits=None):
        hits = product_hits if product_hits is not None else []

        def handle(h):
            if h.path == "/robots.txt":
                if robots_status == "timeout":
                    raise TimeoutError("robots timeout")
                return _send(h, robots_status, robots_body)
            hits.append(h.path)
            return _send(h, 200, b'{"available": true}', "application/json")

        server = _serve(handle)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        return checker.Host(base), base, hits

    def test_missing_robots_404_allows_checks(self):
        host, base, hits = self._host(404)
        self.assertFalse(host.robots_paused)
        self.assertEqual(host.robots_source, "absent")
        self.assertTrue(host.allowed(base + "/products/x"))
        host.get(base + "/products/x.js")
        self.assertEqual(hits, ["/products/x.js"])

    def test_server_error_without_cache_pauses_and_does_not_fetch_products(self):
        host, base, hits = self._host(503)
        self.assertTrue(host.robots_paused)
        self.assertIn(base, checker.ROBOTS_PAUSED)
        with self.assertRaises(PermissionError) as caught:
            host.get(base + "/products/x.js")
        self.assertIn(checker.ROBOTS_UNAVAILABLE, str(caught.exception))
        self.assertEqual(hits, [])

    def test_timeout_without_cache_pauses(self):
        host = checker.Host.__new__(checker.Host)
        host.base = "https://shop.example"
        host.robots_paused = False
        host.robots_pause_reason = None
        host.robots_source = "live"
        lines, text = checker.Host._robots_fallback(host, "TimeoutError: timed out")
        self.assertTrue(host.robots_paused)
        self.assertEqual(host.robots_pause_reason, "TimeoutError: timed out")
        self.assertEqual(lines, ["User-agent: *", "Disallow: /"])

    def test_valid_cache_is_reused_on_5xx(self):
        checker.remember_robots_policy(
            "https://shop.example", 200, "User-agent: *\nDisallow: /products/\n", path=self.cache)
        host = checker.Host.__new__(checker.Host)
        host.base = "https://shop.example"
        host.robots_paused = False
        host.robots_pause_reason = None
        host.robots_source = "live"
        lines, text = checker.Host._robots_fallback(host, "HTTP 503")
        self.assertFalse(host.robots_paused)
        self.assertEqual(host.robots_source, "cache")
        robots = checker.Robots(lines)
        self.assertFalse(robots.allowed(checker.UA, "https://shop.example/products/x"))

    def test_pause_keeps_history_without_claiming_live_stock(self):
        prev = {"https://shop.example/weeks": {
            "url": "https://shop.example/weeks", "status": "in_stock", "store_id": "atlas",
            "store": "Atlas", "label": "Weeks",
            "checked_at": "2026-12-25T00:00:00+00:00",
            "status_since": "2026-12-25T00:00:00+00:00"}}
        paused = [{
            "url": "https://shop.example/weeks", "status": "unknown", "store_id": "atlas",
            "robots_paused": True, "error": "robots.txt unavailable: HTTP 503"}]
        url = paused[0]["url"]
        paused[0]["checked_at"] = "2026-12-26T00:00:00+00:00"
        old = prev[url]
        for _ in range(2):
            row, = checker.restore_paused_rows(paused, {url: old})
            checker.note_gone(old, row)
            self.assertEqual(checker.note_transition(old, row, [], link_only=set()), [])
            self.assertTrue(row["robots_paused"])
            self.assertEqual(row["status"], "unknown")
            self.assertEqual(row["status_held"], "in_stock")
            self.assertEqual(row["checked_at"], paused[0]["checked_at"])
            self.assertEqual(row["status_since"], prev[url]["status_since"])
            self.assertEqual(row["last_successful_at"], prev[url]["checked_at"])
            old = row
        current = dict(prev[url], checked_at="2026-12-27T00:00:00+00:00")
        self.assertEqual(checker.note_transition(old, current, [], link_only=set()), [])
        self.assertEqual(current["status_since"], prev[url]["status_since"])
        self.assertNotIn("robots_paused", current)
        new, = checker.restore_paused_rows(paused, {})
        self.assertTrue(new["robots_paused"])
        self.assertNotIn("last_successful_at", new)

    def test_pause_does_not_clear_or_confirm_a_missing_listing(self):
        for confirmed in (True, False):
            old = dict(status="unknown", gone=True, gone_confirmed=confirmed, first_seen_gone="then")
            row, = checker.restore_paused_rows([dict(url="x", robots_paused=True, status="unknown")],
                                               {"x": old}, key_fn=lambda r: r["url"])
            checker.note_gone(old, row)
            self.assertTrue(row["gone"])
            self.assertEqual(row["gone_confirmed"], confirmed)
            self.assertEqual(row["first_seen_gone"], "then")


class LinkOnlyParseTests(unittest.TestCase):
    def test_transition_checks_do_not_reparse_stores_json(self):
        cfg = {"stores": [{"id": "linkshop", "link_only": True}, {"id": "atlas"}]}
        ids = checker.link_only_ids(cfg)
        checker.STORES_PARSE_COUNT = 0
        changes = []
        for i in range(2500):
            rec = {"store_id": "atlas", "store": "Atlas", "label": f"Item {i}",
                   "url": f"https://shop.example/{i}", "status": "in_stock",
                   "checked_at": "2026-12-26T08:00:00+00:00"}
            checker.note_transition(None, rec, changes, link_only=ids)
        self.assertEqual(checker.STORES_PARSE_COUNT, 0)
        self.assertEqual(changes, [])

    def test_link_only_shop_still_logs_no_event_when_ids_are_passed(self):
        rec = {"store_id": "linkshop", "store": "Link", "label": "Item",
               "url": "https://shop.example/x", "status": "in_stock",
               "checked_at": "2026-12-26T08:00:00+00:00"}
        self.assertEqual(checker.note_transition(None, rec, [], link_only={"linkshop"}), [])


class CatalogEligibilityTests(unittest.TestCase):
    def setUp(self):
        self.stores = {"stores": [
            {"id": "atlas", "products": [{"url": "https://shop.example/active", "label": "Active"}]},
            {"id": "linkshop", "link_only": True, "products": [{"url": "https://shop.example/link", "label": "Link"}]},
        ]}
        self.inks = {"inks": [{"id": "sailor-x", "listings": [{"url": "https://shop.example/ink"}]}]}

    def test_removed_link_only_and_hidden_rows_are_excluded(self):
        rows = [
            {"url": "https://shop.example/active", "store_id": "atlas", "status": "in_stock"},
            {"url": "https://shop.example/removed", "store_id": "atlas", "status": "sold_out"},
            {"url": "https://shop.example/link", "store_id": "linkshop", "status": "in_stock"},
        ]
        kept = catalog.filter_stock_rows(rows, self.stores)
        self.assertEqual([row["url"] for row in kept], ["https://shop.example/active"])
        self.assertEqual(catalog.recount(kept)["in_stock"], 1)
        self.assertEqual(sum(catalog.recount(kept).values()), 1)

        ink_rows = [
            {"url": "https://shop.example/ink", "store_id": "atlas", "ink_id": "sailor-x", "status": "in_stock"},
            {"url": "https://shop.example/ink", "store_id": "atlas", "ink_id": "sailor-x", "status": "sold_out", "hidden": True},
            {"url": "https://shop.example/old-ink", "store_id": "atlas", "ink_id": "retired", "status": "sold_out"},
        ]
        public = catalog.filter_ink_rows(ink_rows, self.stores, self.inks)
        self.assertEqual(len(public), 1)
        self.assertEqual(catalog.recount(public)["in_stock"], 1)

    def test_notification_inputs_use_the_same_active_filter(self):
        self.assertTrue(catalog.notification_stock_change(
            {"url": "https://shop.example/active", "store_id": "atlas"}, self.stores))
        self.assertFalse(catalog.notification_stock_change(
            {"url": "https://shop.example/removed", "store_id": "atlas"}, self.stores))
        self.assertFalse(catalog.notification_ink_change(
            {"url": "https://shop.example/old-ink", "store_id": "atlas", "ink_id": "retired"},
            self.stores, self.inks))

    def test_ink_history_keeps_non_hidden_events(self):
        self.assertTrue(catalog.ink_history_eligible({"url": "https://shop.example/old-ink"}))
        self.assertFalse(catalog.ink_history_eligible({"url": "https://shop.example/old-ink", "hidden": True}))


class FreshnessGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "data" / "inks").mkdir(parents=True)

    def _write(self, stock_finished, ink_finished):
        (self.tmp / "data" / "stock.json").write_text(json.dumps({
            "run_started": stock_finished, "run_finished": stock_finished,
            "products": [{"url": "https://shop.example/x", "status": "sold_out"}],
        }))
        (self.tmp / "data" / "inks" / "stock.json").write_text(json.dumps({
            "run_started": ink_finished, "run_finished": ink_finished,
            "products": [{"url": "https://shop.example/ink", "status": "sold_out"}],
        }))

    def test_older_stock_or_ink_cannot_replace_the_live_release(self):
        live_stock = {"run_finished": "2026-12-26T08:10:00+00:00"}
        live_ink = {"run_finished": "2026-12-26T08:10:00+00:00"}
        self._write("2026-12-26T07:40:00+00:00", "2026-12-26T08:10:00+00:00")
        with self.assertRaises(guard.DeployRefused) as caught:
            guard.older_than_live(self.tmp, live_stock=live_stock, live_ink=live_ink)
        self.assertIn("older than live stock", str(caught.exception))
        self._write("2026-12-26T08:10:00+00:00", "2026-12-26T07:40:00+00:00")
        with self.assertRaises(guard.DeployRefused) as caught:
            guard.older_than_live(self.tmp, live_stock=live_stock, live_ink=live_ink)
        self.assertIn("older than live ink", str(caught.exception))

    def test_equal_or_newer_observations_are_accepted(self):
        live = {"run_finished": "2026-12-26T08:10:00+00:00"}
        self._write("2026-12-26T08:10:00+00:00", "2026-12-26T08:40:00+00:00")
        finished = guard.older_than_live(self.tmp, live_stock=live, live_ink=live)
        self.assertEqual(finished, dt.datetime(2026, 12, 26, 8, 10, tzinfo=dt.timezone.utc))

    def test_workflows_gate_publication_and_share_one_lock(self):
        checker_wf = (ROOT / ".github/workflows/check-and-deploy.yml").read_text()
        pages = (ROOT / ".github/workflows/cloudflare-pages.yml").read_text()
        tests = (ROOT / ".github/workflows/tests.yml").read_text()
        self.assertIn("python -m pytest tests -q", tests)
        self.assertIn("needs: test", checker_wf)
        self.assertIn("pull_request:", tests)
        self.assertIn("needs: test", checker_wf)
        self.assertIn("group: sdw-production-publish", checker_wf)
        self.assertIn("uses: ./.github/workflows/cloudflare-pages.yml", checker_wf)
        self.assertIn("workflow_call:", pages)
        self.assertNotIn("concurrency:", pages)  # already inside the caller's lock
        self.assertIn("require_fresh_pages_artifact.py live-guard site", checker_wf)
        self.assertIn("deliver_webhook.py", checker_wf)
        self.assertNotIn("curl -sS -o /dev/null -w '%{http_code}'", checker_wf)


if __name__ == "__main__":
    unittest.main()
