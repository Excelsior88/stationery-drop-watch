"""The Print Drop card on the home page and /shop.

The free studio needs no account and Pro is optional.
The card links only to theprintdrop.com, with no tracking or affiliate params,
and carries no prices or time-limited offers.
"""
import re
import unittest

import scripts.build_site as site

URL = "https://theprintdrop.com/"


def card(doc):
    start = doc.find('<aside class="card print-drop-card"')
    if start < 0:
        return ""
    end = doc.find("</aside>", start)
    return doc[start:end + len("</aside>")]


class PrintDropCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = site.build_index()
        cls.shop = site.build_shop()[1]

    def test_card_on_home_and_shop_once(self):
        for name, doc in (("home", self.home), ("shop", self.shop)):
            self.assertEqual(doc.count('id="the-print-drop"'), 1, name)
            html = card(doc)
            self.assertIn("The Print Drop", html)
            self.assertIn("Make custom planner pages", html)
            self.assertIn("Made by us", html)
            self.assertIn("free without an account", html)
            self.assertIn("paid Pro plan", html)
            self.assertNotIn("beta", html.lower())

    def test_links_are_plain_theprintdrop(self):
        html = card(self.home)
        hrefs = re.findall(r'href="([^"]*)"', html)
        self.assertEqual(hrefs, [URL, URL])
        self.assertIn('rel="noopener"', html)

    def test_no_prices_or_monthly_claims(self):
        for html in (card(self.home), card(self.shop), site.print_drop_compact()):
            for banned in ("$", "month", "membership", "subscri", "?utm", "tag=", "founder"):
                self.assertNotIn(banned, html.lower())

    def test_shop_faq_describes_both_options(self):
        answer = dict(site.SHOP_FAQ)["What is The Print Drop?"]
        self.assertIn("free without an account", answer)
        self.assertIn("paid Pro plan", answer)
        self.assertIn(answer, self.shop)

    def test_home_card_sits_below_guides_above_faq(self):
        pos = self.home.find('id="the-print-drop"')
        self.assertGreater(pos, self.home.find('id="guides"'))
        self.assertLess(pos, self.home.find('id="good-to-know"'))

    def test_shop_card_sits_above_product_sections(self):
        pos = self.shop.find('id="the-print-drop"')
        self.assertLess(pos, self.shop.find("Printed planners and journals on Amazon"))

    def test_shop_card_is_first_and_signup_is_last(self):
        """The Print Drop comes first on /shop and email signup stays at the bottom."""
        doc = self.shop
        card, lede, signup = doc.find('id="the-print-drop"'), doc.find('class="lede"'), doc.find('id="alerts"')
        self.assertTrue(0 < lede < card < signup)
        self.assertNotIn("<h2", doc[lede:card])
        self.assertLess(doc.find("See all our Teachers Pay Teachers resources"), signup)
        self.assertLess(signup, doc.find("</article>", signup))
        self.assertEqual(doc.count('class="signup-strip'), 1)

    def test_icon_is_local(self):
        # PRINT_DROP_ICON carries a cache-busting query (?v=...) so browsers fetch the current mark.
        path = site.PRINT_DROP_ICON.split("?", 1)[0]
        self.assertTrue(path.startswith("/assets/"))
        self.assertTrue((site.SITE / path.lstrip("/")).is_file())


if __name__ == "__main__":
    unittest.main()
