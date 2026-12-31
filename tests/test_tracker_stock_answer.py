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
CHECKED = "2026-12-28T22:00:06+00:00"


def checked_et(iso=CHECKED):
    """fmt_et() label for iso, including the year once the clock is past that year."""
    return site.fmt_et(iso)


def listing(**kwargs):
    row = {
        "canonical": "weeks-midnight-blue",
        "url": "https://example.test/item",
        "status": "sold_out",
        "checked_at": CHECKED,
        "store_id": "atlas",
    }
    row.update(kwargs)
    return row


def answer_text(rows, run_finished=None):
    html_out = site.stock_answer_html(rows, run_finished)
    return html.unescape(re.sub(r"<[^>]+>", "", html_out))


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
        text = answer_text(rows)
        self.assertEqual(
            text,
            f"Last checked {checked_et()}, 2 of 5 tracked products are in stock at one or more shops. "
            "2 couldn't be checked.",
        )
        self.assertNotIn("at at least one shop", text)
        self.assertNotIn("0 of", text)
        self.assertNotRegex(text.lower(), r"failed-item|sold out")

    def test_gone_listing_is_under_review_and_not_a_failed_check(self):
        rows = [listing(canonical="gone-item", status="unknown", gone_confirmed=True)]
        counts = site.stock_answer_counts(rows)
        self.assertEqual(counts["unchecked"], 0)
        self.assertEqual(counts["unavailable"], 1)
        self.assertEqual(counts["in_stock"], 0)
        self.assertEqual(
            answer_text(rows),
            f"Last checked {checked_et()}, all listings for 1 tracked product are unavailable and under review.",
        )
        rows.append(listing(canonical="gone-item", status="unknown", url="https://example.test/temp"))
        self.assertEqual(site.stock_answer_counts(rows)["unchecked"], 1)
        self.assertEqual(site.stock_answer_counts(rows)["unavailable"], 0)
        self.assertIn("couldn't check the 1 tracked product", answer_text(rows))

    def test_empty_or_missing_data_omits_the_block(self):
        self.assertEqual(site.stock_answer_html([]), "")
        self.assertEqual(site.stock_answer_html(None), "")
        self.assertEqual(site.stock_answer_html([listing(checked_at=None)], run_finished=None), "")
        self.assertEqual(site.stock_answer_html([listing(canonical="", url="", ink_id="")]), "")
        self.assertEqual(site.stock_answer_html([listing(checked_at="not-a-timestamp")]), "")

    def test_timestamp_is_eastern_and_kept_in_datetime(self):
        iso = CHECKED
        html_out = site.stock_answer_html([listing(status="in_stock", checked_at=iso)])
        match = TIME_RE.search(html_out)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), iso)
        visible = html.unescape(match.group(2))
        self.assertEqual(visible, checked_et())
        self.assertIn("ET", visible)
        self.assertNotIn("UTC", visible)
        self.assertNotIn("GMT", visible)
        self.assertRegex(visible, r"\d{1,2}:\d{2} (AM|PM) ET")
        noon_utc = "2026-07-04T16:00:00+00:00"
        summer = html.unescape(TIME_RE.search(site.stock_answer_html(
            [listing(status="in_stock", checked_at=noon_utc)])).group(2))
        self.assertEqual(summer, checked_et(noon_utc))
        self.assertIn("12:00 PM ET", summer)

    def test_run_finished_is_used_when_rows_have_no_checked_at(self):
        iso = "2026-11-08T08:14:52+00:00"
        html_out = site.stock_answer_html([listing(checked_at=None, status="in_stock")], run_finished=iso)
        self.assertIn(f'datetime="{iso}"', html_out)
        self.assertEqual(
            answer_text([listing(checked_at=None, status="in_stock")], run_finished=iso),
            f"Last checked {checked_et(iso)}, 1 of 1 tracked product is in stock at one or more shops.",
        )

    def test_zero_of_one_sold_out_product_uses_singular_agreement(self):
        self.assertEqual(
            answer_text([listing(canonical="only-one", status="sold_out")]),
            f"Last checked {checked_et()}, 0 of 1 tracked product is in stock at one or more shops.",
        )

    def test_one_of_one_in_stock_product_uses_singular_agreement(self):
        self.assertEqual(
            answer_text([listing(canonical="only-one", status="in_stock")]),
            f"Last checked {checked_et()}, 1 of 1 tracked product is in stock at one or more shops.",
        )

    def test_one_of_five_products_uses_singular_verb_and_plural_noun(self):
        rows = [
            listing(canonical="a", status="in_stock", url="https://example.test/a"),
            listing(canonical="b", status="sold_out", url="https://example.test/b"),
            listing(canonical="c", status="sold_out", url="https://example.test/c"),
            listing(canonical="d", status="sold_out", url="https://example.test/d"),
            listing(canonical="e", status="sold_out", url="https://example.test/e"),
        ]
        self.assertEqual(
            answer_text(rows),
            f"Last checked {checked_et()}, 1 of 5 tracked products is in stock at one or more shops.",
        )

    def test_preorder_products_are_named_in_the_second_sentence(self):
        rows = [
            listing(canonical="stocked", status="in_stock", url="https://example.test/a"),
            listing(canonical="preorder-one", status="preorder", url="https://example.test/b"),
            listing(canonical="sold", status="sold_out", url="https://example.test/c"),
        ]
        counts = site.stock_answer_counts(rows)
        self.assertEqual(counts["preorder"], 1)
        self.assertEqual(
            answer_text(rows),
            f"Last checked {checked_et()}, 1 of 3 tracked products is in stock at one or more shops. "
            "1 is on preorder.",
        )

    def test_coming_soon_only_products_are_not_treated_as_sold_out(self):
        rows = [
            listing(canonical="stocked", status="in_stock", url="https://example.test/a"),
            listing(canonical="soon", status="coming_soon", url="https://example.test/b"),
            listing(canonical="sold", status="sold_out", url="https://example.test/c"),
        ]
        counts = site.stock_answer_counts(rows)
        self.assertEqual(counts["coming_soon"], 1)
        self.assertEqual(counts["in_stock"], 1)
        self.assertEqual(
            answer_text(rows),
            f"Last checked {checked_et()}, 1 of 3 tracked products is in stock at one or more shops. "
            "1 is not yet on sale.",
        )

    def test_mixed_offset_timestamps_use_the_newest_instant(self):
        rows = [
            listing(canonical="early", status="in_stock", url="https://example.test/a",
                    checked_at="2026-12-28T22:30:00+00:00"),
            listing(canonical="late", status="sold_out", url="https://example.test/b",
                    checked_at="2026-12-28T18:00:00-05:00"),
        ]
        html_out = site.stock_answer_html(rows)
        self.assertIn('datetime="2026-12-28T18:00:00-05:00"', html_out)
        self.assertEqual(
            answer_text(rows),
            f"Last checked {checked_et('2026-12-28T18:00:00-05:00')}, 1 of 2 tracked products is in stock at one or more shops.",
        )

    def test_non_dict_listings_are_skipped(self):
        rows = [listing(canonical="kept", status="in_stock"), "bad", None, 3, ["nope"]]
        self.assertEqual(
            answer_text(rows),
            f"Last checked {checked_et()}, 1 of 1 tracked product is in stock at one or more shops.",
        )
        self.assertEqual(site.stock_answer_counts(rows)["items"], 1)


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
            text = html.unescape(re.sub(r"<[^>]+>", "", answer.group(1)))
            self.assertTrue(text.startswith("Last checked "), rel)
            if "couldn't check" not in text:
                self.assertIn("in stock at one or more shops", text, rel)
                self.assertRegex(text, r"tracked products? (is|are) in stock", rel)
            self.assertNotIn("tracked item", text, rel)
            self.assertNotIn("at at least one shop", text, rel)
            self.assertNotIn("As of ", text, rel)
        self.assertEqual(missing, [], "tracker pages missing the stock answer")
        self.assertEqual(misplaced, [], "stock answer is not between the H1 and the signup")

    def test_built_hobonichi_answer_counts_products_not_listings(self):
        doc = (SITE / "hobonichi-restock-tracker" / "index.html").read_text(encoding="utf-8")
        text = html.unescape(re.sub(r"<[^>]+>", "", ANSWER_RE.search(doc).group(1)))
        self.assertRegex(
            text,
            r"^Last checked .+, \d+ of \d+ tracked products (is|are) in stock at one or more shops\.",
        )
        self.assertNotIn("tracked items", text)
        planner = (SITE / "hobonichi-techo-2027-planner-a6" / "index.html").read_text(encoding="utf-8")
        planner_text = html.unescape(re.sub(r"<[^>]+>", "", ANSWER_RE.search(planner).group(1)))
        self.assertIn("1 of 1 tracked product is in stock at one or more shops.", planner_text)
        self.assertNotIn("tracked item", planner_text)

    def test_design_pages_do_not_get_the_broad_tracker_answer(self):
        design = SITE / "hobonichi-weeks-2027" / "midnight-blue" / "index.html"
        self.assertTrue(design.is_file())
        self.assertNotIn('class="stock-answer"', design.read_text(encoding="utf-8"))

    def test_travelers_notebook_is_not_a_live_tracker(self):
        self.assertFalse((SITE / "travelers-company-limited-edition" / "index.html").read_text(
            encoding="utf-8").count('class="stock-answer"'))


if __name__ == "__main__":
    unittest.main()
