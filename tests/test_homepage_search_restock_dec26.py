"""26 Dec 2026 PR 2: homepage search-first layout, Just restocked, and SDW-12 search parity."""
import datetime as dt
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

APP = (ROOT / "site/assets/app.js").read_text(encoding="utf-8")
HOME_TITLE = "Hobonichi, dot grid and ink restock tracker · Drop Watch"


class HomepageLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = site.build_index()

    def test_title_and_single_signup_stay(self):
        self.assertIn(f"<title>{HOME_TITLE}</title>", self.doc)
        self.assertEqual(self.doc.count("kit-signup-form"), 1)
        self.assertEqual(self.doc.count('id="alerts"'), 1)
        self.assertIn('id="signup"', self.doc)

    def test_search_is_the_first_action_above_alerts(self):
        self.assertLess(self.doc.index("<h1>"), self.doc.index('class="find-bar"'))
        self.assertLess(self.doc.index('class="find-bar"'), self.doc.index('id="restocked"'))
        self.assertLess(self.doc.index('id="restocked"'), self.doc.index('id="trackers"'))
        self.assertLess(self.doc.index('id="trackers"'), self.doc.index('id="alerts"'))
        self.assertIn('href="/#alerts">Alerts</a>', self.doc)
        self.assertIn("Still looking? Set up restock alerts", self.doc)
        self.assertIn(">Find my item</label>", self.doc)
        self.assertIn('aria-keyshortcuts="/ Control+K Meta+K"', self.doc)

    def test_short_intro_stats_and_how_we_check(self):
        self.assertIn("Search live stock for Hobonichi, dot grid journals, notebooks, Field Notes, planners and inks.", self.doc)
        self.assertIn(f"{site.N_STORES} shops · Checked {site.CHECK_FREQ} · Last scan", self.doc)
        self.assertIn(site.tracker_count_label(), self.doc)
        self.assertIn("<summary>How we check stock</summary>", self.doc)
        self.assertIn('<details class="how-check" id="how-we-check">', self.doc)
        self.assertIn("listings checked successfully", self.doc)
        self.assertNotIn("We check official stores and independent shops for sold-out Hobonichi planners", self.doc)
        self.assertNotIn("bullet journal", self.doc.lower())

    def test_category_quick_links(self):
        nav = re.search(r'<nav class="quick-cats"[^>]*>(.*?)</nav>', self.doc, re.S).group(1)
        self.assertEqual(re.findall(r">([^<]+)</a>", nav),
                         ["Hobonichi", "Dot grid", "Notebooks", "Field Notes", "Planners", "Inks"])


class JustRestockedTests(unittest.TestCase):
    def render_feed(self, count):
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        urls = [f"https://example.test/sold-{i}" for i in range(count)]
        products = [dict(url=url, status="sold_out", section="hobonichi", store_id="fixture",
                         store="Fixture", label="Sold Through Cover", type="Cover",
                         canonical="cover-a5-glow-chianti", checked_at=now.isoformat(),
                         first_seen=(now - dt.timedelta(days=1)).isoformat()) for url in urls]
        events = [{"url": url, "to": "in_stock", "from": "sold_out",
                   "at": (now - dt.timedelta(minutes=12 + i)).isoformat(),
                   "label": "Sold Through Cover", "store": "Fixture Shop"}
                  for i, url in enumerate(urls)]
        # Give the builder oldest-first history and no competing events from either feed.
        with patch.dict(site.stock, products=products), patch.object(site, "changes", events[::-1]), \
                patch.object(site, "INK_CHANGES", []):
            return site.build_index(), urls

    def test_newest_twelve_distinct_restocks_are_shown_in_order(self):
        doc, urls = self.render_feed(13)
        self.assertEqual(re.findall(r'<a class="just-visit" href="([^"]+)"', doc), urls[:12])

    def test_separate_restock_and_check_labels_and_sold_through_watch(self):
        doc, (url,) = self.render_feed(1)
        item = next(li for li in re.findall(r'<li class="feed-item just-item\b.*?</li>', doc, re.S) if url in li)
        self.assertIn("Restocked", item)
        self.assertIn("Checked", item)
        self.assertIn("Sold out", item)
        self.assertIn("Add to watchlist", item)
        self.assertIn('data-now="sold_out"', item)
        self.assertIn("In stock now", doc)
        self.assertIn("See all", doc)

    def test_empty_state_when_nothing_new(self):
        doc, _ = self.render_feed(0)
        self.assertIn("Just restocked", doc)
        self.assertTrue("Nothing new" in doc or "No restocks" in doc)


class SearchParitySourceTests(unittest.TestCase):
    def test_shared_helpers_and_retryable_fetch(self):
        self.assertIn("window.DropWatchSearch", APP)
        self.assertIn("searchTokens", APP)
        self.assertIn("searchMatch", APP)
        self.assertIn("findIndexP = null", APP)
        self.assertIn("Search is temporarily unavailable", APP)
        self.assertIn("destinationFromIndex", APP)
        self.assertNotIn('.toLowerCase().includes(q)', APP)


if __name__ == "__main__":
    unittest.main()
