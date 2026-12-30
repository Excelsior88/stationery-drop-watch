"""Dec 26 2026 recheck: R1, R2, R8, R10, and SDW-10."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402
import new_in_stock as nis  # noqa: E402

SITE = ROOT / "site"
ALLOWLIST = SITE / "functions" / "api" / "_canonical-items.js"
TSUKI = (
    "nt-tsuki-160",
    "nt-tsuki-dark-academia",
    "nt-tsuki-ravens-secret",
    "nt-tsuki-violet-nocturne",
)
APP = (ROOT / "site/assets/app.js").read_text(encoding="utf-8")
PREFS = (ROOT / "site/functions/api/email-prefs.js").read_text(encoding="utf-8")
WORKFLOW = (ROOT / ".github/workflows/check-and-deploy.yml").read_text(encoding="utf-8")


def allowlist_ids(text):
    return set(json.loads("[" + text.split("new Set([", 1)[1].split("])", 1)[0] + "]"))


def file_digest(path):
    path = Path(path)
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SharedFilterSourceTests(unittest.TestCase):
    def test_ink_only_visibility_pass_is_gone(self):
        self.assertNotIn("Hide the other inks", APP)
        self.assertNotIn("card.hidden = !hit", APP)
        self.assertIn('wrap.querySelector("#ink-store-note")', APP)
        self.assertIn("filteredCardCopy", APP)
        self.assertIn("dataset.fullHtml", APP)
        self.assertNotIn('matched.length + " matching shops"', APP)

    def test_email_prefs_distinguishes_lookup_failure(self):
        self.assertIn("retryLoadPage", PREFS)
        self.assertIn("couldn't load your current alert choices", PREFS)
        self.assertIn("Try again", PREFS)
        self.assertIn('name="loaded"', PREFS)


class WatchAllowlistTests(unittest.TestCase):
    def test_server_allowlist_matches_monitored_watch_rule(self):
        allowed = allowlist_ids(ALLOWLIST.read_text(encoding="utf-8"))
        watchable = set(site.watchable_canonical_ids())
        self.assertEqual(allowed, watchable)
        self.assertEqual(allowed, {cid for cid in site.CANON_IDS if site.item_is_watchable(cid)})
        link_only_only = {
            row.get("canonical")
            for row in site.LINK_ROWS
            if row.get("canonical") and row.get("canonical") not in site.MONITORED_CANON_IDS
        }
        self.assertTrue(set(TSUKI) <= link_only_only)
        for cid in TSUKI:
            self.assertNotIn(cid, allowed, cid)
            self.assertFalse(site.item_is_watchable(cid), cid)
        self.assertTrue(allowed.isdisjoint(link_only_only))
        static_ids = set()
        for path in SITE.rglob("*.html"):
            static_ids.update(
                part.split('"', 1)[0]
                for part in path.read_text(encoding="utf-8").split('data-alert-item="')[1:]
            )
        self.assertTrue(static_ids)
        self.assertTrue(static_ids <= allowed)
        self.assertLess(len(allowed), len(site.CANON_IDS))
        self.assertEqual(len(site.CANON_IDS) - len(allowed), len(link_only_only))


class TestPingIsolationTests(unittest.TestCase):
    def test_workflow_isolates_diagnostic_pings(self):
        self.assertIn("inputs.test_ping != true", WORKFLOW)
        self.assertIn("Send diagnostic test ping", WORKFLOW)
        self.assertIn("python scripts/new_in_stock.py --test-ping /tmp/test_ping.json", WORKFLOW)
        self.assertIn("python scripts/deliver_webhook.py --payload /tmp/test_ping.json --test", WORKFLOW)
        ping = WORKFLOW.split("name: Ping drop-alert webhook", 1)[1].split("name:", 1)[0]
        self.assertNotIn("inputs.test_ping", ping.split("run:", 1)[0].replace("inputs.test_ping != true", ""))
        self.assertNotIn("TEST_PING", ping)
        collect = WORKFLOW.split("name: Collect new in-stock changes", 1)[1].split("name:", 1)[0]
        self.assertIn("inputs.test_ping != true", collect)
        commit = WORKFLOW.split("name: Commit data changes", 1)[1].split("name:", 1)[0]
        self.assertIn("inputs.test_ping != true", commit)
        pending = WORKFLOW.split("name: Commit pending webhook state", 1)[1].split("name:", 1)[0]
        self.assertIn("inputs.test_ping != true", pending)
        checker = WORKFLOW.split("name: Run stock checker", 1)[1].split("name:", 1)[0]
        self.assertIn("inputs.test_ping != true", checker)

    def test_successful_test_ping_leaves_pending_and_new_events_intact(self):
        pending_event = {
            "at": "2026-12-26T12:00:00+00:00",
            "store_id": "atlas",
            "store": "Atlas Stationers",
            "label": "Pending notebook",
            "url": "https://example.test/pending",
            "from": "sold_out",
            "to": "in_stock",
        }
        new_event = {
            "at": "2026-12-26T18:00:00+00:00",
            "store_id": "goulet",
            "store": "The Goulet Pen Company",
            "label": "New notebook",
            "url": "https://example.test/new",
            "from": "sold_out",
            "to": "in_stock",
        }
        work = Path("/tmp/sdw-test-ping-fixture")
        if work.exists():
            shutil.rmtree(work)
        (work / "data" / "inks").mkdir(parents=True)
        pending_path = work / "data" / "pending-webhooks.json"
        changes_path = work / "data" / "changes.json"
        stock_path = work / "data" / "stock.json"
        pending_path.write_text(json.dumps({"events": [{"id": nis.event_id(pending_event), "change": pending_event, "attempts": 1}]}) + "\n")
        changes_path.write_text(json.dumps([pending_event, new_event], indent=1) + "\n")
        stock_path.write_text(json.dumps({"products": [
            {"store_id": "atlas", "url": pending_event["url"], "label": pending_event["label"], "status": "in_stock", "status_since": pending_event["at"]},
            {"store_id": "goulet", "url": new_event["url"], "label": new_event["label"], "status": "in_stock", "status_since": new_event["at"]},
        ]}) + "\n")
        before = {p: file_digest(p) for p in (pending_path, changes_path, stock_path)}

        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                received.append(json.loads(self.rfile.read(length) or b"{}"))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 8799), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = os.environ.copy()
        env["DROP_WEBHOOK_URL"] = "http://127.0.0.1:8799/hook"
        env["DROP_WEBHOOK_KEY"] = "test-key"
        env["TEST_PING"] = "true"
        payload = work / "test_ping.json"
        try:
            built = subprocess.run(
                [sys.executable, str(ROOT / "scripts/new_in_stock.py"), "--test-ping", str(payload)],
                cwd=work, env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            body = json.loads(payload.read_text())
            self.assertTrue(body.get("test"))
            self.assertEqual(len(body.get("changes") or []), 1)
            self.assertEqual(body["changes"][0]["label"], "Diagnostic test ping")
            delivered = subprocess.run(
                [sys.executable, str(ROOT / "scripts/deliver_webhook.py"), "--payload", str(payload), "--test",
                 "--pending", str(pending_path)],
                cwd=work, env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(delivered.returncode, 0, delivered.stdout + delivered.stderr)
        finally:
            server.shutdown()
            server.server_close()

        self.assertEqual(len(received), 1)
        self.assertTrue(received[0].get("test"))
        after = {p: file_digest(p) for p in (pending_path, changes_path, stock_path)}
        self.assertEqual(before, after)
        kept = json.loads(pending_path.read_text())
        self.assertEqual(len(kept["events"]), 1)
        self.assertEqual(kept["events"][0]["change"]["url"], pending_event["url"])
        self.assertEqual([row["url"] for row in json.loads(changes_path.read_text())], [pending_event["url"], new_event["url"]])

        # The next regular collection still sees the pending event and the newly discovered one.
        subprocess.run(["git", "init"], cwd=work, check=True, capture_output=True)
        changes_path.write_text(json.dumps([pending_event], indent=1) + "\n")
        subprocess.run(["git", "add", "data"], cwd=work, check=True, capture_output=True)
        subprocess.run(["git", "-c", "user.email=test@example.test", "-c", "user.name=test", "commit", "-m", "history"],
                       cwd=work, check=True, capture_output=True)
        changes_path.write_text(json.dumps([pending_event, new_event], indent=1) + "\n")
        (work / "stores.json").write_text(json.dumps({"stores": [
            {"id": row["store_id"], "products": [row]} for row in (pending_event, new_event)]}))
        collected = work / "fresh.json"
        run = subprocess.run(
            [sys.executable, str(ROOT / "scripts/new_in_stock.py"), "--pending", str(pending_path), str(collected)],
            cwd=work, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        fresh = json.loads(collected.read_text())
        urls = {row["url"] for row in fresh}
        self.assertIn(pending_event["url"], urls)
        self.assertIn(new_event["url"], urls)


class BrowserRecheckTests(unittest.TestCase):
    def _chrome_ready(self):
        chrome = "/usr/local/bin/google-chrome"
        return Path(chrome).exists() and Path("/tmp/qa-browser/node_modules/puppeteer-core").exists()

    def _serve_site(self, port):
        server = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
            cwd=SITE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(30):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/limited-edition-fountain-pen-ink/", timeout=1).read()
                break
            except Exception:
                time.sleep(0.1)
        return server

    def test_ink_store_filters_across_sixteen_shops(self):
        if not self._chrome_ready():
            self.skipTest("Chrome or puppeteer-core is not available")
        env = os.environ.copy()
        env["NODE_PATH"] = "/tmp/qa-browser/node_modules"
        env["SITE_ORIGIN"] = "http://127.0.0.1:8795"
        server = self._serve_site(8795)
        try:
            run = subprocess.run(["node", str(ROOT / "tests/ink_store_filter_browser.mjs")],
                                 cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        finally:
            server.kill()
            server.wait(timeout=5)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("browser ink store filters ok", run.stdout)

    def test_store_filter_listing_counts_and_clear_all(self):
        if not self._chrome_ready():
            self.skipTest("Chrome or puppeteer-core is not available")
        env = os.environ.copy()
        env["NODE_PATH"] = "/tmp/qa-browser/node_modules"
        env["SITE_ORIGIN"] = "http://127.0.0.1:8796"
        server = self._serve_site(8796)
        try:
            run = subprocess.run(["node", str(ROOT / "tests/store_tally_browser.mjs")],
                                 cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
        finally:
            server.kill()
            server.wait(timeout=5)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("browser store tally ok", run.stdout)


if __name__ == "__main__":
    unittest.main()
