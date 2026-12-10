"""SEO/AEO sweep of every guide (Dec 10, 2026): head tags, JSON-LD and links stay consistent across all guides."""
import html
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SLUGS = [h.strip("/") for h, _ in site.GUIDES]
DEFER_OG = {"hobonichi-january-start-vs-april-start"}  # TEMP until PR #206 merges

PAGES = {s: (ROOT / "site" / s / "index.html").read_text() for s in SLUGS}


def ld(doc):
    return {d["@type"]: d for d in (json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S))}


def main_text(doc):
    m = doc[doc.find("<main"):doc.find("</main>")]
    m = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", m, flags=re.S)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m)))


class GuidesSeoSweepTests(unittest.TestCase):
    def test_every_guide_is_built(self):
        self.assertGreaterEqual(len(SLUGS), 7)
        for s in SLUGS:
            self.assertTrue(PAGES[s], s)

    def test_head_tags(self):
        for s, doc in PAGES.items():
            with self.subTest(guide=s):
                url = f"https://stationerydropwatch.com/{s}/"
                self.assertIn(f'<link rel="canonical" href="{url}">', doc)
                self.assertNotIn('name="robots"', doc)  # indexable
                if s not in DEFER_OG:
                    self.assertIn('<meta property="og:type" content="article">', doc)
                self.assertIn(f'<meta property="og:url" content="{url}">', doc)
                self.assertIn('name="twitter:card" content="summary_large_image"', doc)
                title = html.unescape(re.search(r"<title>(.*?)</title>", doc).group(1))
                desc = html.unescape(re.search(r'<meta name="description" content="(.*?)">', doc).group(1))
                self.assertLessEqual(len(title), site.TITLE_LIMIT, title)
                self.assertLessEqual(len(desc), site.DESC_LIMIT, desc)
                self.assertEqual(html.unescape(re.search(r'og:title" content="(.*?)"', doc).group(1)), title)
                self.assertEqual(html.unescape(re.search(r'og:description" content="(.*?)"', doc).group(1)), desc)
                self.assertEqual(doc.count("<h1"), 1)

    def test_json_ld(self):
        for s, doc in PAGES.items():
            with self.subTest(guide=s):
                d = ld(doc)
                has_faq = 'class="faq' in doc  # FAQPage schema only where the page shows its Q&A
                self.assertEqual({"Article", "BreadcrumbList"} | ({"FAQPage"} if has_faq else set()), set(d))
                art = d["Article"]
                for k in ("headline", "datePublished", "dateModified", "author", "publisher", "image", "url"):
                    self.assertIn(k, art)
                self.assertLessEqual(art["datePublished"], art["dateModified"])
                self.assertEqual(art["url"], f"https://stationerydropwatch.com/{s}/")
                h1 = html.unescape(re.sub(r"<[^>]+>", "", re.search(r"<h1[^>]*>(.*?)</h1>", doc, re.S).group(1)))
                self.assertEqual(art["headline"], h1)  # schema headline is the visible H1
                crumbs = d["BreadcrumbList"]["itemListElement"]
                self.assertEqual([c["position"] for c in crumbs], [1, 2, 3])
                self.assertEqual(crumbs[-1]["item"], art["url"])
                vis = main_text(doc)
                for q in d.get("FAQPage", {}).get("mainEntity", []):  # every FAQPage question and answer is visible on the page
                    self.assertIn(html.unescape(q["name"]), vis)
                    self.assertIn(html.unescape(re.sub(r"<[^>]+>", "", q["acceptedAnswer"]["text"]))[:50], vis)

    def test_visible_updated_date_matches_schema(self):
        for s, doc in PAGES.items():
            m = re.search(r"updated ([A-Z][a-z]{2}) (\d{1,2}), (20\d\d)", re.search(r'<p class="eyebrow">(.*?)</p>', doc).group(1))
            if m:
                iso = site.dt.datetime.strptime(" ".join(m.groups()), "%b %d %Y").date().isoformat()
                with self.subTest(guide=s):
                    self.assertEqual(ld(doc)["Article"]["dateModified"], iso)

    def test_sitemap_and_guides_index_list_every_guide(self):
        sm = (ROOT / "site" / "sitemap.xml").read_text()
        idx = (ROOT / "site" / "guides" / "index.html").read_text()
        for s in SLUGS:
            with self.subTest(guide=s):
                self.assertIn(f"<loc>https://stationerydropwatch.com/{s}/</loc>", sm)
                self.assertIn(f'href="/{s}/"', idx)

    def test_guides_link_to_each_other_and_to_trackers(self):
        for s, doc in PAGES.items():
            with self.subTest(guide=s):
                links = set(re.findall(r'href="(/[^"#?]*)', doc[doc.find("<main"):doc.find("</main>")]))
                others = {f"/{o}/" for o in SLUGS if o != s}
                self.assertEqual(others - links, set(), "every guide links to every other guide")
                self.assertIn("/hobonichi-restock-tracker/", links)

    def test_no_bullet_journal_wording_outside_product_names(self):
        for s, doc in PAGES.items():
            for m in re.finditer(r"bullet journal", main_text(doc), re.I):
                with self.subTest(guide=s):
                    ctx = main_text(doc)[max(0, m.start() - 25):m.end() + 12]
                    self.assertRegex(ctx, r"Leuchtturm1917 Bullet Journal|Bullet Journal Edition|Archer and Olive", ctx)


if __name__ == "__main__":
    unittest.main()
