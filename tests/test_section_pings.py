"""Stock restocks ping when the stock checker finishes; ink restocks ping when the ink checker finishes.

The end-of-run ping excludes changes already sent in the same run. Nothing here adds a cooldown:
two verified restocks are two alerts, including ones a second apart.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import new_in_stock as nis  # noqa: E402


def stock(at="2026-12-15T20:47:40+00:00", url="https://shop.example/weeks", label="Weeks", **extra):
    row = dict(at=at, store_id="atlas", store="Atlas", label=label, url=url,
               **{"from": "sold_out", "to": "in_stock"})
    row.update(extra)
    return row


def ink(at="2026-12-15T20:58:00+00:00", url="https://shop.example/ink", **extra):
    row = dict(at=at, store_id="atlas", store="Atlas", label="Sailor ink", url=url, section="inks",
               ink_id="sailor-x", **{"from": "sold_out", "to": "in_stock"})
    row.update(extra)
    return row


def recorded_row(change):
    return dict(url=change["url"], store_id=change["store_id"], label=change["label"],
                status="in_stock", status_since=change["at"])


class LiveSiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "data" / "inks").mkdir(parents=True)
        self._cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, self._cwd)

    def _write_local(self, kind, change):
        path = self.tmp / ("data/inks/stock.json" if kind == "ink" else "data/stock.json")
        path.write_text(json.dumps({"products": [recorded_row(change)]}))

    def test_a_restock_is_ready_only_when_the_change_and_the_row_agree(self):
        change = stock()
        row = recorded_row(change)
        self.assertEqual(nis.missing_on_live([change], [change], [row]), [])
        self.assertEqual(nis.missing_on_live([change], [change], [dict(row, status="sold_out")]), [change["url"]])
        self.assertEqual(nis.missing_on_live([change], [change], [dict(row, status_since="2026-12-15T20:00:00+00:00")]), [change["url"]])
        self.assertEqual(nis.missing_on_live([change], [], [row]), [change["url"]])

    def test_every_restock_in_the_ping_has_to_be_on_the_live_files(self):
        first = stock()
        second = stock(at="2026-12-15T20:47:41+00:00", url="https://shop.example/cousin", label="Cousin")
        missing = nis.missing_on_live([first, second], [first, second], [recorded_row(first)])
        self.assertEqual(missing, [second["url"]])

    def test_ink_webhook_fields_do_not_have_to_be_on_the_live_change(self):
        change = ink()
        live = dict(change)
        live.pop("section", None)
        tagged = dict(change, tracker="inks", section="inks")
        self.assertEqual(nis.missing_on_live([tagged], [live], [recorded_row(change)]), [])

    def test_wait_retries_until_the_live_row_is_the_one_the_checker_wrote(self):
        change = stock()
        row = recorded_row(change)
        self._write_local("stock", change)
        state = {"n": 0}

        def fetch(url):
            state["n"] += 1
            ready = state["n"] > 2
            if url.endswith("/data/changes.json"):
                return [change] if ready else []
            if url.endswith("/data/stock.json"):
                return {"products": [row] if ready else []}
            raise AssertionError(url)

        slept = []
        missing = nis.wait_until_live("stock", [change], timeout_s=30, interval_s=10, fetch=fetch, sleep=slept.append)
        self.assertEqual(missing, [])
        self.assertEqual(slept, [10])

    def test_ink_check_reads_the_ink_files(self):
        change = ink()
        self._write_local("ink", change)
        seen = []

        def fetch(url):
            seen.append(url)
            if url.endswith("/data/inks/changes.json"):
                return [change]
            if url.endswith("/data/inks/stock.json"):
                return {"products": [recorded_row(change)]}
            raise AssertionError(url)

        self.assertEqual(nis.wait_until_live("ink", [change], timeout_s=0, fetch=fetch, sleep=lambda _s: None), [])
        self.assertEqual(seen, [
            "https://stationerydropwatch.com/data/inks/changes.json",
            "https://stationerydropwatch.com/data/inks/stock.json",
        ])

    def test_a_fetch_error_is_not_ready_and_does_not_raise(self):
        def fetch(_url):
            raise OSError("timed out")

        slept = []
        missing = nis.wait_until_live("stock", [stock()], timeout_s=0, fetch=fetch, sleep=slept.append)
        self.assertEqual(missing, ["https://shop.example/weeks"])
        self.assertEqual(slept, [])


class SameRunDedupeTests(unittest.TestCase):
    def test_two_restocks_a_second_apart_both_alert(self):
        first = stock()
        second = stock(at="2026-12-15T20:47:41+00:00", url="https://shop.example/cousin", label="Cousin")
        fresh = nis.fresh_in_stock([], [first, second])
        self.assertEqual(fresh, [first, second])
        self.assertEqual(nis.without_pinged(fresh, []), fresh)

    def test_exclude_drops_only_the_event_already_sent(self):
        first = stock()
        second = stock(at="2026-12-15T20:47:41+00:00", url="https://shop.example/cousin", label="Cousin")
        self.assertEqual(nis.without_pinged([first, second], [first]), [second])
        self.assertEqual(nis.without_pinged([first], [dict(first)]), [])

    def test_mark_pinged_appends_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fresh = tmp / "fresh.json"
            sent = tmp / "sent.json"
            fresh.write_text(json.dumps([stock(), stock(at="2026-12-15T20:47:41+00:00", url="https://shop.example/cousin", label="Cousin")]))
            self.assertEqual(nis.mark_pinged(str(fresh), str(sent)), 0)
            self.assertEqual(len(json.loads(sent.read_text())), 2)
            self.assertEqual(nis.mark_pinged(str(fresh), str(sent)), 0)
            self.assertEqual(len(json.loads(sent.read_text())), 2)
            extra = tmp / "extra.json"
            extra.write_text(json.dumps([stock(at="2026-12-15T20:50:00+00:00", url="https://shop.example/a6", label="A6")]))
            nis.mark_pinged(str(extra), str(sent))
            self.assertEqual(len(json.loads(sent.read_text())), 3)


class CliSplitTests(unittest.TestCase):
    def run_in_repo(self, files, head_files, args):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            run = lambda *a: subprocess.run(a, cwd=d, check=True, capture_output=True, text=True)
            run("git", "init", "-q")
            run("git", "config", "user.email", "a@b.c")
            run("git", "config", "user.name", "t")
            (d / "data" / "inks").mkdir(parents=True)
            for name, obj in head_files.items():
                path = d / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(obj))
            run("git", "add", "-A")
            run("git", "commit", "-qm", "head", "--allow-empty")
            for name, obj in files.items():
                path = d / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(obj))
            (d / "stores.json").write_text(json.dumps({"stores": [
                {"id": "atlas", "products": files["data/changes.json"]}]}))
            (d / "inks.json").write_text(json.dumps({"inks": [
                {"id": "sailor-x", "listings": files["data/inks/changes.json"]}]}))
            out = d / "out.json"
            r = subprocess.run([sys.executable, str(ROOT / "scripts/new_in_stock.py"), *args, str(out)],
                               cwd=d, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            return int(r.stdout.strip()), json.loads(out.read_text())

    def files(self):
        head = {"data/changes.json": [], "data/inks/changes.json": []}
        new = {"data/changes.json": [
            stock(),
            stock(at="2026-12-15T20:47:41+00:00", url="https://shop.example/cousin", label="Cousin"),
            stock(store_id="travelerscompanyusa", section="travelers", url="https://shop.example/tn"),
        ], "data/inks/changes.json": [ink(), ink(hidden=True, url="https://shop.example/hidden")]}
        return new, head

    def test_only_stock_skips_inks_and_keeps_every_planner_restock(self):
        new, head = self.files()
        n, fresh = self.run_in_repo(new, head, ["--only", "stock"])
        self.assertEqual(n, 2)
        self.assertEqual([c["url"] for c in fresh], ["https://shop.example/weeks", "https://shop.example/cousin"])
        self.assertTrue(all(c.get("tracker") is None for c in fresh))

    def test_only_ink_is_the_ink_flip_and_never_a_hidden_row(self):
        new, head = self.files()
        n, fresh = self.run_in_repo(new, head, ["--only", "ink"])
        self.assertEqual(n, 1)
        self.assertEqual(fresh[0]["tracker"], "inks")
        self.assertEqual(fresh[0]["section"], "inks")
        self.assertNotIn("hidden", fresh[0])

    def test_exclude_removes_the_stock_ping_from_the_catch_up(self):
        new, head = self.files()
        with tempfile.TemporaryDirectory() as tmp:
            pinged = Path(tmp) / "pinged.json"
            pinged.write_text(json.dumps([stock()]))
            n, fresh = self.run_in_repo(new, head, ["--exclude", str(pinged)])
        self.assertEqual(n, 2)
        urls = [c["url"] for c in fresh]
        self.assertEqual(urls, ["https://shop.example/cousin", "https://shop.example/ink"])
        self.assertNotIn("https://shop.example/weeks", urls)

    def test_missing_exclude_file_keeps_the_full_list(self):
        new, head = self.files()
        n, fresh = self.run_in_repo(new, head, ["--exclude", "/tmp/does-not-exist-pinged-restocks.json"])
        self.assertEqual(n, 3)  # two stock + one ink; travelers and hidden stay out


if __name__ == "__main__":
    unittest.main()
