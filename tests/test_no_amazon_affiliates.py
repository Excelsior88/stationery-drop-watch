"""Amazon Associates links are only for the owner's own KDP books, with the required disclosure."""
import re
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site

OWN_ASINS = {
    "B0HP9PXSR1", "B0HPBDNS7F", "B0HQ5TLDK3", "B0HQ5X3C7D",
    "B0HQW8273V", "B0HRTLMZ1M", "B0HRTTCH4D", "B0HSTYDQ8K",
    "B0HV12KYY5",
    "B0HW2G7T4F",
    "B0HWCRKFQS",
}
AMAZON_HREF = re.compile(r'href="(https?://(?:www\.)?(?:amazon\.com|amzn\.to|a\.co)/[^"]*)"', re.I)
TAG = f"tag={site.AMAZON_ASSOCIATE_TAG}"
DISCLOSURE = site.AMAZON_ASSOCIATE_DISCLOSURE

class AmazonAssociateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = [
            ("index", site.build_index()),
            ("hobo", site.build_hobo_tracker()),
            ("about", site.build_about()),
            ("privacy", site.build_privacy()),
            ("transparency", site.build_transparency()),
            ("gift", site.build_gift_guide()[1]),
        ]
        cls.pages.extend(site.build_group(g) for g in site.GROUPS)
        cls.pages.extend(site.build_design(d) for d in site.DESIGNS)
        for build in (site.build_where_to_buy, site.build_vs, site.build_january_april, site.build_japanese_edition,
                      site.build_dotgrid_guide, site.build_guides_index,
                      site.build_shop, site.build_follow, site.build_contact, site.build_sold_out):
            cls.pages.append(build())
        cls.pages.extend(site.build_book_page(b) for b in site.BOOK_PAGES)

    def test_no_old_associates_tag_or_false_no_affiliate_claim(self):
        banned = (
            "excelsior88-20",
            "we don't use affiliate links on stationery drop watch.",
            "btn-amz",
            "rel=\"sponsored",
        )
        for name, doc in self.pages:
            low = doc.lower()
            for needle in banned:
                self.assertNotIn(needle.lower(), low, f"{name} still has {needle!r}")

    def test_only_own_books_link_to_amazon_with_the_owner_tag(self):
        tagged_pages = []
        for name, doc in self.pages:
            hrefs = AMAZON_HREF.findall(doc)
            if not hrefs:
                self.assertNotIn(DISCLOSURE, doc, f"{name} has the Amazon disclosure without an Amazon link")
                continue
            tagged_pages.append(name)
            self.assertIn(DISCLOSURE, doc, f"{name} has an Amazon link without the Associates disclosure")
            for href in hrefs:
                self.assertIn(TAG, href, f"{name}: {href}")
                self.assertTrue(any(a in href for a in OWN_ASINS), f"{name} has a non-shop Amazon link: {href}")
                self.assertNotIn("excelsior88-20", href)
        self.assertIn("shop/", tagged_pages)
        self.assertTrue(any(p.startswith("shop/") and p != "shop/" for p in tagged_pages))

    def test_privacy_and_transparency_state_the_split_policy(self):
        for doc in (site.build_privacy(), site.build_transparency()):
            self.assertIn(site.AFFILIATE_POLICY, doc)
            self.assertNotIn("We don't use affiliate links on Stationery Drop Watch.", doc)

if __name__ == "__main__":
    unittest.main()
