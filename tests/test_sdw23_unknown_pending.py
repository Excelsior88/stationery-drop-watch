"""SDW-23: a temporary stock-check failure must not drop an unsent alert.

An unsent restock stays pending (and is not sent) while its observation is unknown or
temporarily missing. It is retired only on confirmed unavailability (sold_out / coming_soon,
including the status held through a failed check), removal (catalog removal or a confirmed gone page),
or the existing delivery-attempt exhaustion.
"""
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
import checker  # noqa: E402
import deliver_webhook  # noqa: E402
import new_in_stock as nis  # noqa: E402

SCRIPT = str(ROOT / "scripts/new_in_stock.py")


def stock_change(**extra):
    row = {
        "at": "2026-12-28T15:00:00+00:00",
        "store_id": "atlas",
        "store": "Atlas Stationers",
        "label": "Weeks",
        "url": "https://shop.example/weeks",
        "from": "sold_out",
        "to": "in_stock",
    }
    row.update(extra)
    return row


def observed(change, status, held=None, gone=False, gone_confirmed=False):
    row = {
        "store_id": change["store_id"],
        "url": change["url"],
        "label": change["label"],
        "status": status,
        "status_since": change["at"],
    }
    if held:
        row["status_held"] = held
    if gone:
        row["gone"] = True
        row["gone_confirmed"] = gone_confirmed
    return row


class FakeResponse:
    def __init__(self, code, body=None):
        self.status_code = code
        self.body = body
        self.ok = code < 400
        self.headers = {"content-type": "application/json" if body is not None else "text/html"}
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        return self.body


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.email=test@example.test", "-c", "user.name=test", *args],
                   cwd=cwd, check=True, capture_output=True)


IN_STOCK = FakeResponse(200, {"title": "Weeks", "available": True,
                              "variants": [{"id": 1, "available": True, "title": "Default Title"}]})
PREORDER = FakeResponse(200, {"title": "Weeks preorder", "available": True,
                              "variants": [{"id": 1, "available": True, "title": "Default Title"}]})


class PendingUnknownObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "data" / "inks").mkdir(parents=True)
        self._cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, self._cwd)
        self.change = stock_change()
        self.pending = self.tmp / "data" / "pending-webhooks.json"
        self.fresh = self.tmp / "new_in_stock.json"
        (self.tmp / "stores.json").write_text(json.dumps({"stores": [{
            "id": "atlas",
            "products": [{"url": self.change["url"], "label": self.change["label"]}],
        }]}))
        nis.LINK_ONLY_STORES = nis._link_only_ids()
        self.pending.write_text(json.dumps({"events": []}) + "\n")
        (self.tmp / "data" / "changes.json").write_text("[]\n")
        self._write_stock([observed(self.change, "sold_out")])
        (self.tmp / "data" / "inks" / "changes.json").write_text("[]\n")
        (self.tmp / "data" / "inks" / "stock.json").write_text(json.dumps({"products": []}) + "\n")
        git(self.tmp, "init", "-q")
        git(self.tmp, "add", "data")
        git(self.tmp, "commit", "-q", "-m", "history")

    def _write_stock(self, rows):
        (self.tmp / "data" / "stock.json").write_text(json.dumps({"products": rows}) + "\n")

    def _commit(self):
        git(self.tmp, "add", "data")
        git(self.tmp, "commit", "-q", "-m", "data: stock update")

    def _run(self, *args):
        run = subprocess.run([sys.executable, SCRIPT, "--pending", str(self.pending), *args],
                             cwd=self.tmp, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run

    def _collect(self):
        """One checker run's collection step: returns the events offered for delivery."""
        self._run(str(self.fresh))
        return json.loads(self.fresh.read_text())

    def _persist(self):
        self._run("--persist-unsent", str(self.fresh))

    def _pending_ids(self):
        return {row.get("id") for row in json.loads(self.pending.read_text())["events"]}

    def _queue_unsent_restock(self):
        """Restock observed, collected and persisted, then the stock commit lands but delivery does not."""
        (self.tmp / "data" / "changes.json").write_text(json.dumps([self.change]) + "\n")
        self._write_stock([observed(self.change, self.change["to"])])
        collected = self._collect()
        self.assertEqual([nis.event_id(c) for c in collected], [nis.event_id(self.change)])
        self._persist()
        self._commit()
        self.assertEqual(self._pending_ids(), {nis.event_id(self.change)})

    def _observe(self, rows, changes=None):
        """Next checker run writes a new observation (and no new change unless given)."""
        self._write_stock(rows)
        if changes is not None:
            (self.tmp / "data" / "changes.json").write_text(json.dumps(changes) + "\n")
        self._commit()

    def _deliver(self, events):
        """Receiver acknowledges delivery: the delivered events leave the queue."""
        doc = json.loads(self.pending.read_text())
        sent = {nis.event_id(c) for c in events}
        doc["events"] = [row for row in doc["events"] if row.get("id") not in sent]
        self.pending.write_text(json.dumps(doc))

    def test_unsent_restock_survives_unknown_check_and_is_delivered_once(self):
        self._queue_unsent_restock()
        deliveries = []

        # Failed check: the row reads unknown and holds the in_stock it interrupted.
        self._observe([observed(self.change, "unknown", held="in_stock")])
        offered = self._collect()
        self.assertEqual(offered, [], "an unknown observation must not be sent")
        self.assertEqual(self._pending_ids(), {nis.event_id(self.change)}, "unknown must keep the event pending")

        # A second failed check in a row behaves the same.
        offered = self._collect()
        self.assertEqual(offered, [])
        self.assertEqual(self._pending_ids(), {nis.event_id(self.change)})

        # Listing reads in stock again. The checker remembers it was in stock, so no new change is logged.
        self._observe([observed(self.change, "in_stock")])
        offered = self._collect()
        deliveries += [nis.event_id(c) for c in offered]
        self.assertEqual(deliveries, [nis.event_id(self.change)])
        self._deliver(offered)

        # Later runs do not deliver it again.
        offered = self._collect()
        deliveries += [nis.event_id(c) for c in offered]
        self.assertEqual(deliveries, [nis.event_id(self.change)])
        self.assertEqual(self._pending_ids(), set())

    def test_unsent_preorder_restock_survives_unknown_check(self):
        self.change = stock_change(**{"from": "coming_soon", "to": "preorder"})
        self._queue_unsent_restock()
        self._observe([observed(self.change, "unknown", held="preorder")])
        self.assertEqual(self._collect(), [])
        self.assertEqual(self._pending_ids(), {nis.event_id(self.change)})
        self._observe([observed(self.change, "preorder")])
        self.assertEqual([nis.event_id(c) for c in self._collect()], [nis.event_id(self.change)])

    def test_unknown_then_confirmed_sold_out_is_retired(self):
        self._queue_unsent_restock()
        self._observe([observed(self.change, "unknown", held="in_stock")])
        self.assertEqual(self._collect(), [])
        self.assertEqual(self._pending_ids(), {nis.event_id(self.change)})
        self._observe([observed(self.change, "sold_out")])
        run = self._run(str(self.fresh))
        self.assertEqual(json.loads(self.fresh.read_text()), [])
        self.assertEqual(self._pending_ids(), set())
        self.assertIn("(sold_out)", run.stderr)

    def test_unknown_holding_sold_out_is_retired(self):
        self._queue_unsent_restock()
        # Sold out was read, then a later check failed: the held status is the confirmed sold_out.
        self._observe([observed(self.change, "unknown", held="sold_out")])
        self.assertEqual(self._collect(), [])
        self.assertEqual(self._pending_ids(), set())

    def test_temporarily_missing_row_stays_pending_unsent(self):
        self._queue_unsent_restock()
        self._observe([])  # listing still catalogued, but its row is absent this run
        self.assertEqual(self._collect(), [])
        self.assertEqual(self._pending_ids(), {nis.event_id(self.change)})
        self._observe([observed(self.change, "in_stock")])
        self.assertEqual([nis.event_id(c) for c in self._collect()], [nis.event_id(self.change)])

    def test_missing_observation_file_stays_pending_unsent(self):
        self._queue_unsent_restock()
        (self.tmp / "data" / "stock.json").unlink()
        self.assertEqual(self._collect(), [])
        self.assertEqual(self._pending_ids(), {nis.event_id(self.change)})

    def _checker_run(self, response):
        """Run the real Shopify checker against a fake response and commit its observation."""
        path = self.tmp / "data" / "stock.json"
        old = json.loads(path.read_text())["products"][0]
        self._tick = getattr(self, "_tick", 0) + 1
        checked_at = f"2026-12-28T{15 + self._tick:02d}:00:00+00:00"

        class FakeHost:
            def __init__(self, base):
                pass

            def get(self, url, check_robots=True):
                if isinstance(response, BaseException):
                    raise response
                return response

        store = {
            "id": self.change["store_id"],
            "name": self.change["store"],
            "url": "https://shop.example/",
            "platform": "shopify",
            "products": [{"url": self.change["url"], "label": self.change["label"], "type": "Weeks"}],
        }
        with patch.object(checker, "Host", FakeHost), patch.object(checker, "shop_currency", lambda *_: "USD"), \
                patch.object(checker, "now", lambda: checked_at):
            rows = checker.check_shopify_store(store)
        changes_path = self.tmp / "data" / "changes.json"
        changes = json.loads(changes_path.read_text())
        for row in rows:
            checker.note_gone(old, row)
            checker.note_transition(old, row, changes, link_only=set())
        self._observe(rows, changes)
        return rows[0]

    def _send_live(self, deliveries):
        """Collect, apply the live-data gate, and deliver through the webhook queue."""
        self._collect()
        live_changes = json.loads((self.tmp / "data" / "changes.json").read_text())
        live_rows = json.loads((self.tmp / "data" / "stock.json").read_text())["products"]

        def fetch(url):
            if url.endswith("/data/changes.json"):
                return live_changes
            if url.endswith("/data/stock.json"):
                return {"products": live_rows}
            if url.endswith("/data/inks/changes.json"):
                return []
            if url.endswith("/data/inks/stock.json"):
                return {"products": []}
            raise AssertionError(url)

        with patch.object(nis, "fetch_json", fetch):
            nis.live_split_file(str(self.fresh), str(self.pending), fetch=fetch)
        ready = json.loads(self.fresh.read_text())
        if ready:
            class Ack:
                status = 200

                def getcode(self):
                    return 200

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def read(self):
                    return b""

                def close(self):
                    pass

            def opener(req, timeout=10):
                deliveries.extend(nis.event_id(c) for c in json.loads(req.data)["changes"])
                return Ack()

            ok, status, error = deliver_webhook.deliver(
                nis.webhook_body(ready, "2026-12-28T23:00:00+00:00"),
                "https://hooks.example/drop", "key",
                pending_path=self.pending, opener=opener)
            self.assertTrue(ok, error)
        return ready

    def test_gone_page_is_retired_as_removed_only_when_confirmed(self):
        self._queue_unsent_restock()
        first = self._checker_run(FakeResponse(404))
        self.assertEqual((first["status"], first["gone"], first["gone_confirmed"]), ("unknown", True, False))
        self.assertEqual(self._collect(), [])
        self.assertEqual(self._pending_ids(), {nis.event_id(self.change)})

        second = self._checker_run(FakeResponse(410))
        self.assertEqual((second["status"], second["gone"], second["gone_confirmed"]), ("unknown", True, True))
        run = self._run(str(self.fresh))
        self.assertEqual(json.loads(self.fresh.read_text()), [])
        self.assertEqual(self._pending_ids(), set())
        self.assertIn("(removed)", run.stderr)

        self._checker_run(IN_STOCK)
        self.assertEqual(self._collect(), [])

    def _assert_unconfirmed_gone_recovers(self, intervening=None):
        self._queue_unsent_restock()
        eid = nis.event_id(self.change)
        deliveries = []
        gone = self._checker_run(FakeResponse(404))
        self.assertFalse(gone["gone_confirmed"])
        self.assertEqual(self._send_live(deliveries), [])
        self.assertEqual(self._pending_ids(), {eid})

        if intervening is not None:
            failed = self._checker_run(intervening)
            self.assertEqual(failed["status"], "unknown")
            self.assertEqual(self._send_live(deliveries), [])
            self.assertEqual(self._pending_ids(), {eid})

        recovered = self._checker_run(PREORDER if self.change["to"] == "preorder" else IN_STOCK)
        self.assertEqual(recovered["status"], self.change["to"])
        self.assertNotIn("gone", recovered)
        self.assertNotIn("status_before_gone", recovered)
        self.assertEqual(recovered["status_since"], self.change["at"])
        self.assertEqual(json.loads((self.tmp / "data" / "changes.json").read_text()), [self.change])
        self.assertEqual([nis.event_id(c) for c in self._send_live(deliveries)], [eid])
        self.assertEqual(deliveries, [eid])
        self.assertEqual(self._pending_ids(), set())

        self._checker_run(PREORDER if self.change["to"] == "preorder" else IN_STOCK)
        self.assertEqual(self._send_live(deliveries), [])
        self.assertEqual(deliveries, [eid])

    def test_unconfirmed_gone_stays_pending_and_recovers_to_one_delivery(self):
        self._assert_unconfirmed_gone_recovers()

    def test_unconfirmed_gone_preorder_recovers_to_one_delivery(self):
        self.change = stock_change(**{"from": "coming_soon", "to": "preorder"})
        self._assert_unconfirmed_gone_recovers()

    def test_unconfirmed_gone_then_timeout_recovers_to_one_delivery(self):
        self._assert_unconfirmed_gone_recovers(intervening=TimeoutError("timed out"))

    def test_unconfirmed_gone_then_sold_out_is_retired(self):
        self._queue_unsent_restock()
        self._checker_run(FakeResponse(404))
        self.assertEqual(self._collect(), [])
        self.assertEqual(self._pending_ids(), {nis.event_id(self.change)})
        self._checker_run(FakeResponse(200, {"title": "Weeks", "available": False,
                                             "variants": [{"id": 1, "available": False, "title": "Default Title"}]}))
        self.assertEqual(self._collect(), [])
        self.assertEqual(self._pending_ids(), set())

    def test_gone_flags_take_precedence_over_available_status(self):
        for status in ("in_stock", "preorder"):
            for confirmed in (False, True):
                with self.subTest(status=status, confirmed=confirmed):
                    self.change = stock_change(to=status)
                    row = observed(self.change, status, gone=True, gone_confirmed=confirmed)
                    self._write_stock([row])
                    expected = ("obsolete", "removed") if confirmed else ("unverified", "unconfirmed_gone")
                    self.assertEqual(nis.pending_recheck(self.change), expected)
                    self.assertEqual(nis.missing_on_live([self.change], [self.change], [row]), [self.change["url"]])

    def test_timeout_403_429_and_5xx_stay_pending_unsent(self):
        self._queue_unsent_restock()
        eid = nis.event_id(self.change)
        failures = [
            ("timeout", TimeoutError("timed out")),
            ("403", FakeResponse(403)),
            ("429", FakeResponse(429)),
            ("500", FakeResponse(500)),
            ("502", FakeResponse(502)),
            ("503", FakeResponse(503)),
        ]
        deliveries = []
        for name, response in failures:
            with self.subTest(failure=name):
                row = self._checker_run(response)
                self.assertEqual(row["status"], "unknown")
                self.assertNotIn("gone", row)
                self.assertEqual(self._send_live(deliveries), [])
                self.assertEqual(self._pending_ids(), {eid})
                self.assertEqual(deliveries, [])
        self._checker_run(IN_STOCK)
        self.assertEqual([nis.event_id(c) for c in self._send_live(deliveries)], [eid])
        self.assertEqual(self._send_live(deliveries), [])
        self.assertEqual(deliveries, [eid])

    def test_catalog_removal_is_retired_even_while_unknown(self):
        self._queue_unsent_restock()
        self._observe([observed(self.change, "unknown", held="in_stock")])
        (self.tmp / "stores.json").write_text(json.dumps({"stores": [{"id": "atlas", "products": []}]}))
        self.assertEqual(self._collect(), [])
        self.assertEqual(self._pending_ids(), set())

    def test_existing_ready_and_sold_out_behavior_unchanged(self):
        self._queue_unsent_restock()
        self.assertEqual([nis.event_id(c) for c in self._collect()], [nis.event_id(self.change)])
        self.assertEqual(self._pending_ids(), {nis.event_id(self.change)})
        self._observe([observed(self.change, "coming_soon")])
        self.assertEqual(self._collect(), [])
        self.assertEqual(self._pending_ids(), set())

    def test_exhausted_event_is_still_not_retried_after_unknown(self):
        self._queue_unsent_restock()
        doc = json.loads(self.pending.read_text())
        doc["events"][0].update(attempts=8, exhausted=True)
        self.pending.write_text(json.dumps(doc))
        self._observe([observed(self.change, "unknown", held="in_stock")])
        self.assertEqual(self._collect(), [])
        self._observe([observed(self.change, "in_stock")])
        self.assertEqual(self._collect(), [])
        self.assertEqual(deliver_webhook.pending_changes(self.pending), [])


if __name__ == "__main__":
    unittest.main()
