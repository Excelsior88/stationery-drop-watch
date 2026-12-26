"""Dec 21, 2026 live audit: tracker anchors, duplicate IDs, heading order, titles, HSTS."""
import html
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SITE = ROOT / "site"
TITLE_RE = re.compile(r"<title>(.*?)</title>")
ID_RE = re.compile(r'\sid="([^"]+)"')
HREF_RE = re.compile(r'href="([^"]+)"')
HEADING_RE = re.compile(r"<h([1-6])\b", re.I)

EVERYDAY_BRANDS = (
    "everyday-notebooks/leuchtturm1917",
    "everyday-notebooks/rhodia",
    "everyday-notebooks/archer-and-olive",
    "everyday-notebooks/hobonichi",
    "everyday-notebooks/stalogy",
    "everyday-notebooks/maruman-mnemosyne",
    "everyday-notebooks/sterling-ink",
    "everyday-notebooks/aura-estelle",
    "everyday-notebooks/wonderland-222",
    "everyday-notebooks/life",
)
INK_BRANDS = (
    "limited-edition-fountain-pen-ink/diamine",
    "limited-edition-fountain-pen-ink/ferris-wheel-press",
    "limited-edition-fountain-pen-ink/sailor",
    "limited-edition-fountain-pen-ink/wearingeul",
    "limited-edition-fountain-pen-ink/robert-oster",
)


def content_pages():
    pages = []
    for path in sorted(SITE.rglob("*.html")):
        doc = path.read_text(encoding="utf-8")
        if 'http-equiv="refresh"' in doc[:800]:
            continue
        pages.append((path, doc))
    return pages


def page_ids(doc):
    return ID_RE.findall(doc)


class AuditFixTests(unittest.TestCase):
    def test_homepage_title_unchanged(self):
        title = html.unescape(TITLE_RE.search((SITE / "index.html").read_text()).group(1))
        self.assertEqual(title, "Hobonichi, dot grid and ink restock tracker · Drop Watch")

    def test_dot_grid_guide_notebook_therapy_links_hit_real_tracker_anchors(self):
        guide = (SITE / "best-dot-grid-journals" / "index.html").read_text()
        tracker = (SITE / "dot-grid-journal-restock-tracker" / "index.html").read_text()
        self.assertIn('id="nt-tsuki-160"', tracker)
        self.assertIn('href="/dot-grid-journal-restock-tracker/#nt-tsuki-160"', guide)
        self.assertGreaterEqual(guide.count('href="/dot-grid-journal-restock-tracker/#nt-tsuki-160"'), 2)
        self.assertIn("Notebook Therapy on the tracker", guide)

    def test_privacy_ask_clip_heading_id_is_unique(self):
        doc = (SITE / "privacy" / "index.html").read_text()
        ids = page_ids(doc)
        self.assertEqual(ids.count("ask-clip"), 1)
        self.assertIn('id="ask-clip-privacy"', doc)
        self.assertIn('<div class="ask-clip" id="ask-clip">', doc)
        self.assertNotIn("<h2 id=\"ask-clip\">", doc)

    def test_no_duplicate_ids_on_content_pages(self):
        dups = []
        for path, doc in content_pages():
            ids = page_ids(doc)
            seen, twice = set(), set()
            for i in ids:
                if i in seen:
                    twice.add(i)
                seen.add(i)
            if twice:
                dups.append((str(path.relative_to(SITE)), sorted(twice)))
        self.assertEqual(dups, [])

    def test_internal_fragment_links_resolve(self):
        pages = {}
        for path, doc in content_pages():
            rel = path.relative_to(SITE).as_posix()
            url = "/" if rel == "index.html" else "/" + rel.replace("index.html", "")
            pages[url] = set(page_ids(doc))
        missing = []
        for path, doc in content_pages():
            rel = path.relative_to(SITE).as_posix()
            here = "/" if rel == "index.html" else "/" + rel.replace("index.html", "")
            for href in HREF_RE.findall(doc):
                if href.startswith(("http://", "https://", "mailto:", "tel:")):
                    continue
                if "#" not in href:
                    continue
                target, frag = href.split("#", 1)
                if not frag:
                    continue
                if target in ("", here):
                    dest = here
                elif target.startswith("/"):
                    dest = target if target.endswith("/") or target == "/" else target + "/"
                else:
                    continue
                ids = pages.get(dest)
                if ids is None:
                    continue
                if frag not in ids:
                    missing.append((here, href))
        self.assertEqual(missing, [])

    def test_brand_subpages_use_h2_after_h1(self):
        for rel in EVERYDAY_BRANDS + INK_BRANDS:
            doc = (SITE / rel / "index.html").read_text()
            levels = [int(n) for n in HEADING_RE.findall(doc)]
            with self.subTest(page=rel, levels=levels[:6]):
                self.assertEqual(levels[0], 1)
                self.assertIn(2, levels)
                prev = 1
                for level in levels:
                    self.assertLessEqual(level, prev + 1, (rel, levels[:12]))
                    prev = level
                self.assertNotIn("<h3>", doc.split('id="tracker"', 1)[1].split("card-empty", 1)[0])

    def test_non_homepage_titles_stay_within_70_and_unique(self):
        titles = []
        long = []
        for path, doc in content_pages():
            title = html.unescape(TITLE_RE.search(doc).group(1))
            titles.append(title)
            if path != SITE / "index.html" and len(title) > site.TITLE_FULL_LIMIT:
                long.append((str(path.relative_to(SITE)), len(title), title))
        self.assertEqual(long, [])
        self.assertEqual(len(titles), len(set(titles)))

    def test_hsts_preload_on_headers_and_functions(self):
        headers = (ROOT / "cloudflare" / "_headers").read_text()
        self.assertIn("Strict-Transport-Security: max-age=31536000; includeSubDomains; preload", headers)
        for rel in ("site/functions/api/subscribe.js", "site/functions/api/email-prefs.js", "site/functions/_middleware.js"):
            src = (ROOT / rel).read_text()
            self.assertIn("max-age=31536000; includeSubDomains; preload", src, rel)

    def test_subscribe_and_email_prefs_rate_limit_posts(self):
        for rel in ("site/functions/api/subscribe.js", "site/functions/api/email-prefs.js"):
            src = (ROOT / rel).read_text()
            self.assertIn("tooManyRequests", src, rel)
            self.assertIn("429", src, rel)
        helper = (ROOT / "site/functions/_rate-limit.js").read_text()
        self.assertIn("cf-connecting-ip", helper)
        self.assertIn("caches.default", helper)


if __name__ == "__main__":
    unittest.main()
