"""Every link from this site to The Print Drop uses descriptive text and points at the landing page."""
import pathlib
import re
import unittest

import scripts.build_site as site

SITE = pathlib.Path(__file__).resolve().parent.parent / "site"
GENERIC = {"try it free", "try the free beta", "try the beta", "click here", "learn more"}


class PrintDropAnchorTextTests(unittest.TestCase):
    def test_built_links_are_descriptive_and_go_to_the_landing_page(self):
        found = 0
        for page in SITE.rglob("*.html"):
            doc = page.read_text(encoding="utf-8")
            for m in re.finditer(r'<a\b([^>]*)>(.*?)</a>', doc, re.S):
                attrs, inner = m.groups()
                href = re.search(r'href="([^"]+)"', attrs)
                if not href or "printdrop" not in href.group(1):
                    continue
                found += 1
                self.assertEqual(href.group(1), site.PRINT_DROP_URL, page)
                text = re.sub(r"<[^>]+>", "", inner).strip()
                alt = re.search(r'alt="([^"]*)"', inner)
                label = text or (alt.group(1) if alt else "")
                self.assertTrue(label, f"{page}: empty link text")
                self.assertNotIn(label.lower(), GENERIC, page)
                self.assertIn("planner", label.lower(), page)
        self.assertGreater(found, 0)

    def test_copy_keeps_custom_planner_pages(self):
        self.assertIn("custom planner pages", site.print_drop_compact())
        self.assertIn("planner pages", site.print_drop_card())


if __name__ == "__main__":
    unittest.main()
