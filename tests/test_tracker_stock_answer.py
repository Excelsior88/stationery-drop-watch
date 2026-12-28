"""Timestamped stock answer under tracker H1s: counts come from the same listings the page renders."""
import html
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SITE = ROOT / "site"
HOME_TITLE = "Hobonichi, dot grid and ink restock tracker · Drop Watch"
ANSWER_RE = re.compile(r'<p class="stock-answer">(.*?)</p>', re.S)
TIME_RE = re.compile(r'<time class="time-instant" datetime="([^"]+)"[^>]*>(.*?)</time>')
H1_RE = re.compile(r"<h1>.*?</h1>", re.S)


def listing(**kwargs):
    row = {
        "canonical": "weeks-midnight-blue",
        "url": "https://example.test/item",
        "status": "sold_out",
        "checked_at": "2026-12-28T22:00:06+00:00",
        "store_id": "atlas",
    }
    row.update(kwargs)
    return row


def broad_tracker_files():
    files = [SITE / "hobonichi-restock-tracker" / "index.html"]
    for g in site.GROUPS:
        files.append(SITE / g["slug"] / "index.html")
    if "everyday" in site.LIVE:
        for _bid, slug, _name in site.EVERYDAY_BRAND_PAGES:
            path = SITE / site.EVERYDAY_SLUG / slug / "index.html"
            if path.is_file():
                files.append(path)
    if site.INK_LIVE:
        files.append(SITE / site.INK_SLUG / "index.html")
        for _bid, slug, _name in site.INK_BRAND_PAGES:
            path = SITE / site.INK_SLUG / slug / "index.html"
            if path.is_file():
                files.append(path)
    live = []
    for path in files:
        if not path.is_file():
            continue
        doc = path.read_text(encoding="utf-8")
        if "<h1>" in doc and 'id="alerts"' in doc and "Moved:" not in doc:
            live.append(path)
    return live


class StockAnswerCountsTests(unittest.TestCase):
    def test_failed_check_is_couldnt_check_not_in_or_out_of_stock(self):
        rows = [
            listing(canonical="in-stock-item", status="in_stock", url="https://example.test/a"),
            listing(canonical="sold-out-item", status="sold_out", url="https://example.test/b"),
            listing(canonical="failed-item", status="unknown", url="https://example.test/c"),
            listing(canonical="mixed-item", status="sold_out", url="https://example.test/d1", store_id="atlas"),
            listing(canonical="mixed-item", status="unknown", url="https://example.test/d2", store_id="baum"),
            listing(canonical="available-despite-fail", status="in_stock", url="https://example.test/e1"),
            listing(canonical="available-despite-fail", status="unknown", url="https://example.test/e2", store_id="baum"),
        ]
        counts = site.stock_answer_counts(rows)
        self.assertEqual(counts["items"], 5)
        self.assertEqual(counts["in_stock"], 2)
        self.assertEqual(counts["unchecked"], 2)
        html_out = site.stock_answer_html(rows)
        text = html.unescape(re.sub(r"<[^>]+>", "", html_out))
        self.assertIn("2 of 5 tracked items are in stock at one or more shops.", text)
        self.assertNotIn("at at least one shop", text)
        self.assertIn("2 couldn't be checked", text)
        self.assertNotIn("0 of", text)
        self.assertNotRegex(text.lower(), r"failed-item|sold out")

    def test_gone_listing_counts_as_couldnt_check(self):
        rows = [listing(canonical="gone-item", status="unknown", gone_confirmed=True)]
        counts = site.stock_answer_counts(rows)
        self.assertEqual(counts["unchecked"], 1)
        self.assertEqual(counts["in_stock"], 0)
        text = html.unescape(re.sub(r"<[^>]+>", "", site.stock_answer_html(rows)))
        self.assertIn("couldn't check any of the 1 tracked item", text)

    def test_empty_or_missing_data_omits_the_block(self):
        self.assertEqual(site.stock_answer_html([]), "")
        self.assertEqual(site.stock_answer_html(None), "")
        self.assertEqual(site.stock_answer_html([listing(checked_at=None)], run_finished=None), "")
        self.assertEqual(site.stock_answer_html([listing(canonical="", url="", ink_id="")]), "")
        self.assertEqual(site.stock_answer_html([listing(checked_at="not-a-timestamp")]), "")

    def test_timestamp_is_eastern_and_kept_in_datetime(self):
        iso = "2026-12-28T22:00:06+00:00"
        html_out = site.stock_answer_html([listing(status="in_stock", checked_at=iso)])
        match = TIME_RE.search(html_out)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), iso)
        visible = html.unescape(match.group(2))
        self.assertEqual(visible, site.fmt_et(iso))
        self.assertIn("ET", visible)
        self.assertNotIn("UTC", visible)
        self.assertNotIn("GMT", visible)
        self.assertRegex(visible, r"\d{1,2}:\d{2} (AM|PM) ET")
        noon_utc = "2026-07-04T16:00:00+00:00"
        summer = html.unescape(TIME_RE.search(site.stock_answer_html(
            [listing(status="in_stock", checked_at=noon_utc)])).group(2))
        self.assertEqual(summer, site.fmt_et(noon_utc))
        self.assertIn("12:00 PM ET", summer)

    def test_run_finished_is_used_when_rows_have_no_checked_at(self):
        iso = "2026-11-08T08:14:52+00:00"
        html_out = site.stock_answer_html([listing(checked_at=None, status="in_stock")], run_finished=iso)
        self.assertIn(f'datetime="{iso}"', html_out)
        self.assertIn("ET", html.unescape(html_out))


class BuiltTrackerAnswerTests(unittest.TestCase):
    def test_homepage_title_is_unchanged_and_home_has_no_stock_answer(self):
        home = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertIn(f"<title>{HOME_TITLE}</title>", home)
        self.assertNotIn('class="stock-answer"', home)

    def test_broad_tracker_pages_put_the_answer_under_h1_and_above_signup(self):
        missing = []
        misplaced = []
        for path in broad_tracker_files():
            doc = path.read_text(encoding="utf-8")
            rel = path.relative_to(SITE).as_posix()
            answer = ANSWER_RE.search(doc)
            if not answer:
                missing.append(rel)
                continue
            h1 = H1_RE.search(doc)
            signup = doc.find('id="alerts"')
            if not h1 or not (h1.end() < answer.start() < signup):
                misplaced.append(rel)
            stamp = TIME_RE.search(answer.group(1))
            self.assertIsNotNone(stamp, rel)
            self.assertIn("ET", html.unescape(stamp.group(2)), rel)
            self.assertEqual(doc.count("kit-signup-form"), 1, rel)
            self.assertNotIn("$", answer.group(0), rel)
            answer_text = html.unescape(re.sub(r"<[^>]+>", "", answer.group(1)))
            if "couldn't check any of" not in answer_text:
                self.assertIn("in stock at one or more shops", answer_text, rel)
            self.assertNotIn("at at least one shop", answer_text, rel)
        self.assertEqual(missing, [], "tracker pages missing the stock answer")
        self.assertEqual(misplaced, [], "stock answer is not between the H1 and the signup")

    def test_built_hobonichi_counts_match_the_page_listings(self):
        doc = (SITE / "hobonichi-restock-tracker" / "index.html").read_text(encoding="utf-8")
        expected = site.stock_answer_html(site.hobo_products(), site.stock.get("run_finished"))
        self.assertIn(expected, doc)
        counts = site.stock_answer_counts(site.hobo_products())
        text = html.unescape(re.sub(r"<[^>]+>", "", ANSWER_RE.search(doc).group(1)))
        self.assertIn(f"{counts['in_stock']} of {counts['items']} tracked items", text)
        if counts["unchecked"]:
            self.assertIn("couldn't be checked", text)

    def test_design_pages_do_not_get_the_broad_tracker_answer(self):
        design = SITE / "hobonichi-weeks-2027" / "midnight-blue" / "index.html"
        self.assertTrue(design.is_file())
        self.assertNotIn('class="stock-answer"', design.read_text(encoding="utf-8"))

    def test_travelers_notebook_is_not_a_live_tracker(self):
        self.assertFalse((SITE / "travelers-company-limited-edition" / "index.html").read_text(
            encoding="utf-8").count('class="stock-answer"'))


if __name__ == "__main__":
    unittest.main()
