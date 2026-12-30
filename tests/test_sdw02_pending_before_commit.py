"""SDW-02: persist every unsent catch-up event before committing stock."""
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


def stock_change(**extra):
    row = {
        "at": "2026-12-28T04:00:00+00:00",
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


def pending_ids(path):
    return {row.get("id") for row in json.loads(Path(path).read_text())["events"]}


class WorkflowOrderTests(unittest.TestCase):
    def test_unsent_events_are_persisted_before_the_stock_commit(self):
        collect = WORKFLOW.index("name: Collect new in-stock changes")
        persist = WORKFLOW.index("name: Persist unsent catch-up events")
        commit = WORKFLOW.index("name: Commit data changes (skip timestamp-only updates)")
        ping = WORKFLOW.index("name: Ping drop-alert webhook")
        self.assertLess(collect, persist)
        self.assertLess(persist, commit)
        self.assertLess(commit, ping)
        persist_step = WORKFLOW.split("name: Persist unsent catch-up events", 1)[1].split("name:", 1)[0]
        self.assertIn("--persist-unsent /tmp/new_in_stock.json", persist_step)
        self.assertIn("--pending data/pending-webhooks.json", persist_step)
        self.assertNotIn("continue-on-error", persist_step)
        ping_step = WORKFLOW.split("name: Ping drop-alert webhook", 1)[1].split("name:", 1)[0]
        self.assertIn("--persist-unsent /tmp/new_in_stock.json", ping_step)
        fail_at = ping_step.index("live-events")
        persist_at = ping_step.index("--persist-unsent")
        split_at = ping_step.index("--live-split", fail_at)
        self.assertLess(fail_at, persist_at)
        self.assertLess(persist_at, split_at)
        self.assertIn("deliver_webhook.py", ping_step)


class CatchupDropReproductionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "data" / "inks").mkdir(parents=True)
        self._cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, self._cwd)
        self.pending = self.tmp / "data" / "pending-webhooks.json"
        self.fresh = self.tmp / "new_in_stock.json"
        self.weeks = stock_change()
        self.cousin = stock_change(
            label="Cousin",
            url="https://shop.example/cousin",
            at="2026-12-28T04:01:00+00:00",
        )
        (self.tmp / "stores.json").write_text(json.dumps({"stores": [
            {"id": "atlas", "products": [self.weeks, self.cousin]}]}))
        self.pending.write_text(json.dumps({"events": []}) + "\n")
        (self.tmp / "data" / "changes.json").write_text("[]\n")
        (self.tmp / "data" / "stock.json").write_text(json.dumps({
            "products": [
                recorded_row(self.weeks, status="sold_out"),
                recorded_row(self.cousin, status="sold_out"),
            ]
        }) + "\n")
        (self.tmp / "data" / "inks" / "changes.json").write_text("[]\n")
        (self.tmp / "data" / "inks" / "stock.json").write_text(json.dumps({"products": []}) + "\n")
        subprocess.run(["git", "init"], cwd=self.tmp, check=True, capture_output=True)
        subprocess.run(["git", "add", "data"], cwd=self.tmp, check=True, capture_output=True)
        subprocess.run(
            ["git", "-c", "user.email=test@example.test", "-c", "user.name=test", "commit", "-m", "history"],
            cwd=self.tmp, check=True, capture_output=True,
        )
        (self.tmp / "data" / "changes.json").write_text(json.dumps([self.weeks, self.cousin], indent=1) + "\n")
        (self.tmp / "data" / "stock.json").write_text(json.dumps({
            "products": [recorded_row(self.weeks), recorded_row(self.cousin)]
        }) + "\n")

    def _collect(self):
        run = subprocess.run(
            [sys.executable, str(ROOT / "scripts/new_in_stock.py"),
             "--pending", str(self.pending), str(self.fresh)],
            cwd=self.tmp, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return json.loads(self.fresh.read_text())

    def _persist(self):
        run = subprocess.run(
            [sys.executable, str(ROOT / "scripts/new_in_stock.py"),
             "--pending", str(self.pending), "--persist-unsent", str(self.fresh)],
            cwd=self.tmp, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def _commit_observation(self):
        subprocess.run(["git", "add", "data"], cwd=self.tmp, check=True, capture_output=True)
        subprocess.run(
            ["git", "-c", "user.email=test@example.test", "-c", "user.name=test",
             "commit", "-m", "data: stock update"],
            cwd=self.tmp, check=True, capture_output=True,
        )

    def _live_fetch(self, live_changes, live_rows):
        def fetch(url):
            if url.endswith("/data/changes.json"):
                return list(live_changes)
            if url.endswith("/data/stock.json"):
                return {"products": list(live_rows)}
            if url.endswith("/data/inks/changes.json"):
                return []
            if url.endswith("/data/inks/stock.json"):
                return {"products": []}
            raise AssertionError(url)
        return fetch

    def test_two_event_resplit_keeps_both_events_after_restart(self):
        collected = self._collect()
        self.assertEqual({row["url"] for row in collected}, {self.weeks["url"], self.cousin["url"]})

        self._persist()
        self.assertEqual(
            pending_ids(self.pending),
            {nis.event_id(self.weeks), nis.event_id(self.cousin)},
        )
        self._commit_observation()

        both_live = self._live_fetch(
            [self.weeks, self.cousin],
            [recorded_row(self.weeks), recorded_row(self.cousin)],
        )
        with patch.object(nis, "fetch_json", both_live):
            nis.live_split_file(str(self.fresh), str(self.pending), fetch=both_live)
        self.assertEqual(
            {row["url"] for row in json.loads(self.fresh.read_text())},
            {self.weeks["url"], self.cousin["url"]},
        )
        self.assertEqual(
            pending_ids(self.pending),
            {nis.event_id(self.weeks), nis.event_id(self.cousin)},
        )

        # Second check: Cousin is no longer on the live Pages files.
        cousin_gone = self._live_fetch(
            [self.weeks],
            [recorded_row(self.weeks), recorded_row(self.cousin, status="sold_out")],
        )
        ready, unready = guard.catchup_live_split(json.loads(self.fresh.read_text()), fetch=cousin_gone)
        self.assertEqual([row["url"] for row in ready], [self.weeks["url"]])
        self.assertEqual([row["url"] for row in unready], [self.cousin["url"]])

        # Failure branch: persist the ready file, then split again and exit without sending.
        nis.persist_unsent_file(str(self.fresh), str(self.pending))
        with patch.object(nis, "fetch_json", cousin_gone):
            nis.live_split_file(str(self.fresh), str(self.pending), fetch=cousin_gone)
        self.assertEqual([row["url"] for row in json.loads(self.fresh.read_text())], [self.weeks["url"]])
        self.assertEqual(
            pending_ids(self.pending),
            {nis.event_id(self.weeks), nis.event_id(self.cousin)},
        )

        # Restart: HEAD already has both observations, so comparison alone finds nothing.
        restarted = self._collect()
        restarted_ids = {nis.event_id(row) for row in restarted}
        queued_ids = pending_ids(self.pending)
        accounted = restarted_ids | queued_ids
        self.assertEqual(accounted, {nis.event_id(self.weeks), nis.event_id(self.cousin)})
        self.assertIn(nis.event_id(self.weeks), queued_ids)
        self.assertIn(nis.event_id(self.cousin), queued_ids)
        self.assertEqual(restarted_ids, {nis.event_id(self.weeks), nis.event_id(self.cousin)})

    def test_split_and_failed_send_do_not_drop_pending_events(self):
        self._collect()
        self._persist()
        both_live = self._live_fetch(
            [self.weeks, self.cousin],
            [recorded_row(self.weeks), recorded_row(self.cousin)],
        )
        nis.live_split_file(str(self.fresh), str(self.pending), fetch=both_live)
        self.assertEqual(
            pending_ids(self.pending),
            {nis.event_id(self.weeks), nis.event_id(self.cousin)},
        )

        def opener(req, timeout=10):
            raise TimeoutError("timed out")

        ok, status, error = deliver_webhook.deliver(
            {"changes": [self.weeks, self.cousin]},
            "https://hooks.example/drop",
            "key",
            pending_path=self.pending,
            opener=opener,
        )
        self.assertFalse(ok)
        self.assertEqual(
            pending_ids(self.pending),
            {nis.event_id(self.weeks), nis.event_id(self.cousin)},
        )

        class Resp:
            status = 204
            headers = {}

            def getcode(self):
                return 204

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        ok, status, error = deliver_webhook.deliver(
            {"changes": [self.weeks]},
            "https://hooks.example/drop",
            "key",
            pending_path=self.pending,
            opener=lambda req, timeout=10: Resp(),
        )
        self.assertTrue(ok)
        self.assertEqual(pending_ids(self.pending), {nis.event_id(self.cousin)})

    def test_corrupt_pending_queue_is_not_overwritten(self):
        self.fresh.write_text(json.dumps([self.weeks]) + "\n")
        self.pending.write_text("{not json")
        with self.assertRaises(SystemExit):
            nis.persist_unsent_file(str(self.fresh), str(self.pending))
        self.assertEqual(self.pending.read_text(), "{not json")

    def test_deliver_refuses_corrupt_pending_without_overwriting(self):
        corrupt = "{not json"
        self.pending.write_text(corrupt)
        posted = []

        def opener(req, timeout=10):
            posted.append(req.full_url)
            raise AssertionError("deliver() must not send when the pending queue is corrupt")

        with self.assertRaises(ValueError):
            deliver_webhook.deliver(
                {"changes": [self.weeks]},
                "https://hooks.example/drop",
                "key",
                pending_path=self.pending,
                opener=opener,
            )
        self.assertEqual(posted, [])
        self.assertEqual(self.pending.read_text(), corrupt)

        payload = self.tmp / "ping.json"
        payload.write_text(json.dumps({"changes": [self.weeks]}) + "\n")
        env = os.environ.copy()
        env["DROP_WEBHOOK_URL"] = "https://hooks.example/drop"
        env["DROP_WEBHOOK_KEY"] = "key"
        run = subprocess.run(
            [sys.executable, str(ROOT / "scripts/deliver_webhook.py"),
             "--payload", str(payload), "--pending", str(self.pending)],
            cwd=self.tmp, env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.pending.read_text(), corrupt)

    def test_live_split_refuses_corrupt_pending_without_overwriting(self):
        corrupt = "{not json"
        self.fresh.write_text(json.dumps([self.weeks, self.cousin]) + "\n")
        self.pending.write_text(corrupt)
        both_live = self._live_fetch(
            [self.weeks, self.cousin],
            [recorded_row(self.weeks), recorded_row(self.cousin)],
        )
        with self.assertRaises(SystemExit):
            nis.live_split_file(str(self.fresh), str(self.pending), fetch=both_live)
        self.assertEqual(self.pending.read_text(), corrupt)
        self.assertEqual(
            {row["url"] for row in json.loads(self.fresh.read_text())},
            {self.weeks["url"], self.cousin["url"]},
        )

        run = subprocess.run(
            [sys.executable, str(ROOT / "scripts/new_in_stock.py"),
             "--pending", str(self.pending), "--live-split", str(self.fresh)],
            cwd=self.tmp, capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.pending.read_text(), corrupt)

    def test_strict_load_rejects_non_dict_pending_events(self):
        raw = json.dumps({"events": [1, 2, 3]}) + "\n"
        self.pending.write_text(raw)
        with self.assertRaises(ValueError):
            deliver_webhook.load_pending(self.pending, strict=True)
        with self.assertRaises(ValueError):
            deliver_webhook.pending_changes(self.pending)
        with self.assertRaises(ValueError):
            deliver_webhook.deliver(
                {"changes": [self.weeks]},
                "https://hooks.example/drop",
                "key",
                pending_path=self.pending,
                opener=lambda req, timeout=10: (_ for _ in ()).throw(AssertionError("must not send")),
            )
        self.assertEqual(self.pending.read_text(), raw)

        self.fresh.write_text(json.dumps([self.weeks]) + "\n")
        with self.assertRaises(SystemExit):
            nis.persist_unsent_file(str(self.fresh), str(self.pending))
        self.assertEqual(self.pending.read_text(), raw)

        with self.assertRaises(SystemExit):
            nis.retire_pending_events(self.pending, [self.weeks], "sold_out")
        self.assertEqual(self.pending.read_text(), raw)


if __name__ == "__main__":
    unittest.main()
