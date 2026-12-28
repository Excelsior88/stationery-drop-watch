"""Document titles, meta descriptions, sitemap lastmod, favicon and the /404 status rule.

Visible copy, stock rows and JSON-LD FAQ answers are not rewritten here. Titles and
descriptions are checked from the same builders the site rebuild uses, so a later
checker run cannot grow them back past the limits.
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

TITLE_RE = re.compile(r"<title>(.*?)</title>")
DESC_RE = re.compile(r'<meta name="description" content="(.*?)">')
OG_DESC_RE = re.compile(r'<meta property="og:description" content="(.*?)">')
TW_DESC_RE = re.compile(r'<meta name="twitter:description" content="(.*?)">')
LASTMOD_RE = re.compile(r"<lastmod>(.*?)</lastmod>")
W3C = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00")


def pages():
    found = [
        ("index.html", site.build_index()),
        (site.HOBO_TRACKER, site.build_hobo_tracker()),
        ("hobonichi-2027/", site.build_hobonichi()),
        ("about/", site.build_about()),
        ("privacy/", site.build_privacy()),
        ("404.html", site.build_404()),
    ]
    found.extend(site.build_group(g) for g in site.GROUPS)
    found.extend(site.build_design(d) for d in site.DESIGNS)
    for build in (site.build_where_to_buy, site.build_vs, site.build_january_april, site.build_japanese_edition, site.build_dotgrid_guide,
                  site.build_guides_index, site.build_shop, site.build_follow,
                  site.build_contact):
        found.append(build())
    return found


class SeoHeadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = pages()

    def test_titles_are_unique_and_about_sixty_characters(self):
        titles = []
        for path, doc in self.docs:
            title = html.unescape(TITLE_RE.search(doc).group(1))
            self.assertLessEqual(len(site.title_core(title)), 60, path)  # key phrase; every page but the home also carries the long brand suffix
            if path != "index.html":
                self.assertLessEqual(len(title), site.TITLE_FULL_LIMIT, path)
            self.assertGreaterEqual(len(title), 15, path)
            self.assertNotIn("hourly", title.lower(), path)
            titles.append(title)
        self.assertEqual(len(titles), len(set(titles)))
        self.assertEqual(len(titles), 95)  # Dec 26, 2026: +1 Indie Tomoe River planners tracker. Dec 21: +1 A5 cover Yoshie Watanabe: Petit Bloom; (Dec 12: +1 Field Notes tracker) (Dec 12: +1 Everyday notebooks tracker) (Dec 10: +1 Japanese-edition Hobonichi guide) (Dec 7: +2 Weeks design pages, Snufkin and Mega Poppy Red) (Nov 27: -8 design pages folded into their parent) (Nov 22: -2 retired Archer and Olive design pages) (Nov 22: +24 cover design pages) 82, minus 12 Traveler's/MIDORI pages removed Nov 19, 2026, plus 3 Weeks design pages

    def test_descriptions_match_social_tags_and_stay_under_155(self):
        descs = []
        for path, doc in self.docs:
            desc = html.unescape(DESC_RE.search(doc).group(1))
            og = html.unescape(OG_DESC_RE.search(doc).group(1))
            tw = html.unescape(TW_DESC_RE.search(doc).group(1))
            self.assertEqual(desc, og, path)
            self.assertEqual(desc, tw, path)
            self.assertLessEqual(len(desc), 155, path)
            # Weeks and Weeks Mega design descriptions use one Hobonichi + 2027 sentence.
            # Sea Glass, Starlight and the V&A series land just under 110 characters with a live shop count.
            weeks_design = (path.startswith(("hobonichi-weeks-2027/", "hobonichi-weeks-mega-2027/"))
                            and path.strip("/").count("/") >= 1)
            self.assertGreaterEqual(len(desc), 100 if weeks_design else 110, (path, desc))
            self.assertTrue(desc.endswith("."), path)
            self.assertNotIn("hourly", desc.lower(), path)
            descs.append(desc)
        self.assertEqual(len(descs), len(set(descs)))

    def test_header_marks_one_section_and_the_size_guide_marks_guides(self):
        for path, doc in self.docs:
            bar = re.search(r'<nav class="site-nav site-nav-bar" aria-label="Main">(.*?)</nav>', doc)
            self.assertIsNotNone(bar, path)
            current = re.findall(r'href="([^"]+)"[^>]*aria-current=page', bar.group(1))
            self.assertLessEqual(len(current), 1, (path, current))
            if path in ("hobonichi-techo-vs-cousin-vs-weeks/", "hobonichi-january-start-vs-april-start/"):
                self.assertEqual(current, ["/guides/"])
            elif path.startswith(("hobonichi-techo-", "hobonichi-weeks-")):
                self.assertEqual(current, ["/" + site.HOBO_TRACKER])

    def test_faq_answers_still_name_the_thirty_minute_check(self):
        doc = dict(self.docs)["hobonichi-weeks-2027/midnight-blue/"]
        self.assertIn("checked about every 30 minutes", doc)
        self.assertNotIn("How often do you check?", doc)
        meta = html.unescape(DESC_RE.search(doc).group(1))
        self.assertNotIn("30 minutes", meta)
        self.assertIn("Hobonichi Weeks 2027 Midnight Blue restock tracker", doc)

    def test_canonicals_og_images_and_404_noindex_stay(self):
        home = dict(self.docs)["index.html"]
        self.assertIn('<link rel="canonical" href="https://stationerydropwatch.com/">', home)
        self.assertIn("https://stationerydropwatch.com/assets/brand/og-image.png", home)
        self.assertIn('<link rel="icon" href="/favicon.ico"', home)
        missing = dict(self.docs)["404.html"]
        self.assertIn('<meta name="robots" content="noindex">', missing)
        self.assertNotIn('rel="canonical"', missing)
        dot = dict(self.docs)["dot-grid-journal-restock-tracker/"]
        self.assertIn("og-dotgrid.png", dot)
        for path, doc in self.docs:
            for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc):
                json.loads(block)

    def test_sold_out_description_is_a_finished_sentence(self):
        doc = site.build_sold_out()[1]
        desc = html.unescape(DESC_RE.search(doc).group(1))
        og = html.unescape(re.search(r'property="og:description" content="([^"]*)"', doc).group(1))
        tw = html.unescape(re.search(r'name="twitter:description" content="([^"]*)"', doc).group(1))
        self.assertEqual(desc, og)
        self.assertEqual(desc, tw)
        self.assertLessEqual(len(desc), 155)
        self.assertTrue(desc.endswith("."))
        self.assertIn("restock page", desc)
        self.assertNotIn("item's.", desc)

    def test_guide_article_dates_come_from_the_first_publish(self):
        where = site.build_where_to_buy()[1]
        vs = site.build_vs()[1]
        for doc, modified in ((where, site.guide_modified(site.build_where_to_buy)), (vs, site.guide_modified(site.build_vs))):  # vs guide: the visible "updated" day
            art = next(json.loads(html.unescape(b.replace("<\\/", "</")))
                       for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc)
                       if '"Article"' in b)
            self.assertEqual(art["datePublished"], "2026-10-29")
            if doc is where:  # later of the template date and the stock check, so it does not lag the page's last check
                recorded = json.loads((ROOT / "data/guide_dates.json").read_text())["build_where_to_buy"]["date"]
                check = site.iso_date_detroit(site.stock["run_finished"])
                self.assertEqual(art["dateModified"], max(recorded, check))
            else:
                self.assertEqual(art["dateModified"], modified)
        dot = site.build_group(next(g for g in site.GROUPS if g["slug"] == "dot-grid-journal-restock-tracker"), {})[1]
        self.assertIn('href="/hobonichi-restock-tracker/">Hobonichi tracker</a>', dot)

    def test_sitemap_lastmod_is_one_w3c_datetime(self):
        mods = LASTMOD_RE.findall(site.build_sitemap())
        self.assertEqual(len(mods), 100 + 1 + 1 + 1 + 1 + 1 - 4 - 8 + (1 if site.INK_LIVE else 0) + (1 if site.LAMY_LIVE else 0) + 2 + 1 + 1 + 1 + 5 + 1 + 12 + 1 - 1 + 2 + 1 + 1 + 3 + 1)  # (Dec 26: +1 after-Christmas restock watch guide) Dec 26, 2026: +3 Sterling Ink, Aura Estelle and Wonderland 222 everyday notebook pages; +1 Indie Tomoe River planners tracker; Dec 23, 2026: +1 ADHD and neurodivergent journals guide; +2 Monthly Restock Report hub and November issue; (Dec 21, 2026: -1 Jacques Herbin limited-ink brand page (permanent lines removed); (Dec 21, 2026: +1 A5 cover Yoshie Watanabe: Petit Bloom; (Dec 20: +12 brand restock pages; +1 Leuchtturm1917 everyday page) (Dec 17: +5 book pages) (Dec 13: +1 Field Notes Quarterly Editions guide) (Dec 12: +1 Field Notes tracker) (Dec 12: +1 Everyday notebooks tracker) (Dec 10: +1 Japanese-edition Hobonichi guide) (Dec 7: +2 Weeks design pages, Snufkin and Mega Poppy Red) (Nov 29: +1 Christmas cutoff guide) (Nov 28: +1 Diamine Inkvent guide) (Nov 27: -8 single-shop design pages folded into their parent) (Nov 27: -4 link-only Notebook Therapy design pages, noindex) (Nov 24: +1 Lamy release calendar) (Nov 24: +1 For shops page) (Nov 23: +1 Teachers Pay Teachers page) (Nov 23: +1 Transparency page) (Nov 23: +1 Terms of Use page) (Nov 22: -2 retired Archer and Olive design pages) (Nov 22: +24 cover design pages) (Nov 22: the MIDORI notice now 301s to the Traveler notice, so one fewer URL) 82, minus 12 Traveler's/MIDORI pages, plus the 2 takedown notices (Nov 19, 2026), plus the holiday gift guide, plus 3 Weeks design pages (Sheep Sheep Sheep x2, Leather Forest Green), plus the old Archer and Olive URL page, plus the limited ink tracker
        self.assertTrue(all(W3C.fullmatch(m) for m in mods), mods[:3])

    def test_favicon_is_the_existing_mark(self):
        ico = ROOT / "site" / "favicon.ico"
        self.assertTrue(ico.is_file())
        self.assertLess(ico.stat().st_size, 20_000)
        # Bing ignores the SVG and the 16/32 icons, so every real page also
        # declares a larger PNG of the same clipboard mark (owner, Dec 15 2026).
        from PIL import Image
        brand = ROOT / "site" / "assets" / "brand"
        with Image.open(brand / "favicon-96.png") as im:
            self.assertEqual(im.size, (96, 96))
            self.assertEqual(im.mode, "RGBA")
        with Image.open(brand / "favicon-192.png") as im:
            self.assertEqual(im.size, (192, 192))
            self.assertEqual(im.mode, "RGBA")
        src = (ROOT / "scripts" / "build_site.py").read_text()
        self.assertIn('<link rel="icon" href="assets/brand/favicon-96.png" type="image/png" sizes="96x96">', src)
        self.assertIn('<link rel="icon" href="assets/brand/favicon-192.png" type="image/png" sizes="192x192">', src)
        self.assertIn('<link rel="icon" href="assets/brand/favicon.svg" type="image/svg+xml">', src)
        tag192 = '<link rel="icon" href="/assets/brand/favicon-192.png" type="image/png" sizes="192x192">'
        tag96 = '<link rel="icon" href="/assets/brand/favicon-96.png" type="image/png" sizes="96x96">'
        old32 = '<link rel="icon" href="/assets/brand/favicon-32.png" type="image/png" sizes="32x32">'
        for path, doc in self.docs:
            self.assertIn(tag192, doc, path)
            self.assertIn(tag96, doc, path)
            self.assertIn('<link rel="icon" href="/favicon.ico"', doc, path)
        published = 0
        for path in (ROOT / "site").rglob("*.html"):
            text = path.read_text()
            if old32 not in text:
                continue
            published += 1
            self.assertIn(tag192, text, str(path))
            self.assertIn(tag96, text, str(path))
            self.assertIn('<link rel="apple-touch-icon" href="/assets/brand/apple-touch-icon.png" sizes="180x180">', text, str(path))
        self.assertGreater(published, 20)

    def test_shop_sheet_keeps_its_pixels_and_is_smaller(self):
        from PIL import Image
        small = ROOT / "site/assets/shop/soft-days-narrow-inserts-900.webp"
        large = ROOT / "site/assets/shop/soft-days-narrow-inserts-1800.webp"
        with Image.open(small) as im:
            self.assertEqual(im.size, (900, 675))
        with Image.open(large) as im:
            self.assertEqual(im.size, (1800, 1350))
        self.assertLess(small.stat().st_size, 200_000)
        self.assertFalse((ROOT / "site/assets/shop/soft-days-narrow-inserts.png").exists())
        shop = site.build_shop()[1]
        # The 900 file stays the plain src; Cloudflare Images serves the 900w and 1800w candidates from the 1800 file.
        self.assertIn('src="/assets/shop/soft-days-narrow-inserts-900.webp"', shop)
        self.assertIn("soft-days-narrow-inserts-1800.webp 900w", shop)
        self.assertIn("soft-days-narrow-inserts-1800.webp 1800w", shop)

    def test_january_april_guide_publishes_the_approved_wording(self):
        path, doc = site.build_january_april()
        self.assertEqual(path, "hobonichi-january-start-vs-april-start/")
        title = html.unescape(TITLE_RE.search(doc).group(1))
        desc = html.unescape(DESC_RE.search(doc).group(1))
        self.assertLessEqual(len(site.title_core(title)), 60)
        self.assertIn("January-start vs April-start", title)
        self.assertIn("2027 restocks", title)
        self.assertLessEqual(len(desc), 155)
        self.assertGreaterEqual(len(desc), 140)
        self.assertTrue(desc.startswith("Hobonichi's April-start (Spring) techo"))
        self.assertIn("restock", desc.lower())
        self.assertLess(doc.index('id="alerts"'), doc.index("<h2>"))
        self.assertIn("Spring 2027 restock alerts", doc)
        self.assertEqual(doc.count('id="alerts"'), 1)
        ids = re.findall(r'\sid="([^"]+)"', doc)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn('<link rel="canonical" href="https://stationerydropwatch.com/hobonichi-january-start-vs-april-start/">', doc)
        self.assertIn('property="og:title"', doc)
        self.assertIn('name="twitter:image:alt"', doc)
        self.assertIn("<h1>Hobonichi Techo January-start vs April-start</h1>", doc)
        self.assertIn("goes on sale every year on February 1st", doc)
        self.assertIn("9:00 PM Eastern on January 31", doc)
        self.assertIn("February 1, 2027 at 11:00 AM Japan time (January 31, 2027 at 9:00 PM ET)", doc)
        self.assertIn("has not published the Spring 2027 cover and book lineup yet", doc)
        self.assertNotIn("not a separately confirmed Spring 2027 announcement", doc)
        self.assertIn("it may be restocked for the April-start release.", doc)
        self.assertIn("<h2>Questions</h2>", doc)
        self.assertNotIn("<h2>FAQ</h2>", doc)
        self.assertNotIn("Jump to", doc)
        self.assertNotIn("Our planners and journals", doc)
        self.assertNotIn('<details class="faq-item" open', doc)
        questions = re.findall(r'<details class="faq-item"><summary>(.*?)</summary><p>(.*?)</p></details>', doc)
        self.assertEqual(len(questions), 4)
        blocks = [json.loads(html.unescape(b.replace("<\\/", "</")))
                  for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc)]
        art = next(b for b in blocks if b.get("@type") == "Article")
        faq = next(b for b in blocks if b.get("@type") == "FAQPage")
        self.assertEqual(art["datePublished"], "2026-11-12")
        self.assertEqual(art["dateModified"], site.guide_modified(site.build_january_april))  # the visible "updated" day
        visible = [(html.unescape(q), html.unescape(a)) for q, a in questions]
        schema = [(q["name"], q["acceptedAnswer"]["text"]) for q in faq["mainEntity"]]
        self.assertEqual(visible, schema)
        self.assertIn('href="/hobonichi-restock-tracker/">Hobonichi tracker</a>', doc)
        self.assertIn("https://stationerydropwatch.com/hobonichi-january-start-vs-april-start/", site.build_sitemap())
        self.assertIn('href="/hobonichi-january-start-vs-april-start/"', site.build_index())
        self.assertIn('href="/hobonichi-january-start-vs-april-start/"', site.build_guides_index()[1])
        self.assertIn('href="/hobonichi-january-start-vs-april-start/"', site.build_hobo_tracker())


    def test_hamtramck_is_visible_on_about_and_in_organization_jsonld(self):
        about = dict(self.docs)["about/"]
        home = dict(self.docs)["index.html"]
        line = "Stationery Drop Watch is built in Hamtramck, Michigan."
        self.assertIn(line, about)
        self.assertIn("He built the tracker after seeing how frustrating it was for his partner, Arden, to keep up with planner restocks, and now they run it together.", about)
        self.assertNotIn("display:none", about.lower())
        about_blocks = [json.loads(html.unescape(b.replace("<\\/", "</")))
                        for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', about)]
        home_blocks = [json.loads(html.unescape(b.replace("<\\/", "</")))
                       for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', home)]
        about_org = next(b for b in about_blocks if b.get("@type") == "Organization")
        home_org = next(b["publisher"] for b in home_blocks if b.get("@type") == "WebSite")
        expected = {"@type": "PostalAddress", "addressLocality": "Hamtramck",
                    "addressRegion": "MI", "addressCountry": "US"}
        self.assertEqual(about_org["address"], expected)
        self.assertEqual(home_org["address"], expected)
        self.assertNotIn("streetAddress", about_org["address"])
        self.assertNotIn("streetAddress", home_org)
        self.assertEqual(about_org["name"], "Stationery Drop Watch")
        self.assertEqual(about_org["url"], home_org["url"])

class NotFoundStatusTests(unittest.TestCase):
    """Pages serves 404.html with status 404 for unknown paths. /404 matches that file, so it
    would be HTTP 200. Pages _redirects cannot use a 404 status, so site/functions/_middleware.js
    returns 404.html with status 404 for /404, /404/ and /404.html. The page stays noindex.
    """

    def test_redirects_do_not_claim_an_unsupported_404_status(self):
        for line in (ROOT / "cloudflare/_redirects").read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            self.assertFalse(line.endswith(" 404"), line)

    def test_middleware_serves_the_not_found_page_with_status_404(self):
        src = (ROOT / "site/functions/_middleware.js").read_text()
        for path in ("/404", "/404/", "/404.html"):
            self.assertIn(f'"{path}"', src)
        self.assertIn("notFoundPage(context, 404)", src)
        self.assertIn("{ status, headers }", src)
        self.assertIn('pathname = "/404.html"', src)
        self.assertIn("noindex", src)
        page = site.build_404()
        self.assertIn('content="noindex"', page)
        self.assertNotIn('rel="canonical"', page)


if __name__ == "__main__":
    unittest.main()
