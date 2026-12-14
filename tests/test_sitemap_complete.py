"""The sitemap lists every public indexable page and nothing else (Dec 14, 2026).

The sitemap in scripts/build_site.py is a hand-kept list, so a new tracker or guide could ship
without its sitemap entry. This walks every built page instead of naming pages one by one:
a page with a self canonical and no noindex or meta refresh must be in the sitemap, and every
sitemap URL must be such a page, in the canonical https, no-www, trailing-slash form.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SITE = ROOT / "site"
BASE = "https://stationerydropwatch.com/"
# Built only in GitHub Actions from private secrets (see .gitignore), so it is not in the checked-in tree.
GENERATED_IN_ACTIONS = {BASE + "terms/"}


def built_pages():
    """{url: html} for every page in the checked-in site/ tree, keyed by the URL it is served at."""
    out = {}
    for p in SITE.rglob("index.html"):
        rel = str(p.parent.relative_to(SITE))
        out[BASE if rel == "." else BASE + rel + "/"] = p.read_text(errors="ignore")
    return out


def indexable(doc):
    return not re.search(r'<meta name="robots" content="[^"]*noindex', doc) and 'http-equiv="refresh"' not in doc


class SitemapCompleteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.locs = re.findall(r"<loc>([^<]+)</loc>", site.build_sitemap())
        cls.pages = built_pages()

    def test_no_duplicate_urls(self):
        self.assertEqual(len(self.locs), len(set(self.locs)))

    def test_every_indexable_page_is_listed(self):
        listed = set(self.locs)
        missing = sorted(u for u, doc in self.pages.items() if indexable(doc) and u not in listed)
        self.assertEqual(missing, [], "indexable pages missing from the sitemap")

    def test_every_listed_url_is_a_built_indexable_page_with_a_self_canonical(self):
        for loc in self.locs:
            self.assertTrue(loc.startswith(BASE) and loc.endswith("/"), loc)
            if loc in GENERATED_IN_ACTIONS:
                continue
            self.assertIn(loc, self.pages, "sitemap URL has no built page")
            doc = self.pages[loc]
            self.assertTrue(indexable(doc), loc + " is noindex or a redirect stub")
            canon = re.search(r'<link rel="canonical" href="([^"]+)"', doc)
            self.assertIsNotNone(canon, loc)
            self.assertEqual(canon.group(1), loc)

    def test_no_listed_url_is_a_redirect_source(self):
        sources = set()
        for line in (ROOT / "cloudflare/_redirects").read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                sources.add(line.split()[0])
        for loc in self.locs:
            path = "/" + loc[len(BASE):]
            self.assertNotIn(path, sources, loc)  # slashless-to-slash rules point at the listed URL, so only the exact form counts

    def test_checked_in_sitemap_matches_the_build(self):
        committed = re.findall(r"<loc>([^<]+)</loc>", (SITE / "sitemap.xml").read_text())
        self.assertEqual(sorted(committed), sorted(self.locs))


if __name__ == "__main__":
    unittest.main()
