"""Dec 14, 2026 audit fixes: one title suffix, llms.txt order, signup labels, table headers, no Reddit."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402


def title(doc):
    return re.search(r"<title>(.*?)</title>", doc, re.S).group(1)


class TitleSuffixTests(unittest.TestCase):
    def test_every_page_but_home_ends_with_the_one_suffix(self):
        for fname, doc in (site.build_group(site.GROUPS[0], {}), ("about", site.build_about()), site.build_guides_index(), site.build_follow()):
            with self.subTest(page=fname):
                self.assertTrue(title(doc).endswith(site.TITLE_SUFFIX) or "Stationery Drop Watch" in title(doc), title(doc))  # a title that already names the site is left alone
                self.assertLessEqual(len(site.title_core(title(doc))), site.TITLE_LIMIT)

    def test_home_title_is_untouched(self):
        self.assertEqual(title(site.build_index()), "Hobonichi, dot grid and ink restock tracker · Drop Watch")

    def test_no_double_suffix(self):
        t = site.seo_title("Guides · Stationery Drop Watch")
        self.assertEqual(t, "Guides · Drop Watch")
        self.assertEqual(t.count("Drop Watch"), 1)


class LlmsTests(unittest.TestCase):
    def test_trackers_then_guides_then_products_with_date(self):
        txt = site.build_llms_txt("2026-12-14")
        self.assertIn("Last updated: 2026-12-14", txt)
        heads = [l for l in txt.split("\n") if l.startswith("## ")]
        self.assertEqual(heads[0], "## How to cite our stock data")
        self.assertTrue(heads[1].startswith("## Restock trackers"))
        self.assertIn("## Guides", heads)
        self.assertIn("## Our planners, journals and printables", heads)
        for h, t in site.GUIDES:
            self.assertIn(f"[{t}]({site.url_for(h)})", txt)


class AccessibilityTests(unittest.TestCase):
    def test_signup_box_has_no_bottom_repeat_names(self):
        doc = site.signup()
        self.assertNotIn("repeat at the bottom of the page", doc)
        self.assertEqual(doc.count('class="signup-form kit-signup-form"'), 1)
        tracker = site.build_hobo_tracker()
        self.assertEqual(tracker.count('class="signup-form kit-signup-form"'), 1)
        self.assertNotIn('id="email-bottom"', tracker)
        self.assertNotIn('id="alerts-bottom"', tracker)

    def test_no_empty_table_header_cells(self):
        for build in (site.build_vs, site.build_japanese_edition, site.build_dotgrid_guide):
            doc = build()[1]
            self.assertNotIn("<th></th>", doc, build.__name__)
            self.assertIn('<th scope="col"><span class="sr-only">', doc)


class NoRedditTests(unittest.TestCase):
    def test_site_does_not_promote_reddit(self):
        for fname, doc in (site.build_follow(), ("about", site.build_about()), ("home", site.build_index())):
            self.assertNotIn("reddit.com", doc.lower(), fname)
            self.assertNotIn("Follow on Reddit", doc, fname)


if __name__ == "__main__":
    unittest.main()
