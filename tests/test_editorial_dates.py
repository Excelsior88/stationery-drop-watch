"""Editorial lastmod, JSON-LD dateModified, and visible updated dates stay on the same day."""
import html
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SITE = ROOT / "site"
LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
UPDATED_RE = re.compile(r"updated ([A-Z][a-z]{2} \d{1,2}, \d{4})")
MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def iso_from_visible(label):
    mon, day, year = label.replace(",", "").split()
    return f"{year}-{MONTHS[mon]:02d}-{int(day):02d}"


def jsonld_modified(doc):
    days = []
    for raw in LD_RE.findall(doc):
        obj = json.loads(html.unescape(raw.replace("<\\/", "</")))
        if obj.get("dateModified"):
            days.append(obj["dateModified"])
    return days


def sitemap_day(path):
    loc = "https://stationerydropwatch.com/" if path == "/" else f"https://stationerydropwatch.com{path}"
    m = re.search(rf"<loc>{re.escape(loc)}</loc><lastmod>([^<]+)</lastmod>", site.build_sitemap())
    return m.group(1)[:10] if m else None


class EditorialDateTests(unittest.TestCase):
    def test_calendar_and_transparency_dates_match(self):
        cal = site.build_hobonichi()
        trans = site.build_transparency()
        cal_day = site.guide_modified(site.build_hobonichi)
        self.assertEqual(cal_day, "2026-12-31")
        self.assertIn("updated Dec 31, 2026", cal)
        self.assertIn(f'"dateModified": "{cal_day}"', cal)
        self.assertEqual(sitemap_day("/hobonichi-2027/"), cal_day)

        self.assertEqual(site.TRANSPARENCY_LASTMOD, "2026-12-25")
        self.assertEqual(site.STATIC_LASTMOD["transparency/"], "2026-12-25")
        self.assertIn("updated Dec 25, 2026", trans)
        self.assertIn('"dateModified": "2026-12-25"', trans)
        self.assertEqual(sitemap_day("/transparency/"), "2026-12-25")

    def test_static_pages_with_an_updated_line_match_lastmod_and_datemodified(self):
        pages = {
            "/privacy/": site.build_privacy(),
            "/terms/": site.build_terms(),
            "/transparency/": site.build_transparency(),
            "/for-shops/": site.build_for_shops()[1],
            "/hobonichi-2027/": site.build_hobonichi(),
        }
        for path, doc in pages.items():
            visible = UPDATED_RE.search(doc)
            self.assertIsNotNone(visible, path)
            day = iso_from_visible(visible.group(1))
            with self.subTest(page=path, day=day):
                self.assertEqual(sitemap_day(path), day)
                self.assertIn(day, jsonld_modified(doc))

    def test_checked_in_calendar_and_transparency_match_the_build(self):
        cal = (SITE / "hobonichi-2027" / "index.html").read_text()
        trans = (SITE / "transparency" / "index.html").read_text()
        sitemap = (SITE / "sitemap.xml").read_text()
        self.assertIn("updated Dec 31, 2026", cal)
        self.assertIn('"dateModified": "2026-12-31"', cal)
        self.assertIn("<loc>https://stationerydropwatch.com/hobonichi-2027/</loc><lastmod>2026-12-31T00:00:00+00:00</lastmod>", sitemap)
        self.assertIn("updated Dec 25, 2026", trans)
        self.assertIn('"dateModified": "2026-12-25"', trans)
        self.assertIn("<loc>https://stationerydropwatch.com/transparency/</loc><lastmod>2026-12-25T00:00:00+00:00</lastmod>", sitemap)
        self.assertEqual(trans.count('href="/travelers-company-limited-edition/">a notice page</a>'), 2)


if __name__ == "__main__":
    unittest.main()
