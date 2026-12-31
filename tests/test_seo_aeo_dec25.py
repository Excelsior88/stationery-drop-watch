"""Dec 25, 2026 SEO + AEO: dateModified on every sitemap page, llms.txt coverage, shorter titles."""
import html
import json
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SITE = ROOT / "site"
TITLE_RE = re.compile(r"<title>(.*?)</title>")
LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HOME_TITLE = "Hobonichi, dot grid and ink restock tracker · Drop Watch"
DATE_TYPES = {"WebPage", "AboutPage", "CollectionPage", "Article", "Book", "ItemList", "WebSite"}

POLISHED = {
    "hobonichi-weeks-2027/starlight/": "Starlight",
    "hobonichi-weeks-mega-2027/candy-dream/": "Candy Dream",
    "hobonichi-weeks-2027/paper-series-jade/": "Frosty Jade",
    "hobonichi-weeks-2027/shirt-fabric-graph-plaid/": "Graph Plaid",
    "hobonichi-weeks-2027/nothing-to-hide-yellow/": "Nothing to Hide",
    "hobonichi-weeks-2027/bow-tie-sheep-sheep-sheep/": "Sheep Sheep Sheep",
    "hobonichi-techo-2027-covers/akiko-miyakoshi-airport-a6/": "Airport at Night",
    "hobonichi-techo-2027-covers/va-strawberry-thief-a6/": "Strawberry Thief",
    "hobonichi-techo-2027-covers/yoshie-watanabe-petit-bloom-a6/": "Petit Bloom",
    "hobonichi-techo-2027-covers/colors-bordeaux-terracotta-a6/": "Bordeaux Terracotta",
    "hobonichi-techo-2027-covers/akiko-miyakoshi-airport-a5/": "Airport at Night",
    "hobonichi-techo-2027-covers/moomin-my-yard-pink-gray-a5/": "My Yard",
    "hobonichi-weeks-2027/tragen-bitter-plaid-cover/": "Bitter Plaid",
    "hobonichi-weeks-2027/mina-perhonen-felice-blue-weeks-cover/": "felice",
    "dot-grid-journal-restock-tracker/leuchtturm1917-120g-a5-dotted/": "120G",
    "dot-grid-journal-restock-tracker/leuchtturm1917-edition-2/": "Edition 2",
    "dot-grid-journal-restock-tracker/scribbles-that-matter-pro/": "Pro",
    "where-to-buy-hobonichi-2027/": "Where to buy Hobonichi",
    "hobonichi-january-start-vs-april-start/": "January-start vs April-start",
    "hobonichi-japanese-edition-for-english-speakers/": "April-start",
}


def sitemap_paths():
    locs = re.findall(r"<loc>(.*?)</loc>", (SITE / "sitemap.xml").read_text())
    paths = []
    for loc in locs:
        path = urlparse(loc).path
        paths.append("/" if path == "/" else path)
    return paths


def page_file(path):
    if path == "/":
        return SITE / "index.html"
    if path == "/terms/":
        return SITE / "terms" / "index.html"
    return SITE / path.strip("/") / "index.html"


def jsonld_blocks(doc):
    blocks = []
    for raw in LD_RE.findall(doc):
        blocks.append(json.loads(html.unescape(raw.replace("<\\/", "</"))))
    return blocks


class DateModifiedTests(unittest.TestCase):
    def test_every_sitemap_page_has_parseable_jsonld_with_datemodified(self):
        missing_file = []
        missing_date = []
        bad = []
        productish = []
        check_day = site.live_check_day()
        for path in sitemap_paths():
            target = page_file(path)
            if path == "/terms/" and not target.is_file():
                continue  # terms is generated with private DMCA values and is not in the repo
            if not target.is_file():
                missing_file.append(path)
                continue
            doc = target.read_text(encoding="utf-8")
            try:
                blocks = jsonld_blocks(doc)
            except json.JSONDecodeError as exc:
                bad.append((path, str(exc)))
                continue
            self.assertTrue(blocks, path)
            dated = [b for b in blocks if b.get("dateModified")]
            if not dated:
                missing_date.append(path)
                continue
            for block in dated:
                self.assertRegex(block["dateModified"], ISO_DAY, path)
                self.assertIn(block.get("@type"), DATE_TYPES, path)
            types = {b.get("@type") for b in blocks}
            if types & {"Product", "Offer"}:
                productish.append(path)
            fname = "index.html" if path == "/" else path.lstrip("/")
            if site.live_stock_page(fname):
                self.assertTrue(any(b.get("dateModified") == check_day for b in dated), (path, dated, check_day))
        self.assertEqual(missing_file, [])
        self.assertEqual(bad, [])
        self.assertEqual(missing_date, [])
        self.assertEqual(productish, [])

    def test_homepage_about_and_a_product_page_gained_datemodified(self):
        home = jsonld_blocks((SITE / "index.html").read_text())
        about = jsonld_blocks((SITE / "about" / "index.html").read_text())
        star = jsonld_blocks((SITE / "hobonichi-weeks-2027" / "starlight" / "index.html").read_text())
        self.assertTrue(any(b.get("@type") == "WebSite" and b.get("dateModified") == site.live_check_day() for b in home))
        self.assertTrue(any(b.get("dateModified") for b in about))
        self.assertTrue(any(b.get("dateModified") == site.live_check_day() for b in star))
        about_page = next(b for b in about if b.get("@type") in ("AboutPage", "WebPage", "Organization"))
        self.assertTrue(about_page.get("dateModified") or any(b.get("@type") == "AboutPage" for b in about))


class LlmsTxtTests(unittest.TestCase):
    def test_llms_lists_lamy_starlight_products_and_citation_rules(self):
        txt = (SITE / "llms.txt").read_text(encoding="utf-8")
        self.assertEqual(txt, site.build_llms_txt())
        self.assertIn("## How to cite our stock data", txt)
        self.assertIn("about every 30 minutes", txt)
        self.assertIn("authorized retailers", txt)
        self.assertIn("independent restock tracker", txt)
        self.assertIn("We don't resell the brands we track", txt)
        self.assertIn("We do sell our own planners, journals and printables", txt)
        self.assertIn(site.url_for("lamy-special-edition-release-calendar/"), txt)
        self.assertIn(site.url_for("hobonichi-weeks-2027/starlight/"), txt)
        for d in site.DESIGNS:
            if site.design_is_link_only(d):
                continue
            self.assertIn(site.url_for(site.design_fname(d)), txt, site.design_fname(d))
        low = txt.lower()
        for banned in ("designphil", "midori", "traveler", "bullet journal"):
            self.assertNotIn(banned, low)

    def test_every_llms_site_url_exists_in_the_built_site(self):
        txt = (SITE / "llms.txt").read_text(encoding="utf-8")
        missing = []
        for url in re.findall(r"\((https://stationerydropwatch.com[^)]+)\)", txt):
            path = urlparse(url.split("#")[0]).path
            if path in ("/", ""):
                target = SITE / "index.html"
            elif path in {"/" + site.availability_path(slug) for slug, _ in site.NAV_TRACKERS}:
                target = SITE / path.lstrip("/")
            elif path == "/terms/":
                continue
            else:
                target = SITE / path.strip("/") / "index.html"
            if not target.is_file():
                missing.append(url)
        self.assertEqual(missing, [])


class TitlePolishTests(unittest.TestCase):
    def test_homepage_title_is_unchanged(self):
        title = html.unescape(TITLE_RE.search((SITE / "index.html").read_text()).group(1))
        self.assertEqual(title, HOME_TITLE)
        self.assertEqual(html.unescape(TITLE_RE.search(site.build_index()).group(1)), HOME_TITLE)

    def test_non_homepage_titles_stay_at_or_under_65_and_polished_ones_are_about_62(self):
        long = []
        titles = []
        for path in sitemap_paths():
            target = page_file(path)
            if path == "/terms/" and not target.is_file():
                continue
            title = html.unescape(TITLE_RE.search(target.read_text()).group(1))
            titles.append(title)
            if path != "/" and len(title) > 65:
                long.append((path, len(title), title))
            if path != "/":
                self.assertTrue(title.endswith(" · Drop Watch") or "Drop Watch" in title, title)
                self.assertNotIn("| SDW", title)
        self.assertEqual(long, [])
        self.assertEqual(len(titles), len(set(titles)))
        for rel, needle in POLISHED.items():
            title = html.unescape(TITLE_RE.search((SITE / rel / "index.html").read_text()).group(1))
            with self.subTest(page=rel, title=title):
                self.assertLessEqual(len(title), 62, title)
                self.assertGreaterEqual(len(title), 45, title)
                self.assertIn(needle, title)
                if rel.startswith(("hobonichi-weeks", "hobonichi-techo-2027-covers", "dot-grid-")):
                    self.assertIn("restock", title)
                    if rel.startswith("hobonichi-"):
                        self.assertIn("2027", title)

    def test_report_issue_uses_the_site_suffix(self):
        title = html.unescape(TITLE_RE.search((SITE / "reports" / "2026-11" / "index.html").read_text()).group(1))
        self.assertEqual(title, "November 2026 Restock Report: Sellout Speed · Drop Watch")
        self.assertNotIn("| SDW", title)


if __name__ == "__main__":
    unittest.main()
