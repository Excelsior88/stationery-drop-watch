"""Design pages for the two most-restocked items that had none (owner card t2727s12159, Dec 7, 2026):
Hobonichi Weeks 2027 Moomin: A Day in the Life of Snufkin, and Weeks Mega 2027 Colors: Poppy Red.

Every store URL was opened on Dec 7, 2026 (product .js for the title, variants and JAN) and matched to the exact book.
The standard-size Weeks Poppy Red (JAN 4580812709736) is a different book. It is not on the Mega page.
"""
import json
import re
import sys
import unittest
from pathlib import Path

from listing_rows import assert_listing_rows
from reviewed_urls import reviewed_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SNUFKIN = {
    "1101": "https://www.1101.com/store/techo/en/2027/pc/detail_cover/wb27_moominsnufkin/",
    "papermouse": "https://www.thepapermouse.com/products/hobonichi-techo-2027-weeks-planner-moomin-a-day-in-the-life-of-snufkin-english",
    "atlas": "https://www.atlasstationers.com/products/hobonichi-techo-weeks-moomin-a-day-in-the-life-of-snufkin",
    "baum": "https://www.baum-kuchen.net/products/hobonichi-2027-weeks-colors-english?variant=43546068385859",
    "wonder": "https://wonderpens.ca/products/b-preview-b-hobonichi-2027-english-weeks-moomin-a-day-in-the-life-of-snufkin",
    "penboutique": "https://www.penboutique.com/products/hobonichi-2027-weeks-moomin-a-day-in-the-life-of-snufkin",  # added Dec 7, 2026
    "yoseka": "https://yosekastationery.com/products/hobonichi-techo-weeks-2027-moomin-a-day-in-the-life-of-snufkin",
    "jennibick": "https://www.jennibick.com/products/hobonichi-techo-weeks-2027-moomin-a-day-in-the-life-of-snufkin",
    "kinousa": None,
    "blesket": None,
    "journalshop": "https://www.thejournalshop.com/products/hobonichi-2027-weeks-moomin-a-day-in-the-life-of-snufkin",
    "buchan": "https://www.buchanst.com/products/hobonichi-techo-2027-weeks-wallet-planner-book-a-day-in-the-life-of-snufkin-english-tall-slim-jan-start",
    "mlovewell": "https://www.mlovewell.com/products/2027-hobonichi-techo-english-weeks-moomin-a-day-in-the-life-of-snufkin",  # added Dec 7, 2026
    "dromgooles": "https://www.dromgooles.com/products/hobonichi-2027-weeks-moomin-a-day-in-the-life-of-snufkin",
    "hunterpaper": "https://hunterpaperco.com/products/hobonichi-weeks-2027-moomin-a-day-in-the-life-of-snufkin-january-start",
    "zakkajoy": "https://zakkajoy.com/products/hobonichi-techo-weeks-2027-planner-moomin-a-day-in-the-life-of-snufkin",
    "minimaru": "https://minimaru.com/products/hobonichi-techo-2027-weeks-eng-moomin-a-day-in-the-life-of-snufkin-4580812709859",
    "takenote": "https://takenotestore.ca/products/hobonichi-2027-planner-weeks-eng-moomin-a-day-in-the-life-of-snufkin",
    "arch": "https://shop.archsupplies.com/products/hobonichi-techo-weeks-2027-english-moomin-a-day-in-the-life-of-snufkin",  # added Dec 21, 2026: ARCH Art Supplies
}
POPPY = {
    "1101": "https://www.1101.com/store/techo/en/2027/pc/detail_cover/wb27_m_colorspred/",
    "papermouse": "https://www.thepapermouse.com/products/hobonichi-techo-2027-weeks-mega-planner-colors-poppy-red-english",
    "atlas": "https://www.atlasstationers.com/products/hobonichi-techo-weeks-mega-colors-poppy-red",
    "baum": "https://www.baum-kuchen.net/products/hobonichi-2027-weeks-mega-english?variant=43546097418307",
    "wonder": "https://wonderpens.ca/products/b-preview-b-hobonichi-2027-english-mega-weeks-colors-poppy-red",
    "penboutique": "https://www.penboutique.com/products/hobonichi-techo-2027-weeks-mega-poppy-red",  # added Dec 7, 2026
    "yoseka": "https://yosekastationery.com/products/hobonichi-techo-weeks-mega-2027-colors-poppy-red",
    "jennibick": "https://www.jennibick.com/products/hobonichi-techo-weeks-2027-colors-poppy-red-1",
    "kinousa": None,
    "blesket": None,
    "journalshop": "https://www.thejournalshop.com/products/hobonichi-2027-weeks-mega-colors-poppy-red",
    "mlovewell": "https://www.mlovewell.com/products/2027-hobonichi-techo-english-mega-weeks-colors-poppy-red",  # added Dec 7, 2026
    "dromgooles": "https://www.dromgooles.com/products/hobonichi-2027-weeks-mega-colors-poppy-red",
    "hunterpaper": "https://hunterpaperco.com/products/hobonichi-weeks-mega-2027-colours-poppy-red-january-start",
    "minimaru": "https://minimaru.com/products/hobonichi-techo-2027-weeks-mega-eng-colours-poppy-red-4580812710077",
    # takenote: Weeks Mega Poppy Red listing removed Dec 14, 2026 (404, no longer in Take Note products.json)
    "arch": "https://shop.archsupplies.com/products/hobonichi-techo-weeks-mega-2027-english-colors-poppy-red",  # added Dec 21, 2026: ARCH Art Supplies
}
# Shops that list the standard-size Weeks Poppy Red (JAN 4580812709736), a different book. Never on the Mega page.
STANDARD_POPPY = ("https://zakkajoy.com/products/hobonichi-techo-weeks-2027-planner-poppy-red",
                  "https://bobodesignstudio.com/products/hobonichi-techo-2027-weeks-colors-poppy-red",
                  "https://mycolorswatch.com/products/hobonichi-techo-weeks-2027-colors-poppy-red",
                  "https://www.penboutique.com/products/hobonichi-2027-weeks-colors-poppy-red-english-january-start",
                  "https://www.mlovewell.com/products/2027-hobonichi-techo-english-weeks-colors-poppy-red")
BANNED = re.compile(r"bullet journal|midori|traveler|designphil|amazon|tag=|\bmd\b", re.I)


class SnufkinPoppyRedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.design = {d["slug"]: d for d in site.DESIGNS}

    def rows(self, canonical):
        out = {}
        for s in self.cfg["stores"]:
            hits = [p for p in s["products"] if p.get("canonical") == canonical and p.get("sale_key_suffix") != "_m"]  # Japanese-edition rows: test_japanese_edition_rows
            if hits:
                self.assertEqual(len(hits), 1, s["id"])
                out[s["id"]] = hits[0]
        return out

    def test_catalog_lists_exactly_the_verified_shops(self):
        for canonical, urls in (("weeks-moomin-snufkin", SNUFKIN), ("weeks-mega-poppy-red", POPPY)):
            found = self.rows(canonical)
            self.assertEqual(set(found), set(urls), canonical)
            for sid, url in urls.items():
                if url:  # Blesket and Kinokuniya USA are link-only; their rows keep the URLs already in stores.json
                    self.assertEqual(found[sid]["url"], reviewed_url(url), (canonical, sid))
                self.assertEqual(found[sid]["type"], "Weeks" if canonical == "weeks-moomin-snufkin" else "Weeks Mega")

    def test_standard_size_poppy_red_is_not_on_the_mega_page(self):
        mega = {p["url"] for s in self.cfg["stores"] for p in s["products"] if p.get("canonical") == "weeks-mega-poppy-red"}
        for url in STANDARD_POPPY:
            self.assertNotIn(url, mega)
        for s in self.cfg["stores"]:
            for p in s["products"]:
                if p.get("canonical") == "weeks-mega-poppy-red" and s["id"] not in ("1101", "jennibick", "kinousa", "blesket"):
                    self.assertIn("mega", (p["source_title"] + p["url"]).lower(), p["url"])  # shops that name the size say Mega

    def test_new_listings_are_unique_urls(self):
        urls = [p["url"] for s in self.cfg["stores"] for p in s["products"]]
        self.assertEqual(len(urls), len(set(urls)))

    def test_pages_are_registered_under_the_right_parent_and_match_one_canonical(self):
        sn = self.design["moomin-a-day-in-the-life-of-snufkin"]
        pr = self.design["poppy-red"]
        self.assertEqual((sn["parent"], pr["parent"]), ("hobonichi-weeks-2027", "hobonichi-weeks-mega-2027"))
        self.assertTrue(sn["match"]({"canonical": "weeks-moomin-snufkin"}))
        self.assertFalse(sn["match"]({"canonical": "weeks-moomin-table"}))
        self.assertTrue(pr["match"]({"canonical": "weeks-mega-poppy-red"}))
        self.assertFalse(pr["match"]({"canonical": "weeks-mega-midnight-blue"}))
        self.assertFalse(pr["match"]({"canonical": "weeks-poppy-red"}))
        self.assertIn("It is not a Weeks Mega", site.design_about(sn))
        about = site.design_about(pr)
        self.assertIn("215 pages of grid paper (219 in the English version)", about)
        self.assertIn("not on this page", about)

    def test_built_pages_show_stores_signup_and_approximate_restock_times(self):
        for slug, canonical in (("moomin-a-day-in-the-life-of-snufkin", "weeks-moomin-snufkin"), ("poppy-red", "weeks-mega-poppy-red")):
            d = self.design[slug]
            fname, html = site.build_design(d)
            self.assertEqual(fname, f'{d["parent"]}/{slug}/')
            ls = site.design_listings(d)
            self.assertTrue(all(l["canonical"] == canonical for l in ls))
            assert_listing_rows(self, html, ls)
            self.assertIn('class="signup', html)  # the same email sign-up box the other design pages carry
            self.assertIn("so it is approximate", html)
            evs = [c for c in site.design_events(ls) if site.is_restock_event(c)]
            self.assertTrue(evs)
            self.assertIn(f"All {len(evs)} recorded restocks", html)
            self.assertEqual(len(re.findall(r'<time class="time-instant" datetime="[^"]+"', html.split('id="restock-log"')[1].split("</details>")[0])), len(evs))
            self.assertNotRegex(html, BANNED)
            self.assertNotIn("noindex", html)  # the live pages are indexable like the other design pages once merged

    def test_snufkin_title_keeps_moomin_within_the_limit(self):
        sn = self.design["moomin-a-day-in-the-life-of-snufkin"]
        title = site.design_seo_title(sn)
        self.assertEqual(title, "Hobonichi Weeks 2027 Moomin Snufkin restock tracker")
        self.assertLessEqual(len(title), site.TITLE_LIMIT)
        _, html = site.build_design(sn)
        finished = site.seo_title(title)
        self.assertIn(f"<title>{finished}", html)
        self.assertIn(f'<meta property="og:title" content="{finished}', html)
        self.assertIn("Hobonichi Weeks 2027 Moomin: A Day in the Life of Snufkin restock tracker</h1>", html)
        poppy = site.design_seo_title(self.design["poppy-red"])
        self.assertIn("Poppy Red", poppy)
        self.assertIn("restock", poppy)
        self.assertLessEqual(len(site.seo_title(poppy)), site.TITLE_FULL_LIMIT)
        self.assertEqual(sum(1 for d in site.DESIGNS if d.get("title_name")), 1)

    def test_restock_log_is_only_on_these_two_pages(self):
        flagged = sorted(d["slug"] for d in site.DESIGNS if d.get("restock_log"))
        self.assertEqual(flagged, ["moomin-a-day-in-the-life-of-snufkin", "poppy-red"])
        _, html = site.build_design(self.design["starlight"])
        self.assertNotIn("recorded restocks", html)
        self.assertNotIn("so it is approximate", html)


if __name__ == "__main__":
    unittest.main()
