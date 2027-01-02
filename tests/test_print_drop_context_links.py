"""In-context links to The Print Drop on /about/, /follow/ and the Weeks tracker (Dec 8, 2026)."""
import re
import unittest

import scripts.build_site as site


def weeks():
    return next(site.build_group(g, None)[1] for g in site.GROUPS if g["slug"] == "hobonichi-weeks-2027")


class PrintDropContextLinkTests(unittest.TestCase):
    def test_about_describes_it_as_custom_planner_pages(self):
        doc = site.build_about()
        self.assertIn(f'<a href="{site.PRINT_DROP_URL}" rel="noopener" target="_blank">The Print Drop, '
                      'a tool for making custom planner pages</a>', doc)

    def test_follow_has_one_print_drop_entry_outside_the_socials(self):
        doc = site.build_follow()[1]
        self.assertEqual(doc.count('class="follow-card"'), len(site.SOCIALS))
        self.assertEqual(doc.count('class="follow-card follow-family"'), 1)
        card = re.search(r'<li class="follow-card follow-family">.*?</li>', doc, re.S).group(0)
        self.assertIn("custom planner pages", card)
        self.assertIn("Start free", card)
        self.assertIn("Pro", card)
        self.assertEqual(re.findall(r'href="([^"]+)"', card), [site.PRINT_DROP_URL])

    def test_weeks_line_only_on_weeks(self):
        doc = weeks()
        strip = re.search(r'<aside class="card print-drop-compact".*?</aside>', doc, re.S).group(0)
        self.assertEqual(strip.count("Make custom planner pages"), 1)
        self.assertIn("Print free", strip)
        self.assertIn("Measure your planner first.", strip)
        for size, url in site.PRINT_DROP_SLIM_WEEKLY:
            self.assertIn(f'href="{url}"', strip)
            self.assertIn(f"{size} slim weekly inserts", strip)
        mega = next(site.build_group(g, None)[1] for g in site.GROUPS if g["slug"] == "hobonichi-weeks-mega-2027")
        self.assertNotIn(site.PRINT_DROP_INSERTS, mega)

    def test_no_nofollow(self):
        for doc in (site.build_about(), site.build_follow()[1], weeks()):
            self.assertNotIn("nofollow", doc)


if __name__ == "__main__":
    unittest.main()
