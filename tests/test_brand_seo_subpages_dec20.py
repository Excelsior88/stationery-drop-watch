"""Dec 20, 2026: dedicated brand restock pages under the everyday notebooks and limited-inks hubs.

Each high-volume brand gets its own page, modeled on /everyday-notebooks/leuchtturm1917/.
Tomoe River, Nakabayashi Yu-Sari and Sakae Iroful stay inline on the everyday hub.
"""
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
BASE = "https://stationerydropwatch.com/"

EVERYDAY_NEW = (
    ("hobonichi", "hobonichi", "Hobonichi"),
    ("rhodia", "rhodia", "Rhodia"),
    ("mnemosyne", "maruman-mnemosyne", "Maruman Mnemosyne"),
    ("stalogy", "stalogy", "Stalogy"),
    ("archerandolive", "archer-and-olive", "Archer and Olive"),
    ("sterling-ink", "sterling-ink", "Sterling Ink"),
    ("aura-estelle", "aura-estelle", "Aura Estelle"),
    ("wonderland-222", "wonderland-222", "Wonderland 222"),
    ("life", "life", "LIFE"),
)
INK_NEW = (
    ("ferris-wheel-press", "ferris-wheel-press", "Ferris Wheel Press"),
    ("diamine", "diamine", "Diamine"),
    # Dec 21, 2026: the Jacques Herbin brand page was removed with its permanent 1670/1798/350th lines; it now redirects to the ink hub.
    ("sailor", "sailor", "Sailor"),
    ("wearingeul", "wearingeul", "Wearingeul"),
    ("robert-oster", "robert-oster", "Robert Oster"),
)
INLINE_EVERYDAY = ("tomoe-river", "yusari", "iroful")


def page(rel):
    return (SITE / rel / "index.html").read_text()


def meta(doc):
    title = html.unescape(re.search(r"<title>(.*?)</title>", doc).group(1))
    desc = html.unescape(re.search(r'<meta name="description" content="(.*?)">', doc).group(1))
    canon = re.search(r'<link rel="canonical" href="([^"]+)"', doc).group(1)
    return title, desc, canon


class BrandSeoSubpageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sitemap = (SITE / "sitemap.xml").read_text()
        cls.llms = (SITE / "llms.txt").read_text()
        cls.everyday_hub = page("everyday-notebooks")
        cls.ink_hub = page("limited-edition-fountain-pen-ink")

    def test_twelve_new_pages_exist_with_canonical_title_and_one_signup(self):
        seen_titles, seen_descs = set(), set()
        for hub, rows in (("everyday-notebooks", EVERYDAY_NEW), ("limited-edition-fountain-pen-ink", INK_NEW)):
            for _bid, slug, name in rows:
                rel = f"{hub}/{slug}"
                path = SITE / rel / "index.html"
                self.assertTrue(path.is_file(), rel)
                doc = path.read_text()
                title, desc, canon = meta(doc)
                self.assertEqual(canon, BASE + rel + "/")
                self.assertTrue(title.endswith(" · Drop Watch"), title)
                self.assertIn(name, title)
                self.assertLessEqual(len(site.title_core(title)), site.TITLE_LIMIT, title)
                self.assertGreaterEqual(len(desc), 110, (rel, desc))
                self.assertLessEqual(len(desc), 155, (rel, desc))
                self.assertTrue(desc.endswith("."), desc)
                self.assertNotIn(title, seen_titles)
                self.assertNotIn(desc, seen_descs)
                seen_titles.add(title)
                seen_descs.add(desc)
                self.assertIn(f"<h1>", doc)
                self.assertIn(name, html.unescape(re.search(r"<h1>(.*?)</h1>", doc).group(1)))
                self.assertIn('aria-label="Breadcrumb"', doc)
                self.assertIn('href="/">Home</a>', doc)
                self.assertIn(f'href="/{hub}/"', doc)
                self.assertEqual(doc.count("kit-signup-form"), 1, rel)
                self.assertIn('id="email-top"', doc)
                self.assertNotIn('id="email-bottom"', doc)
                self.assertIn('aria-label="Filters"', doc)
                self.assertIn("dateModified", doc)
                self.assertIn('"@type": "CollectionPage"', doc)
                self.assertNotRegex(doc.lower(), r"bullet journal")
                self.assertIn(BASE + rel + "/", self.sitemap)
                self.assertIn(BASE + rel + "/", self.llms)

    def test_hubs_link_each_brand_page_with_live_counts_and_keep_small_brands_inline(self):
        for _bid, slug, name in (("leuchtturm1917", "leuchtturm1917", "Leuchtturm1917"),) + EVERYDAY_NEW:
            self.assertIn(f'href="/everyday-notebooks/{slug}/"', self.everyday_hub, slug)
            self.assertIn(f"{name} restock tracker", self.everyday_hub)
        for brand in INLINE_EVERYDAY:
            self.assertIn(f'id="brand-{brand}"', self.everyday_hub)
            self.assertNotIn(f"/everyday-notebooks/{brand}/", self.everyday_hub)
            self.assertFalse((SITE / "everyday-notebooks" / brand / "index.html").exists(), brand)
        self.assertIn('id="tomoe-a5-plain"', self.everyday_hub)
        self.assertRegex(self.everyday_hub, r'id="tomoe-a5-plain"[\s\S]*?<table class="stock">')
        for _bid, slug, name in INK_NEW:
            self.assertIn(f'href="/limited-edition-fountain-pen-ink/{slug}/"', self.ink_hub, slug)
            self.assertIn(f"{name} restock tracker", self.ink_hub)
        self.assertIn('class="compare group-sec ink-card"', self.ink_hub)
        self.assertNotIn('<table class="stock">', self.ink_hub.split('id="tracker"', 1)[1].split("How we pick shops", 1)[0])

    def test_brand_pages_keep_full_tables_and_partner_shop_order(self):
        samples = [
            ("everyday-notebooks/rhodia", "rhodia-webbie-a5-lined"),
            ("everyday-notebooks/hobonichi", "hobo-graph-a5"),
            ("limited-edition-fountain-pen-ink/diamine", None),
            ("limited-edition-fountain-pen-ink/ferris-wheel-press", None),
        ]
        for rel, anchor in samples:
            doc = page(rel)
            if rel.startswith("limited-edition-fountain-pen-ink/"):
                brand = next(b for b, slug, _ in INK_NEW if rel.endswith("/" + slug))
                active = {r["ink_id"] for r in site.INK_ROWS if r["brand"] == brand} - site.INK_RETIRED.keys()
                self.assertTrue(active)
                for ink_id in active:
                    marker = f'id="ink-{ink_id}"'
                    self.assertIn(marker, doc, rel)
                    card = doc.split(marker, 1)[1].split("</section>", 1)[0]
                    # Color matrices are the only tables left when the calendar retires.
                    css = "stock ink-colors" if site.INKS[ink_id].get("display") == "colors" else "stock"
                    self.assertIn(f'<table class="{css}">', card, ink_id)
                    self.assertIn("<tr ", card, ink_id)
            else:
                self.assertIn('<table class="stock">', doc, rel)
                self.assertGreater(doc.count("<tr "), 5, rel)
                self.assertIn(f'id="{anchor}"', doc, rel)
            select = doc.split('data-filter="store"', 1)[1].split("</select>", 1)[0]
            opts = re.findall(r'<option value="([^"]*)"', select)
            if "bosc" in opts and "laywines" in opts:
                self.assertEqual(opts[1:3], ["bosc", "laywines"], rel)
            elif "bosc" in opts:
                self.assertEqual(opts[1], "bosc", rel)
            elif "laywines" in opts:
                self.assertEqual(opts[1], "laywines", rel)
            for body in re.findall(r"<tbody>(.*?)</tbody>", doc, re.S):
                ins = re.findall(r'<tr data-store="([^"]+)" data-status="in_stock"', body)
                if "bosc" in ins:
                    self.assertEqual(ins[0], "bosc", rel)
                if "bosc" in ins and "laywines" in ins:
                    self.assertLess(ins.index("bosc"), ins.index("laywines"), rel)

    def test_sibling_links_and_homepage_title_stay_put(self):
        rhodia = page("everyday-notebooks/rhodia")
        self.assertIn('href="/everyday-notebooks/hobonichi/"', rhodia)
        self.assertIn('href="/everyday-notebooks/leuchtturm1917/"', rhodia)
        self.assertNotIn('href="/everyday-notebooks/rhodia/"', rhodia.split("Other brands:", 1)[1].split("</p>", 1)[0])
        diamine = page("limited-edition-fountain-pen-ink/diamine")
        self.assertIn('href="/limited-edition-fountain-pen-ink/sailor/"', diamine)
        # Dec 21, 2026: no Jacques Herbin brand page any more, so no sibling link may point at it.
        self.assertNotIn('href="/limited-edition-fountain-pen-ink/jacques-herbin/"', diamine)
        self.assertIn('href="/limited-edition-fountain-pen-ink/wearingeul/"', diamine)
        home = (SITE / "index.html").read_text()
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", home)

    def test_hubs_are_smaller_than_the_old_full_table_pages(self):
        self.assertLess((SITE / "everyday-notebooks" / "index.html").stat().st_size, 700_000)  # Dec 26, 2026 PR 3: per-listing facets on compact hub cards
        self.assertLess((SITE / "limited-edition-fountain-pen-ink" / "index.html").stat().st_size, 300_000)
        self.assertGreater((SITE / "everyday-notebooks" / "leuchtturm1917" / "index.html").stat().st_size, 100_000)


if __name__ == "__main__":
    unittest.main()
