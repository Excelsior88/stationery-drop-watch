"""Dec 20, 2026 site audit: partner order, titles, schema, filters, links, inks, Print Drop."""
import html
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SITE = ROOT / "site"
SHOP_PAGES = (
    "/shop/5-minute-shutdown/",
    "/shop/dump-first-sort-later/",
    "/shop/habit-and-mood-tracker-journal/",
    "/shop/raised-bed-garden-planner/",
    "/shop/reading-journal/",
    "/shop/teachers-pay-teachers/",
)
HUBS = (
    "hobonichi-restock-tracker/",
    "dot-grid-journal-restock-tracker/",
    "everyday-notebooks/",
    "field-notes-restock-tracker/",
    "tomoe-river-planners/",
    "limited-edition-fountain-pen-ink/",
)


def page(rel):
    return (SITE / rel / "index.html").read_text()


def where_shops(doc):
    block = re.search(r'id="where".*?</section>', doc, re.S)
    if not block:
        return []
    return re.findall(r"<tr><td>(.*?)</td>", block.group(0))


class PartnerWhereTableTests(unittest.TestCase):
    def test_bosc_then_laywines_on_design_tracking_since_tables(self):
        samples = (
            "dot-grid-journal-restock-tracker/leuchtturm1917-hardcover-a5-dotted",
            "dot-grid-journal-restock-tracker/archer-and-olive-apothecary-shelf",
            "hobonichi-techo-2027-covers/white-cat-house",
        )
        for rel in samples:
            shops = [html.unescape(s) for s in where_shops(page(rel))]
            with self.subTest(page=rel, shops=shops[:4]):
                self.assertTrue(shops, rel)
                if "Bosc Paper Supply Co." in shops:
                    self.assertEqual(shops[0], "Bosc Paper Supply Co.")
                    if "Laywine's" in shops:
                        self.assertEqual(shops[1], "Laywine's")
                elif "Laywine's" in shops:
                    self.assertEqual(shops[0], "Laywine's")


class TitleAndCopyTests(unittest.TestCase):
    def test_homepage_title_unchanged(self):
        self.assertEqual(re.search(r"<title>(.*?)</title>", (SITE / "index.html").read_text()).group(1),
                         "Hobonichi, dot grid and ink restock tracker · Drop Watch")

    def test_subpage_titles_use_the_short_suffix(self):
        long = []
        for path in SITE.rglob("index.html"):
            title = re.search(r"<title>(.*?)</title>", path.read_text())
            if not title:
                continue
            text = html.unescape(title.group(1))
            if path == SITE / "index.html":
                continue
            if text.endswith(" · Stationery Drop Watch"):
                long.append(str(path.relative_to(SITE)))
        self.assertEqual(long, [])

    def test_weeks_print_drop_line_says_custom_planner_pages(self):
        doc = page("hobonichi-weeks-2027")
        card = re.search(r'<aside class="card print-drop-compact".*?</aside>', doc, re.S).group(0)
        self.assertIn("<strong>The Print Drop</strong>", card)
        self.assertIn(f'href="{site.PRINT_DROP_URL}" rel="noopener" target="_blank">Make custom planner pages</a>', card)
        self.assertNotIn("Want a free weekly insert?", doc)


class SchemaAndFilterTests(unittest.TestCase):
    def test_tracker_hubs_and_lamy_have_datemodified(self):
        for rel in HUBS + ("lamy-special-edition-release-calendar/",):
            doc = page(rel.rstrip("/"))
            with self.subTest(page=rel):
                self.assertIn('"dateModified":', doc)
                self.assertIn('"@type": "CollectionPage"', doc)

    def test_hobonichi_hub_has_itemlist(self):
        doc = page("hobonichi-restock-tracker")
        self.assertIn('"@type": "ItemList"', doc)
        self.assertIn("Hobonichi Techo 2027 restock tracker: listings we track", doc)

    def test_lamy_shows_updated_date(self):
        doc = page("lamy-special-edition-release-calendar")
        self.assertRegex(doc, r"Updated [A-Z][a-z]{2} \d{1,2}, 2026")

    def test_ink_page_has_the_standard_filters_bar(self):
        doc = page("limited-edition-fountain-pen-ink")
        self.assertIn('aria-label="Filters"', doc)
        self.assertIn('data-filter="store"', doc)
        self.assertIn('data-filter="country"', doc)
        self.assertIn('data-filter="status"', doc)
        self.assertIn("Nothing on this page matches those filters.", doc)


class LinkAndInkTests(unittest.TestCase):
    def test_shop_detail_pages_have_more_than_one_inbound_html_link(self):
        inbound = {path: [] for path in SHOP_PAGES + ("/travelers-company-limited-edition/",)}
        for path in SITE.rglob("*.html"):
            rel = "/" + str(path.relative_to(SITE)).replace("index.html", "")
            doc = path.read_text()
            if 'http-equiv="refresh"' in doc:
                continue
            hrefs = re.findall(r'href="([^"]+)"', doc)
            for target in inbound:
                if rel.rstrip("/") == target.rstrip("/"):
                    continue
                if any(target.rstrip("/") in href for href in hrefs):
                    inbound[target].append(rel)
        for target, pages in inbound.items():
            with self.subTest(target=target, pages=pages):
                self.assertGreaterEqual(len(pages), 2, target)

    def test_travelers_notice_links_stay_informational(self):
        terms = site.build_terms()
        self.assertIn('href="/travelers-company-limited-edition/"', terms)
        self.assertIn("notice page", terms)
        self.assertNotIn("recommend", terms.lower().split('href="/travelers-company-limited-edition/"', 1)[1][:180])
        trans = page("transparency")
        self.assertIn('href="/travelers-company-limited-edition/">a notice page</a>', trans)
        self.assertEqual(trans.count('href="/travelers-company-limited-edition/"'), 2)
        self.assertNotIn("recommend", trans.lower().split('href="/travelers-company-limited-edition/"', 1)[1][:180])

    def test_llms_lists_wave1_ink_brands_and_hunter(self):
        txt = (SITE / "llms.txt").read_text()
        built = site.build_llms_txt()
        self.assertEqual(txt, built)
        for name in ("Ferris Wheel Press", "Wearingeul", "Hunter Paper Co"):
            self.assertIn(name, txt)

    def test_dead_pen_show_inks_are_gone(self):
        ids = {i["id"] for i in json.loads((ROOT / "inks.json").read_text())["inks"]}
        self.assertNotIn("sailor-pen-show-2025", ids)
        self.assertNotIn("sailor-pen-show-2026", ids)
        doc = page("limited-edition-fountain-pen-ink")
        self.assertNotIn("sailor-bottled-ink-2025-pen-show", doc)
        self.assertNotIn("sailor-bottled-ink-2026-pen-show", doc)


class EverydayWeightTests(unittest.TestCase):
    def test_everyday_keeps_brand_accordions_and_listings(self):
        doc = page("everyday-notebooks")
        self.assertIn('details class="fam-block brand-accordion"', doc)
        self.assertIn('id="brand-leuchtturm1917"', doc)
        self.assertIn('aria-label="Filters"', doc)
        self.assertIn("/everyday-notebooks/leuchtturm1917/", doc)
        self.assertIn("Hardcover Medium (A5) ruled notebook", doc)
        self.assertIn('data-stores="', doc)
        lt = page("everyday-notebooks/leuchtturm1917")
        self.assertGreater(lt.count("<tr "), 100)
        self.assertIn('aria-label="Filters"', lt)
        self.assertTrue('href="/#alerts"' in lt or 'id="alerts"' in lt)


if __name__ == "__main__":
    unittest.main()
