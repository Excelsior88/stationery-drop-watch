"""Item 4 (preview branch only): compact Print Drop strip above the listings, design links below the filter bar."""
import re
import unittest

import scripts.build_site as site

PAGES = {
    "archer-and-olive-dot-grid-journal/": lambda: next(site.build_group(g, None)[1] for g in site.GROUPS if g["slug"] == "archer-and-olive-dot-grid-journal"),
    "best-dot-grid-journals/": lambda: site.build_dotgrid_guide()[1],
    "limited-edition-fountain-pen-ink/": lambda: site.build_inks()[1],
    "hobonichi-weeks-2027/": lambda: next(site.build_group(g, None)[1] for g in site.GROUPS if g["slug"] == "hobonichi-weeks-2027"),
}


class PrintDropCompactTests(unittest.TestCase):
    def test_strip_is_on_all_five_pages_and_above_the_listings(self):
        for name, fn in PAGES.items():
            doc = fn()
            self.assertEqual(doc.count('class="card print-drop-compact"'), 1, name)
            self.assertIn("custom planner pages", doc, name)
            strip = doc.index('class="card print-drop-compact"')
            for marker in ('class="filters', 'class="table-wrap"', 'id="tracker"'):
                if marker in doc:
                    self.assertLess(strip, doc.index(marker), f"{name}: strip should come before {marker}")
                    break
            else:
                self.fail(name + ": no listing marker found")

    def test_one_real_link_and_no_banned_partners(self):
        for name, fn in PAGES.items():
            doc = fn()
            strip = re.search(r'<aside class="card print-drop-compact".*?</aside>', doc, re.S).group(0)
            # The Weeks strip adds a second line linking the two free slim weekly insert size pages.
            extra = [u for _, u in site.PRINT_DROP_SLIM_WEEKLY] if name == "hobonichi-weeks-2027/" else []
            self.assertEqual(re.findall(r'href="([^"]+)"', strip), [site.PRINT_DROP_URL] * 2 + extra, name)
            low = strip.lower()
            self.assertIn("Start free", strip, name)
            self.assertIn("Pro", strip, name)
            for bad in ("beta", "teacherspayteachers", "tpt", "amazon", "designphil", "affiliate"):
                self.assertNotIn(bad, low, name)

    def test_design_links_follow_the_filter_bar(self):
        for name in ("archer-and-olive-dot-grid-journal/", "hobonichi-weeks-2027/"):
            doc = PAGES[name]()
            self.assertIn("design-fold", doc, name)
            self.assertLess(doc.index('class="filters'), doc.index("design-fold"), name)
        hobo = site.build_hobo_tracker()
        self.assertIn("design-fold", hobo)
        self.assertLess(hobo.index('class="filters'), hobo.index("design-fold"))


if __name__ == "__main__":
    unittest.main()
