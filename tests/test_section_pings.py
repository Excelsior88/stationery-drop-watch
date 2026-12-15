"""Stock restocks ping when the stock checker finishes; ink restocks ping when the ink checker finishes.

The end-of-run ping excludes changes already sent in the same run. Nothing here adds a cooldown:
two verified restocks are two alerts, including ones a second apart.
"""
import json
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
