"""The Bookish Sticker Co family banner on /shop and the matching footer line.

Body copy and the tagline come from https://bookishstickerco.com/ (fetched Dec 2, 2026).
The banner sits between the Amazon and Etsy listings. Links use the owner-approved
referral URL (utm_source=stationerydropwatch, utm_medium=referral, utm_campaign=crosslink),
with no affiliate parameters. The partner's personal name is never used.
"""
import re
import unittest

import scripts.build_site as site

HREF = (
    "https://bookishstickerco.com/"
    "?utm_source=stationerydropwatch&amp;utm_medium=referral&amp;utm_campaign=crosslink"
)


def banner(doc):
    start = doc.find('<aside class="card bookish-card"')
    if start < 0:
        return ""
    end = doc.find("</aside>", start)
    return doc[start:end + len("</aside>")]


def footer_line(doc):
    m = re.search(r'<p class="muted foot-family">.*?</p>', doc, flags=re.S)
    return m.group(0) if m else ""


class BookishCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shop = site.build_shop()[1]
        cls.home = site.build_index()
        cls.about = site.build_about()
        cls.follow = site.build_follow()[1]

    def test_banner_sits_between_amazon_and_etsy(self):
        doc = self.shop
        amazon = doc.find("Printed planners and journals on Amazon")
        etsy = doc.find("Printable PDFs on Etsy")
        card = doc.find('id="bookish-sticker-co"')
        self.assertTrue(0 < amazon < card < etsy)
        html = banner(doc)
        self.assertIn("The Bookish Sticker Co", html)
        self.assertIn("From our family", html)
        self.assertIn("Bookish stickers and printable reading trackers.", html)
        self.assertIn("Your favorite stories, stuck with you.", html)
        self.assertIn("Run by the founder&#x27;s partner.", html)
        self.assertIn("Not a Stationery Drop Watch shop, and not a paid recommendation.", html)
        self.assertIn("Visit The Bookish Sticker Co", html)
        self.assertEqual(doc.count('id="bookish-sticker-co"'), 1)
        self.assertNotIn('id="bookish-sticker-co"', self.home)

    def test_links_use_the_referral_url_and_escape_ampersands(self):
        html = banner(self.shop)
        hrefs = re.findall(r'href="([^"]*)"', html)
        self.assertEqual(hrefs, [HREF, HREF])
        self.assertIn('rel="noopener"', html)
        self.assertNotIn("&utm_medium", html)
        self.assertNotIn("&utm_campaign", html)
        self.assertNotIn("tag=", html)
        self.assertNotIn("affiliate", html.lower())

    def test_footer_line_is_on_shared_footer_pages(self):
        pages = {"shop": self.shop, "home": self.home, "follow": self.follow}
        if self.about is not None:
            pages["about"] = self.about
        for name, doc in pages.items():
            line = footer_line(doc)
            self.assertTrue(line, name)
            self.assertIn("From our family:", line)
            self.assertIn("The Bookish Sticker Co", line)
            self.assertIn("Not a paid recommendation.", line)
            self.assertNotIn("partner", line.lower())
            self.assertIn(f'href="{HREF}"', line)
            self.assertIn('rel="noopener"', line)
            self.assertNotIn("&utm_medium", line)
            # The line sits after the footer nav, not inside it.
            nav = re.search(r'<nav class="foot-nav"[^>]*>.*?</nav>', doc, flags=re.S)
            self.assertIsNotNone(nav, name)
            self.assertNotIn("bookishstickerco.com", nav.group(0))
            self.assertGreater(doc.find('class="muted foot-family"'), nav.end(), name)

    def test_logo_is_local(self):
        self.assertTrue((site.SITE / site.BOOKISH_ICON.lstrip("/")).is_file())
        self.assertIn(site.BOOKISH_ICON, banner(self.shop))

    def test_no_personal_name_or_banned_wording(self):
        hay = banner(self.shop) + footer_line(self.shop) + footer_line(self.home)
        self.assertNotIn("Arden", hay)
        self.assertNotIn("arden", hay)
        self.assertNotIn("bullet journal", hay.lower())
        self.assertNotIn("Designphil", hay)
        self.assertNotIn("Milligram", hay)


if __name__ == "__main__":
    unittest.main()
