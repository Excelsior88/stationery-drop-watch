"""WCAG 2.5.3 Label in Name: visible link text must be part of the accessible name.

Homepage tracker cards used to set aria-labelledby to the heading only, so the
description, stock count, and "View tracker" were visible inside the link but
missing from the name. Ink color-table status links used aria-label="{color} at
{shop}" while the visible badge said "In stock", "Sold out", and so on.
"""
import html as htmllib
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site

SITE = ROOT / "site"
INK_PAGES = (
    "limited-edition-fountain-pen-ink/diamine/index.html",
    "limited-edition-fountain-pen-ink/ferris-wheel-press/index.html",
    "limited-edition-fountain-pen-ink/robert-oster/index.html",
    "limited-edition-fountain-pen-ink/sailor/index.html",
    "where-to-buy-diamine-inkvent-2026/index.html",
)
STATUS_LINK = re.compile(
    r'<a href="[^"]+" rel="noopener" target="_blank" aria-label="([^"]+)">'
    r'<span class="badge [^"]+">([^<]+)</span></a>'
)


def visible_text(fragment):
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment))


def norm(text):
    return re.sub(r"\s+", " ", text).strip().lower()


class LabelInNameTests(unittest.TestCase):
    def test_home_hub_cards_name_includes_visible_text(self):
        html = site.build_index()
        cards = re.findall(r'<li class="hub-card"><a href="[^"]+">(.*?)</a>', html, re.S)
        self.assertEqual(len(cards), 5)
        self.assertNotIn("aria-labelledby=\"hub-h-", html)
        for inner in cards:
            name = norm(visible_text(inner))
            heading = re.search(r"<h3[^>]*>(.*?)</h3>", inner, re.S)
            self.assertTrue(heading, inner)
            self.assertIn(norm(visible_text(heading.group(1))), name)
            self.assertIn("view tracker", name)
            self.assertIn("listings in stock", name)

    def test_ink_color_table_links_include_badge_text(self):
        pages = {
            "limited-edition-fountain-pen-ink/diamine/": None,
            "limited-edition-fountain-pen-ink/ferris-wheel-press/": None,
            "limited-edition-fountain-pen-ink/robert-oster/": None,
            "limited-edition-fountain-pen-ink/sailor/": None,
        }
        built = dict(site.build_ink_brand_pages())
        built[site.INKVENT_SLUG + "/"] = site.build_inkvent()[1]
        for path in list(pages) + [site.INKVENT_SLUG + "/"]:
            html = built[path]
            links = STATUS_LINK.findall(html)
            self.assertTrue(links, path)
            for label, badge in links:
                visible = htmllib.unescape(badge)
                accessible = htmllib.unescape(label)
                self.assertTrue(
                    accessible.startswith(visible + " · "),
                    (path, accessible, visible),
                )
                self.assertIn(" at ", accessible)

    def test_committed_pages_match_the_fix(self):
        home = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('aria-labelledby="hub-h-', home)
        for rel in INK_PAGES:
            html = (SITE / rel).read_text(encoding="utf-8")
            links = STATUS_LINK.findall(html)
            self.assertTrue(links, rel)
            for label, badge in links:
                self.assertTrue(
                    htmllib.unescape(label).startswith(htmllib.unescape(badge) + " · "),
                    (rel, label, badge),
                )


if __name__ == "__main__":
    unittest.main()
