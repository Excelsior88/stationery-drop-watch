"""Dec 26 2026 recheck PR 3: R9, R11, R12, SDW-08, and SDW-09."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import deliver_webhook  # noqa: E402
import new_in_stock as nis  # noqa: E402
import require_fresh_pages_artifact as guard  # noqa: E402

WORKFLOW = (ROOT / ".github/workflows/check-and-deploy.yml").read_text(encoding="utf-8")
PREFS = (ROOT / "site/functions/api/email-prefs.js").read_text(encoding="utf-8")
TAGS = (ROOT / "site/functions/api/_sdw-tags.js").read_text(encoding="utf-8")
HOME_TITLE = "Hobonichi, dot grid and ink restock tracker · Drop Watch"


def stock_change(**extra):
    row = {
        "at": "2026-12-26T12:00:00+00:00",
        "store_id": "atlas",
        "store": "Atlas Stationers",
        "label": "Weeks",
        "url": "https://shop.example/weeks",
        "from": "sold_out",
        "to": "in_stock",
    }
    row.update(extra)
    return row


def recorded_row(change, status=None):
    return {
        "store_id": change["store_id"],
        "url": change["url"],
        "label": change["label"],
        "status": status or change["to"],
        "status_since": change["at"],
    }


class SourceGuardTests(unittest.TestCase):
    def test_homepage_title_and_signup_are_unchanged(self):
        home = (ROOT / "site/index.html").read_text(encoding="utf-8")
        self.assertIn(f"<title>{HOME_TITLE}</title>", home)
        self.assertEqual(home.count("kit-signup-form"), 1)

    def test_management_copy_and_retry_docs(self):
        self.assertIn("If that address is subscribed, a management link is on its way", PREFS)
        self.assertIn("Request a new management link", PREFS)
        self.assertIn('saveFailed: "We couldn\'t finish updating those preferences. Some changes may already have been applied."', PREFS)
        self.assertIn('stale: "Your saved alerts changed or could not be confirmed, so nothing was changed."', PREFS)
        self.assertIn("freshLinkPage(MSG.stale)", PREFS)
        self.assertNotIn("Reload this page and review the current choices before saving", PREFS)
        self.assertIn("no longer monitored for individual alerts", PREFS)
        self.assertNotIn("we sent a management link", PREFS)
        self.assertNotIn("items.slice(0, MAX_WATCH_ITEMS)", TAGS)
        self.assertIn("Adds missing managed tags", TAGS)
        self.assertIn("MAX_ATTEMPTS = 8", (ROOT / "scripts/deliver_webhook.py").read_text(encoding="utf-8"))
        ping = WORKFLOW.split("name: Ping drop-alert webhook", 1)[1].split("name:", 1)[0]
        self.assertIn("--live-split", ping)
        self.assertIn("live-events", ping)
        self.assertLess(ping.index("--live-split"), ping.index("deliver_webhook.py"))


class PendingRecheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "data" / "inks").mkdir(parents=True)
        self._cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, self._cwd)
        stores = {
            "stores": [
                {
                    "id": "atlas",
                    "products": [
                        {"url": "https://shop.example/weeks", "label": "Weeks"},
                        {"url": "https://shop.example/cousin", "label": "Cousin"},
                        {"url": "https://shop.example/live", "label": "Live"},
                    ],
                },
                {
                    "id": "linkshop",
                    "link_only": True,
                    "products": [{"url": "https://shop.example/link", "label": "Link"}],
                },
            ]
        }
        (self.tmp / "stores.json").write_text(json.dumps(stores))
        nis.LINK_ONLY_STORES = nis._link_only_ids()

    def _write_stock(self, rows):
        (self.tmp / "data" / "stock.json").write_text(json.dumps({"products": rows}))

    def _write_pending(self, changes, extra=None):
        events = []
        for change in changes:
            row = {"id": nis.event_id(change), "change": change, "attempts": 1, "exhausted": False}
            if extra:
                row.update(extra)
            events.append(row)
        path = self.tmp / "data" / "pending-webhooks.json"
        path.write_text(json.dumps({"events": events}))
        return path

    def test_combined_batch_rechecks_removed_sold_out_exhausted_and_live(self):
        removed = stock_change(url="https://shop.example/gone", label="Gone")
        sold = stock_change(url="https://shop.example/cousin", label="Cousin", at="2026-12-26T12:01:00+00:00")
        exhausted = stock_change(url="https://shop.example/weeks", label="Weeks", at="2026-12-26T11:00:00+00:00")
        live = stock_change(url="https://shop.example/live", label="Live", at="2026-12-26T12:02:00+00:00")
        self._write_stock([
            recorded_row(sold, status="sold_out"),
            recorded_row(exhausted),
            recorded_row(live),
        ])
        pending = self._write_pending([removed, sold, live])
        doc = json.loads(pending.read_text())
        doc["events"].append({
            "id": nis.event_id(exhausted),
            "change": exhausted,
            "attempts": 8,
            "exhausted": True,
            "permanent": False,
        })
        pending.write_text(json.dumps(doc))

        ready = nis.recheck_pending(deliver_webhook.pending_changes(pending), pending)
        urls = {row["url"] for row in ready}
        self.assertEqual(urls, {live["url"]})
        kept = json.loads(pending.read_text())["events"]
        kept_urls = {(row.get("change") or row).get("url") for row in kept}
        self.assertIn(exhausted["url"], kept_urls)
        self.assertNotIn(removed["url"], kept_urls)
        self.assertNotIn(sold["url"], kept_urls)
        self.assertIn(live["url"], kept_urls)
        skipped = deliver_webhook.pending_changes(pending)
        self.assertFalse(any(nis.event_id(row) == nis.event_id(exhausted) for row in skipped))
        exhausted_row = next(row for row in json.loads(pending.read_text())["events"] if row["id"] == nis.event_id(exhausted))
        self.assertTrue(exhausted_row["exhausted"])
        self.assertGreaterEqual(exhausted_row["attempts"], 8)

    def test_eight_transient_failures_stop_retrying(self):
        change = stock_change()
        pending = self.tmp / "pending.json"
        payload = {"changes": [change]}

        def opener(req, timeout=10):
            raise TimeoutError("timed out")

        with patch("builtins.print") as printed:
            for _ in range(8):
                ok, status, error = deliver_webhook.deliver(
                    payload, "https://hooks.example/drop", "key",
                    pending_path=pending, opener=opener)
                self.assertFalse(ok)
        row = json.loads(pending.read_text())["events"][0]
        self.assertEqual(row["attempts"], 8)
        self.assertTrue(row["exhausted"])
        self.assertEqual(deliver_webhook.pending_changes(pending), [])
        text = " ".join(str(call.args[0]) for call in printed.call_args_list)
        self.assertIn("exhausted", text.lower())


class CatchupLiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "data" / "inks").mkdir(parents=True)
        self._cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, self._cwd)
        (self.tmp / "data" / "stock.json").write_text(json.dumps({"products": []}))
        (self.tmp / "data" / "inks" / "stock.json").write_text(json.dumps({"products": []}))

    def test_delayed_publication_keeps_the_event_pending(self):
        change = stock_change()
        pending = Path(tempfile.mkdtemp()) / "pending.json"
        self.addCleanup(shutil.rmtree, pending.parent, True)
        fresh = pending.parent / "fresh.json"
        fresh.write_text(json.dumps([change]))

        def fetch(url):
            if url.endswith("/data/changes.json"):
                return []
            if url.endswith("/data/stock.json"):
                return {"products": []}
            raise AssertionError(url)

        ready, unready = nis.split_live_ready([change], fetch=fetch)
        self.assertEqual(ready, [])
        self.assertEqual(unready, [change])
        nis.live_split_file.__defaults__  # keep function imported
        with patch.object(nis, "split_live_ready", return_value=([], [change])):
            nis.live_split_file(str(fresh), str(pending))
        self.assertEqual(json.loads(fresh.read_text()), [])
        held = json.loads(pending.read_text())["events"]
        self.assertEqual(len(held), 1)
        self.assertEqual(held[0]["attempts"], 0)
        self.assertEqual(held[0]["change"]["url"], change["url"])

    def test_mixed_batch_delivers_only_live_ready_events(self):
        live = stock_change()
        delayed = stock_change(url="https://shop.example/cousin", label="Cousin", at="2026-12-26T12:05:00+00:00")
        (self.tmp / "data" / "stock.json").write_text(json.dumps({
            "products": [recorded_row(live), recorded_row(delayed)],
        }))

        def fetch(url):
            if url.endswith("/data/changes.json"):
                return [live]
            if url.endswith("/data/stock.json"):
                return {"products": [recorded_row(live)]}
            if url.endswith("/data/inks/changes.json") or url.endswith("/data/inks/stock.json"):
                return [] if "changes" in url else {"products": []}
            raise AssertionError(url)

        ready, unready = nis.split_live_ready([live, delayed], fetch=fetch)
        self.assertEqual([row["url"] for row in ready], [live["url"]])
        self.assertEqual([row["url"] for row in unready], [delayed["url"]])
        wrapped_ready, wrapped_unready = guard.catchup_live_split([live, delayed], fetch=fetch)
        self.assertEqual(len(wrapped_ready), 1)
        self.assertEqual(len(wrapped_unready), 1)

    def test_recovery_sends_exactly_one_notification_per_eligible_event(self):
        change = stock_change()
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work, True)
        pending = work / "pending.json"
        fresh = work / "fresh.json"
        fresh.write_text(json.dumps([change]))
        with patch.object(nis, "split_live_ready", return_value=([], [change])):
            nis.live_split_file(str(fresh), str(pending))
        self.assertEqual(json.loads(fresh.read_text()), [])

        delivered = []

        def opener(req, timeout=10):
            delivered.append(json.loads(req.data.decode()))
            class Resp:
                status = 204
                headers = {}
                def getcode(self):
                    return 204
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False
            return Resp()

        fresh.write_text(json.dumps([change]))
        with patch.object(nis, "split_live_ready", return_value=([change], [])):
            nis.live_split_file(str(fresh), str(pending))
        self.assertEqual(json.loads(fresh.read_text())[0]["url"], change["url"])
        ok, status, error = deliver_webhook.deliver(
            {"changes": [change]}, "https://hooks.example/drop", "key",
            pending_path=pending, opener=opener)
        self.assertTrue(ok)
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0]["changes"][0]["url"], change["url"])
        self.assertEqual(json.loads(pending.read_text())["events"], [])
        self.assertEqual(deliver_webhook.pending_changes(pending), [])


class FunctionSuiteTests(unittest.TestCase):
    def test_email_prefs_function_suite(self):
        run = subprocess.run(["node", str(ROOT / "tests/email_prefs_function_test.mjs")],
                             cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("all checks passed", run.stdout)


if __name__ == "__main__":
    unittest.main()
