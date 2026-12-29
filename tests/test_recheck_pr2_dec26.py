"""Dec 26 2026 recheck PR 2: R3, R4, R5, R6, R7, and SDW-20."""
import os
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SITE = ROOT / "site"
APP = (ROOT / "site/assets/app.js").read_text(encoding="utf-8")
TIME = (ROOT / "site/assets/local-time.js").read_text(encoding="utf-8")
HOME_TITLE = "Hobonichi, dot grid and ink restock tracker · Drop Watch"
HUBS = (
    "hobonichi-restock-tracker/index.html",
    "everyday-notebooks/index.html",
    "tomoe-river-planners/index.html",
    "dot-grid-journal-restock-tracker/index.html",
    "limited-edition-fountain-pen-ink/index.html",
    "field-notes-restock-tracker/index.html",
)


class ElapsedClockTests(unittest.TestCase):
    def test_homepage_and_trackers_ship_exact_elapsed_markup(self):
        home = site.build_index()
        self.assertIn(f"<title>{HOME_TITLE}</title>", home)
        self.assertIn('class="time-elapsed"', home)
        self.assertIn("Last scan", home)
        self.assertNotRegex(home, r'Last scan <time datetime="[^"]+">\d+ min ago</time>')
        tracker = site.build_hobo_tracker()
        self.assertIn('class="time-elapsed"', tracker)
        self.assertIn("Latest scan completed", tracker)

    def test_local_time_ages_relative_labels(self):
        self.assertIn("formatElapsed", TIME)
        self.assertIn("applyElapsedTimes", TIME)
        self.assertIn("visibilitychange", TIME)
        self.assertIn("document.hidden", TIME)
        run = subprocess.run(["node", str(ROOT / "tests/local-time.test.js")], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


class SharedSortAndStockTests(unittest.TestCase):
    def test_hub_cards_carry_sort_keys(self):
        for rel in HUBS:
            if rel.startswith("hobonichi"):
                continue
            html = (SITE / rel).read_text(encoding="utf-8")
            self.assertIn("data-sort-name=", html, rel)
            self.assertIn("data-restocked=", html, rel)
            self.assertIn("data-added=", html, rel)
            self.assertIn("data-in-shops=", html, rel)

    def test_shared_handler_sorts_and_unifies_stock_state(self):
        self.assertIn("applyCardSort", APP)
        self.assertIn("origIndex", APP)
        self.assertIn('params.get("instock") === "1" || params.get("status") === "in_stock"', APP)
        self.assertNotIn('if (instockEl && instockEl.checked && statusEl) statusEl.value = "in_stock"', APP)
        self.assertIn("Try searching in English, or clear the search.", APP)
        self.assertIn(r"\p{L}\p{N}", APP)


class WatchlistAndPrivacyTests(unittest.TestCase):
    def test_draft_scope_choice_and_privacy_storage_note(self):
        html = (SITE / "everyday-notebooks/index.html").read_text(encoding="utf-8")
        self.assertIn('class="draft-scope"', html)
        self.assertIn("Use saved watchlist", html)
        self.assertIn("Use trackers", html)
        self.assertIn("Discard saved draft", html)
        self.assertEqual(html.count("kit-signup-form"), 1)
        privacy = site.build_privacy()
        self.assertIn("sdw-draft-watchlist", privacy)
        self.assertIn("local storage", privacy)
        self.assertIn("session storage", privacy)
        self.assertIn("Even after a successful signup, the draft stays on this device.", privacy)
        retention = privacy.split('<h2 id="how-long-we-keep-it">', 1)[1].split("</ul>", 1)[0]
        self.assertIn("kept in local storage, even after signup", retention)
        self.assertIn("on this browser is confirmed, the saved items are removed from the draft", retention)
        self.assertIn("Only the items you submit are sent to us.", retention)
        self.assertNotIn("complete a successful signup", privacy)
        self.assertIn("draftScope", APP)
        self.assertIn("Choose your saved watchlist or trackers", APP)


class StickyHeaderSourceTests(unittest.TestCase):
    def test_scroll_handler_skips_hidden_tables(self):
        self.assertIn("IntersectionObserver", APP)
        self.assertIn("nearbyWraps", APP)
        self.assertIn("wrapHidden", APP)
        self.assertIn("item.skip && item.thead.dataset.pinSkip", APP)


class BrowserRecheckTests(unittest.TestCase):
    def _chrome_ready(self):
        chrome = "/usr/local/bin/google-chrome"
        return Path(chrome).exists() and Path("/tmp/qa-browser/node_modules/puppeteer-core").exists()

    def test_browser_covers_r3_through_sdw20(self):
        if not self._chrome_ready():
            self.skipTest("Chrome or puppeteer-core is not available")
        env = os.environ.copy()
        env["NODE_PATH"] = "/tmp/qa-browser/node_modules"
        env["SITE_ORIGIN"] = "http://127.0.0.1:8797"
        server = subprocess.Popen(
            [sys.executable, "-m", "http.server", "8797", "--bind", "127.0.0.1"],
            cwd=SITE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(30):
            try:
                urllib.request.urlopen("http://127.0.0.1:8797/", timeout=1).read()
                break
            except Exception:
                time.sleep(0.1)
        try:
            run = subprocess.run(
                ["node", str(ROOT / "tests/recheck_pr2_browser.mjs")],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=240,
            )
        finally:
            server.kill()
            server.wait(timeout=5)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("browser recheck pr2 ok", run.stdout)


if __name__ == "__main__":
    unittest.main()
