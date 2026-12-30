"""Live delivery waits for a matching local listing, not only a plausible live row."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import deliver_webhook  # noqa: E402
import new_in_stock as nis  # noqa: E402


def stock_change(**extra):
    row = {
        "at": "2026-12-28T15:00:00+00:00",
        "store_id": "atlas",
        "store": "Atlas Stationers",
        "label": "Weeks",
        "url": "https://shop.example/weeks?variant=1&size=A5",
        "from": "sold_out",
        "to": "in_stock",
    }
    row.update(extra)
    return row


def ink_change(**extra):
    return stock_change(tracker="inks", section="inks", ink_id="fixture-ink", label="Sailor ink",
                        url="https://shop.example/ink?variant=9", **extra)


def listing(change, **extra):
    row = {
        "store_id": change["store_id"],
        "url": change["url"],
        "label": change["label"],
        "status": change["to"],
        "status_since": change["at"],
    }
    row.update(extra)
    return row


class LiveObservationReadyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "data" / "inks").mkdir(parents=True)
        self._cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, self._cwd)
        self.pending = self.tmp / "data" / "pending-webhooks.json"
        self.fresh = self.tmp / "fresh.json"
        self.pending.write_text(json.dumps({"events": []}) + "\n")
        (self.tmp / "stores.json").write_text(json.dumps({"stores": [
            {"id": "atlas", "products": [stock_change()]}]}))
        (self.tmp / "inks.json").write_text(json.dumps({"inks": [
            {"id": "fixture-ink", "listings": [ink_change()]}]}))
        self._write_kind("stock", [], [])
        self._write_kind("ink", [], [])

    def _paths(self, kind):
        if kind == "ink":
            return self.tmp / "data" / "inks" / "changes.json", self.tmp / "data" / "inks" / "stock.json"
        return self.tmp / "data" / "changes.json", self.tmp / "data" / "stock.json"

    def _write_kind(self, kind, changes, rows):
        changes_path, stock_path = self._paths(kind)
        changes_path.write_text(json.dumps(changes) + "\n")
        if rows is None:
            if stock_path.exists():
                stock_path.unlink()
            return
        stock_path.write_text(json.dumps({"products": rows}) + "\n")

    def _fetch(self, kind, changes, rows):
        def fetch(url):
            if kind == "ink":
                if url.endswith("/data/inks/changes.json"):
                    return list(changes)
                if url.endswith("/data/inks/stock.json"):
                    return {"products": list(rows)}
                if url.endswith("/data/changes.json"):
                    return []
                if url.endswith("/data/stock.json"):
                    return {"products": []}
            else:
                if url.endswith("/data/changes.json"):
                    return list(changes)
                if url.endswith("/data/stock.json"):
                    return {"products": list(rows)}
                if url.endswith("/data/inks/changes.json"):
                    return []
                if url.endswith("/data/inks/stock.json"):
                    return {"products": []}
            raise AssertionError(url)
        return fetch

    def _ready(self, kind, change, fetch):
        missing = nis.wait_until_live(kind, [change], timeout_s=0, fetch=fetch, sleep=lambda _s: None)
        ready, unready = nis.split_live_ready([change], fetch=fetch)
        live_path = self.tmp / "live_ready.json"
        live_path.write_text(json.dumps([change]))
        with patch.object(nis, "fetch_json", fetch):
            live_ready_rc = nis.live_ready_file(kind, str(live_path), timeout_s=0, interval_s=0)
        self.fresh.write_text(json.dumps([change]))
        nis.live_split_file(str(self.fresh), str(self.pending), fetch=fetch)
        split_ready = json.loads(self.fresh.read_text())
        return {
            "wait_ready": missing == [],
            "split_ready": ready == [change] and unready == [],
            "cli_ready": live_ready_rc == 0,
            "split_file_ready": split_ready == [change],
            "pending_ids": {row.get("id") for row in json.loads(self.pending.read_text())["events"]},
        }

    def _assert_held(self, kind, change, local_rows, live_row=None, live_changes=None):
        live_row = listing(change) if live_row is None else live_row
        live_changes = [change] if live_changes is None else live_changes
        self._write_kind(kind, [change], local_rows)
        result = self._ready(kind, change, self._fetch(kind, live_changes, [live_row]))
        self.assertFalse(result["wait_ready"], result)
        self.assertFalse(result["split_ready"], result)
        self.assertFalse(result["cli_ready"], result)
        self.assertFalse(result["split_file_ready"], result)
        self.assertEqual(result["pending_ids"], {nis.event_id(change)})

    def _assert_ready(self, kind, change, local_rows, live_row=None, live_changes=None):
        live_row = listing(change) if live_row is None else live_row
        live_changes = [change] if live_changes is None else live_changes
        self._write_kind(kind, [change], local_rows)
        result = self._ready(kind, change, self._fetch(kind, live_changes, [live_row]))
        self.assertTrue(result["wait_ready"], result)
        self.assertTrue(result["split_ready"], result)
        self.assertTrue(result["cli_ready"], result)
        self.assertTrue(result["split_file_ready"], result)

    def test_matching_local_and_live_rows_are_ready_for_stock_and_ink(self):
        for kind, change in (("stock", stock_change()), ("ink", ink_change())):
            with self.subTest(kind=kind):
                self.pending.write_text(json.dumps({"events": []}) + "\n")
                self._assert_ready(kind, change, [listing(change)])

    def test_missing_empty_or_other_url_local_rows_stay_unready(self):
        for kind, change in (("stock", stock_change()), ("ink", ink_change())):
            other = listing(change, url=change["url"] + "&other=1")
            for name, rows in (("missing", None), ("empty", []), ("other-url", [other])):
                with self.subTest(kind=kind, local=name):
                    self.pending.write_text(json.dumps({"events": []}) + "\n")
                    self._assert_held(kind, change, rows)

    def test_label_mismatch_or_gone_local_row_stays_unready(self):
        for kind, change in (("stock", stock_change()), ("ink", ink_change())):
            cases = {
                "label": listing(change, label="Renamed listing"),
                "gone": listing(change, gone=True),
                "gone_confirmed": listing(change, gone=True, gone_confirmed=True),
            }
            for name, row in cases.items():
                with self.subTest(kind=kind, local=name):
                    self.pending.write_text(json.dumps({"events": []}) + "\n")
                    self._assert_held(kind, change, [row])

    def test_published_gone_row_stays_unready(self):
        for kind, change in (("stock", stock_change()), ("ink", ink_change())):
            for name, live_row in (("gone", listing(change, gone=True)),
                                   ("gone_confirmed", listing(change, gone=True, gone_confirmed=True))):
                with self.subTest(kind=kind, published=name):
                    self.pending.write_text(json.dumps({"events": []}) + "\n")
                    self._assert_held(kind, change, [listing(change)], live_row=live_row)

    def test_stale_live_switch_stays_pending_until_publication_then_acks_once(self):
        for kind, start, switched_to in (
            ("stock", "preorder", "in_stock"),
            ("stock", "in_stock", "preorder"),
            ("ink", "in_stock", "preorder"),
            ("ink", "preorder", "in_stock"),
        ):
            with self.subTest(kind=kind, start=start, switched=switched_to):
                change = (ink_change if kind == "ink" else stock_change)(to=start)
                switch = dict(change, at="2026-12-28T16:00:00+00:00", to=switched_to)
                switch["from"] = start
                original = listing(change)
                switched = listing(switch)
                self.pending.write_text(json.dumps({"events": []}) + "\n")
                deliver_webhook.hold_unsent({"events": []}, [change])
                self.pending.write_text(json.dumps({"events": [{
                    "id": nis.event_id(change),
                    "change": change,
                    "attempts": 1,
                    "last_status": 503,
                    "kind": "transient",
                    "exhausted": False,
                    "permanent": False,
                }]}) + "\n")
                self._write_kind(kind, [change, switch], [switched])
                stale = self._ready(kind, change, self._fetch(kind, [change], [original]))
                self.assertFalse(stale["wait_ready"], stale)
                self.assertFalse(stale["split_ready"], stale)
                self.assertEqual(stale["pending_ids"], {nis.event_id(change)})

                published = self._ready(kind, change, self._fetch(kind, [change, switch], [switched]))
                self.assertTrue(published["wait_ready"], published)
                self.assertTrue(published["split_ready"], published)
                self.assertEqual(published["pending_ids"], {nis.event_id(change)})

                deliveries = []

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
                    nis.webhook_body([change], "2026-12-28T23:00:00+00:00"),
                    "https://hooks.example/drop", "key",
                    pending_path=self.pending, opener=opener)
                self.assertTrue(ok, error)
                self.assertEqual(deliveries, [nis.event_id(change)])
                self.assertEqual(json.loads(self.pending.read_text())["events"], [])

    def test_same_store_and_url_rows_are_matched_by_label_and_held_when_ambiguous(self):
        weeks = stock_change()
        cousin = stock_change(label="Cousin")
        rows = [listing(weeks), listing(cousin)]
        self.assertEqual(nis.observation_row(weeks, rows), listing(weeks))
        self.assertEqual(nis.observation_row(cousin, rows), listing(weeks))
        # restock_window still keys history by store and URL, so a second label on
        # that URL leaves the live-history check unverified and the event pending.
        self.assertFalse(nis.live_observation_ready(weeks, [weeks, cousin], rows, rows))
        self.assertFalse(nis.live_observation_ready(
            weeks, [weeks], [listing(weeks)], [listing(weeks), listing(weeks)]))

    def test_renamed_sold_out_listing_still_retires(self):
        change = stock_change()
        self._write_kind("stock", [change], [listing(change, label="Renamed listing", status="sold_out")])
        self.assertEqual(nis.pending_recheck(change), ("obsolete", "sold_out"))

    def test_renamed_gone_confirmed_listing_still_retires(self):
        change = stock_change()
        self._write_kind("stock", [change], [listing(change, label="Renamed listing", gone=True,
                                                    gone_confirmed=True)])
        self.assertEqual(nis.pending_recheck(change), ("obsolete", "removed"))

    def test_webhook_503_keeps_the_event_pending(self):
        change = stock_change()
        self._write_kind("stock", [change], [listing(change)])
        with patch.object(deliver_webhook, "post_webhook", return_value=(503, None, None)):
            ok, status, _ = deliver_webhook.deliver(
                nis.webhook_body([change], change["at"]),
                "https://example.test/hook", "test", pending_path=self.pending)
        self.assertFalse(ok)
        self.assertEqual(status, 503)
        events = json.loads(self.pending.read_text())["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["id"], nis.event_id(change))
        self.assertEqual(events[0]["attempts"], 1)
        self.assertEqual(events[0]["change"]["to"], "in_stock")
        self.assertEqual(events[0]["change"]["url"], change["url"])


if __name__ == "__main__":
    unittest.main()
