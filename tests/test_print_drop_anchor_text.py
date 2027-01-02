"""Every link from this site to The Print Drop uses descriptive text and points at the landing page,
or (Weeks tracker only) at one of its slim weekly insert size pages."""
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
                sizes = {u for _, u in site.PRINT_DROP_SLIM_WEEKLY}
                companions = {c["url"] for c in site.SHOP_COMPANION.values()}
                self.assertIn(href.group(1), {site.PRINT_DROP_URL} | sizes | companions, page)
                text = re.sub(r"<[^>]+>", "", inner).strip()
                alt = re.search(r'alt="([^"]*)"', inner)
                label = text or (alt.group(1) if alt else "")
                self.assertTrue(label, f"{page}: empty link text")
                self.assertNotIn(label.lower(), GENERIC, page)
                if href.group(1) in companions:
                    rel = page.relative_to(SITE).as_posix()
                    book_pages = {b["path"] + "index.html" for b in site.BOOK_PAGES}
                    if rel == "shop/index.html":
                        self.assertIn("companion printables", label.lower(), page)
                    else:
                        # The book's own page uses the owner-approved button, not the shop-card line.
                        self.assertIn(rel, book_pages, page)
                        self.assertTrue(label.lower().startswith("get the free"), page)
                elif href.group(1) in sizes:
                    self.assertEqual(page.relative_to(SITE).as_posix(), "hobonichi-weeks-2027/index.html")
                    self.assertIn("slim weekly inserts", label, page)
                else:
                    rel = page.relative_to(SITE).as_posix()
                    book_pages = {b["path"] + "index.html" for b in site.BOOK_PAGES}
                    # Reading Journal and Habit & Mood name The Print Drop in the approved sentence.
                    # The ADHD journals guide uses the same approved name as the link text.
                    if not ((rel in book_pages or rel == "adhd-neurodivergent-journals/index.html") and label == "The Print Drop"):
                        self.assertIn("planner", label.lower(), page)
        self.assertGreater(found, 0)

    def test_copy_keeps_custom_planner_pages(self):
        self.assertIn("custom planner pages", site.print_drop_compact())
        self.assertIn("planner pages", site.print_drop_card())

    def test_retired_labels_are_gone_from_the_promo_and_summary(self):
        for copy in (site.print_drop_card(), site.print_drop_compact(), site.print_drop_tracker_card(),
                     site.build_llms_txt(), site.build_after_christmas_watch()[1]):
            # Limit checks to Print Drop copy so unrelated product names cannot fail a scan.
            lines = [line for line in copy.splitlines() if "The Print Drop" in line]
            self.assertTrue(lines)
            for line in lines:
                self.assertNotRegex(line, r"(?i)\b(?:free beta|open in beta|free tool for making custom planner pages)\b")


if __name__ == "__main__":
    unittest.main()
