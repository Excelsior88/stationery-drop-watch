"""Post-Christmas switch for the Christmas cutoff guide (owner approved Dec 21, 2026; merge Dec 26)."""
import datetime as dt
import html as htmllib
import importlib.util
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site

SPEC = importlib.util.spec_from_file_location("check_guide_freshness", ROOT / "scripts" / "check_guide_freshness.py")
fresh = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fresh)

SLUG = "last-day-to-order-for-christmas-delivery-2026"
NOTICE = "The 2026 Christmas shipping cutoffs have passed."


def archived():
    return mock.patch.object(site, "christmas_archived", lambda today=None: True)


class PostChristmasSwitchTests(unittest.TestCase):
    def test_switch_starts_on_dec_26_detroit(self):
        self.assertEqual(site.XMAS_ARCHIVE_FROM, dt.date(2026, 12, 26))
        self.assertFalse(site.christmas_archived(dt.date(2026, 12, 25)))
        self.assertTrue(site.christmas_archived(dt.date(2026, 12, 26)))
        self.assertTrue(site.christmas_archived(dt.date(2027, 1, 5)))

    def test_before_switch_page_and_blurbs_are_unchanged(self):
        if site.christmas_archived():
            self.skipTest("running on or after Dec 26, 2026")
        _, html = site.build_christmas_cutoffs()
        self.assertNotIn(NOTICE, html)
        self.assertNotIn("xmas-archive-notice", html)
        self.assertEqual(site.guide_blurb(SLUG + "/"), site.GUIDE_BLURBS[SLUG + "/"])

    def test_after_switch_notice_is_at_the_top_with_both_links(self):
        with archived():
            _, html = site.build_christmas_cutoffs()
        article = re.search(r"<article.*?</article>", html, re.S).group(0)
        self.assertIn(NOTICE, article)
        self.assertLess(article.index("xmas-archive-notice"), article.index("<h1>"))
        self.assertIn('href="/hobonichi-restock-tracker/"', article)
        self.assertIn('href="/hobonichi-january-start-vs-april-start/"', article)
        # The 2026 reference stays below the notice.
        self.assertIn('id="shops"', article)
        self.assertIn('id="carriers"', article)
        self.assertLess(article.index("xmas-archive-notice"), article.index('id="quick"'))
        # Still at most one signup form.
        self.assertLessEqual(len(re.findall(r"<form[^>]*kit-signup-form", html)), 1)
        self.assertNotIn("\u2014", re.search(r'<aside class="gift-note xmas-archive-notice".*?</aside>', html, re.S).group(0))

    def _meta_description(self, html):
        return htmllib.unescape(re.search(r'<meta name="description" content="([^"]*)"', html).group(1))

    def test_meta_description_unchanged_before_switch(self):
        if site.christmas_archived():
            self.skipTest("running on or after Dec 26, 2026")
        _, html = site.build_christmas_cutoffs()
        desc = self._meta_description(html)
        self.assertTrue(desc.startswith("Which stationery shops have posted a last day to order for Christmas 2026?"), desc)
        self.assertNotIn("Archived", desc)

    def test_meta_description_switches_to_archived_on_dec_26(self):
        self.assertFalse(site.christmas_archived(dt.date(2026, 12, 25)))
        self.assertTrue(site.christmas_archived(dt.date(2026, 12, 26)))
        with archived():
            _, html = site.build_christmas_cutoffs()
        desc = self._meta_description(html)
        self.assertEqual(desc, "Archived 2026 reference: the shop and carrier last-order dates we recorded "
                               "for Christmas delivery 2026. The 2026 cutoffs have passed.")
        self.assertLessEqual(len(desc), 155)
        # Social preview descriptions use the same text.
        self.assertIn(f'<meta property="og:description" content="{desc}">', html)

    def test_after_switch_blurbs_say_archived(self):
        with archived():
            _, idx = site.build_guides_index()
            llms = site.build_llms_txt()
            items = site.search_index()["items"]
        for doc in (idx, llms):
            self.assertIn(site.XMAS_ARCHIVE_BLURB, doc)
            self.assertNotIn("shops have posted a cutoff", doc)
        item = next(i for i in items if i["id"] == "guide-" + SLUG)
        self.assertEqual(item["s"], site.XMAS_ARCHIVE_BLURB)

    def test_freshness_does_not_flag_the_archived_guide(self):
        self.assertTrue(fresh.christmas_guide_archived())
        for day in (dt.date(2026, 12, 26), dt.date(2027, 1, 10)):
            self.assertFalse(any("Christmas" in line for line in fresh.check(day)), day)
        self.assertEqual(fresh.main(["--today", "2026-12-26", "--strict"]), 0)


if __name__ == "__main__":
    unittest.main()
