"""Restock-frequency guide draft (Dec 21, 2026): live counts, one signup, JetPens link-only note, content rules, freshness hook."""
import datetime as dt
import html
import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SPEC = importlib.util.spec_from_file_location("check_guide_freshness", ROOT / "scripts" / "check_guide_freshness.py")
fresh = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fresh)

SLUG = "how-often-do-stationery-shops-restock"


def text_of(doc):
    m = doc[doc.find("<main"):doc.find("</main>")]
    m = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", m, flags=re.S)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m)))


class RestockFrequencyGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fname, cls.doc = site.build_restock_frequency_guide()
        cls.text = text_of(cls.doc)
        cls.g = site.restock_guide_stats()

    def test_slug_and_registration(self):
        self.assertEqual(self.fname, SLUG + "/")
        self.assertIn(SLUG + "/", dict(site.GUIDES))
        self.assertIn(f"https://stationerydropwatch.com/{SLUG}/", site.build_sitemap())
        self.assertIn(f'href="/{SLUG}/"', site.build_guides_index()[1])
        self.assertTrue((ROOT / "site" / SLUG / "index.html").exists())

    def test_counts_match_the_published_logs(self):
        """The headline 7-day number equals an independent recount of the logs the site's pages use."""
        end = dt.datetime.fromisoformat(site.stock["run_finished"])
        start = end - dt.timedelta(days=7)
        # The logs the site's pages use: takedowns, link-only shops and inks not on the public ink tracker are left out.
        logs = list(site.changes) + list(site.INK_CHANGES)
        n = sum(1 for e in logs if site.is_restock_event(e) and start < dt.datetime.fromisoformat(e["at"]) <= end)
        self.assertEqual(self.g["week"], n)
        self.assertIn(f"we logged {n:,} restocks", self.text)
        self.assertEqual(sum(x["week"] for x in self.g["sections"]), self.g["week"])
        self.assertEqual(sum(x["week"] for x in self.g["shops"]), self.g["week"])

    def test_covers_current_shops_and_trackers(self):
        self.assertEqual(site.N_STORES, 34)
        self.assertEqual(len(site.NAV_TRACKERS), 6)
        self.assertEqual(self.g["shops_checked"], 34)
        self.assertEqual(len(self.g["shops"]), 34)
        self.assertEqual([x["key"] for x in self.g["sections"]],
                         ["hobonichi", "dotgrid", "everyday", "fieldnotes", "tomoe", "inks"])
        self.assertIn("34 shops we check", self.text)
        self.assertIn("Tomoe River planners", self.text)
        self.assertIn("guide-meta", self.doc)
        self.assertIn("Published Dec 21, 2026", self.text)
        self.assertEqual(site.RESTOCK_GUIDE_PUBLISHED, "2026-12-21")

    def test_one_signup_form(self):
        self.assertEqual(self.doc.count("kit-signup-form"), 1)

    def test_jetpens_section(self):
        self.assertIn("https://www.jetpens.com/help/FAQ", self.doc)
        self.assertIn("We restock most items about every two to three weeks, but some products can take longer to arrive.", self.text)
        self.assertIn("JetPens is link-only on Stationery Drop Watch", self.text)
        self.assertIn("do not run automated stock checks on JetPens", self.text)

    def test_content_rules(self):
        low = self.text.lower()
        for banned in ("bullet journal", "llc", "designphil", "midori", "traveler", "amazon.", "amzn."):
            self.assertNotIn(banned, low, banned)
        self.assertNotRegex(self.doc, r"\$\s?\d")
        self.assertNotIn("data/stock.json", self.doc)

    def test_title_and_description_fit(self):
        title = html.unescape(re.search(r"<title>(.*?)</title>", self.doc).group(1))
        self.assertLessEqual(len(site.title_core(title)), site.TITLE_LIMIT)
        desc = html.unescape(re.search(r'<meta name="description" content="(.*?)">', self.doc).group(1))
        self.assertLessEqual(len(desc), site.DESC_LIMIT)

    def test_links_resolve_inside_the_site(self):
        for href in set(re.findall(r'href="(/[^"#?]*)', self.doc)):
            if href.startswith("/api/"):
                continue
            target = ROOT / "site" / href.lstrip("/")
            with self.subTest(href=href):
                self.assertTrue(target.exists() or (target / "index.html").exists(), href)

    def test_freshness_check_flags_old_jetpens_read(self):
        read_on = fresh.restock_guide_jetpens_read_on()
        self.assertEqual(read_on, dt.date.fromisoformat(site.RESTOCK_GUIDE_JETPENS_READ))
        fresh_day = read_on + dt.timedelta(days=fresh.JETPENS_MAX_AGE_DAYS)
        self.assertFalse(any("Restock-frequency" in f for f in fresh.check_restock_guide(fresh_day)))
        stale = fresh.check_restock_guide(fresh_day + dt.timedelta(days=1))
        self.assertTrue(any("JetPens FAQ facts were last read" in f for f in stale), stale)


if __name__ == "__main__":
    unittest.main()
