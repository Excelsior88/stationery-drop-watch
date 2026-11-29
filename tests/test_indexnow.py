"""IndexNow change detection: stock-only runs never ping; content changes ping exactly the pages they touch."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import scripts.indexnow as ix

REPO = Path(__file__).resolve().parent.parent
B = "https://stationerydropwatch.com/"


def repo_copy(tmp):
    dst = Path(tmp) / "repo"
    shutil.copytree(REPO, dst, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
    return dst


class RealBuildTests(unittest.TestCase):
    """Fingerprint real builds of this repo with one thing changed."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base_repo = repo_copy(cls.tmp.name)
        cls.base = ix.build_fingerprint(cls.base_repo)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def variant(self, edit):
        with tempfile.TemporaryDirectory() as t:
            r = Path(t) / "repo"
            shutil.copytree(self.base_repo, r)
            edit(r)
            return ix.build_fingerprint(r)

    def test_key_file_is_served_from_site_root(self):
        f = REPO / "site" / f"{ix.KEY}.txt"
        self.assertTrue(f.is_file())
        self.assertEqual(f.read_text(), ix.KEY)
        self.assertRegex(ix.KEY, r"^[0-9a-f]{32}$")
        self.assertEqual(ix.KEY_LOCATION, f"{B}{ix.KEY}.txt")

    def test_baseline_covers_the_sitemap(self):
        self.assertGreater(len(self.base["pages"]), 50)
        self.assertIn(B, self.base["pages"])

    def test_stock_only_change_sends_nothing(self):
        def flip(r):
            for rel in ("data/stock.json", "data/inks/stock.json"):
                p = r / rel
                s = json.loads(p.read_text())
                s["run_finished"] = s["run_started"] = "2030-05-05T05:05:05+00:00"
                for row in s["products"]:
                    row["status"] = "sold_out" if row.get("status") == "in_stock" else "in_stock"
                    row["checked_at"] = row["status_since"] = "2030-05-05T05:05:05+00:00"
                    row["available_variants"] = 0
                    if "price_cents" in row:
                        row["price_cents"] = 12345
                p.write_text(json.dumps(s))
            ch = json.loads((r / "data/changes.json").read_text())
            ch.append(dict(ch[-1], at="2030-05-05T05:05:05+00:00", **{"from": "sold_out", "to": "in_stock"}))
            (r / "data/changes.json").write_text(json.dumps(ch))
        self.assertEqual(ix.changed_urls(self.base, self.variant(flip)), [])

    def test_guide_text_change_sends_only_that_guide(self):
        old = "<p>The help center says there are <strong>no April-start editions</strong> of:</p>"
        def edit(r):
            p = r / "scripts/build_site.py"
            src = p.read_text()
            assert old in src
            p.write_text(src.replace(old, old.replace("help center says", "help center clearly says")))
        self.assertEqual(ix.changed_urls(self.base, self.variant(edit)),
                         [B + "hobonichi-january-start-vs-april-start/"])


class ManifestTests(unittest.TestCase):
    """Synthetic sites: sitemap additions/removals, baselines and the ping itself."""

    def site(self, tmp, pages):
        s = Path(tmp)
        locs = "".join(f"<url><loc>{B}{p}</loc></url>" for p in pages)
        (s / "sitemap.xml").write_text(f"<urlset>{locs}</urlset>")
        for p, main in pages.items():
            f = ix.url_to_file(s, B + p)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(f"<html><head><title>T</title></head><body><header>nav</header><main>{main}</main>"
                         f"<footer>&copy; 2026</footer></body></html>")
        return ix.fingerprint_site(s)

    def test_new_page_in_sitemap_is_sent(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            old = self.site(a, {"": "home", "guides/": "list"})
            new = self.site(b, {"": "home", "guides/": "list", "new-guide/": "hello"})
        self.assertEqual(ix.changed_urls(old, new), [B + "new-guide/"])

    def test_removed_page_is_sent_and_header_footer_time_are_ignored(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            old = self.site(a, {"": 'home <time datetime="x">10:23 PM</time>', "gone/": "bye"})
            new = self.site(b, {"": 'home <time datetime="y">10:53 PM</time>'})
        self.assertEqual(ix.changed_urls(old, new), [B + "gone/"])

    def test_no_previous_manifest_is_a_baseline(self):
        new = {"version": ix.VERSION, "host": ix.HOST, "pages": {B: "a"}}
        self.assertEqual(ix.changed_urls(None, new), [])
        self.assertEqual(ix.changed_urls({"version": 0, "host": ix.HOST, "pages": {}}, new), [])
        self.assertEqual(ix.changed_urls(new, None), [])

    def test_nothing_changed_makes_no_request(self):
        with mock.patch("urllib.request.urlopen") as u:
            self.assertEqual(ix.ping([]), 0)
            u.assert_not_called()

    def test_dry_run_makes_no_request(self):
        with mock.patch("urllib.request.urlopen") as u:
            ix.ping([B + "x/"], dry_run=True)
            u.assert_not_called()

    def test_request_body_and_cap(self):
        urls = [f"{B}p{i}/" for i in range(ix.MAX_URLS + 5)]
        sent = {}
        class R:
            status = 202
            def __enter__(self): return self
            def __exit__(self, *a): return False
        def fake(req, timeout):
            sent["url"], sent["body"] = req.full_url, json.loads(req.data)
            return R()
        with mock.patch("urllib.request.urlopen", fake):
            self.assertEqual(ix.ping(urls), 202)
        self.assertEqual(sent["url"], "https://api.indexnow.org/indexnow")
        self.assertEqual(sent["body"]["host"], "stationerydropwatch.com")
        self.assertEqual(sent["body"]["key"], ix.KEY)
        self.assertEqual(sent["body"]["keyLocation"], ix.KEY_LOCATION)
        self.assertEqual(len(sent["body"]["urlList"]), ix.MAX_URLS)

    def test_network_failure_never_raises(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
            self.assertEqual(ix.ping([B]), 0)
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(ix.main(["ping", "--old", f"{t}/missing.json", "--new", f"{t}/missing2.json"]), 0)


if __name__ == "__main__":
    unittest.main()
