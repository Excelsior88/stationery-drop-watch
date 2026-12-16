"""Dec 15, 2026 SEO/AEO: Weeks design descriptions name Hobonichi and 2027,
the V&A intro names both books, and llms.txt lists the indexing-batch pages."""
import html
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

DESC_RE = re.compile(r'<meta name="description" content="(.*?)">')
OG_RE = re.compile(r'<meta property="og:description" content="(.*?)">')
TW_RE = re.compile(r'<meta name="twitter:description" content="(.*?)">')

# The seven design pages in the Dec 15 indexing batch, and the description pattern the owner approved.
BATCH = (
    ("hobonichi-weeks-2027", "midnight-blue", "Hobonichi Weeks 2027 Midnight Blue"),
    ("hobonichi-weeks-2027", "canaria-yellow", "Hobonichi Weeks 2027 Canaria Yellow"),
    ("hobonichi-weeks-2027", "v-and-a", "Hobonichi Weeks 2027 V&A series"),
    ("hobonichi-weeks-mega-2027", "poppy-red", "Hobonichi Weeks Mega 2027 Colors: Poppy Red"),
    ("hobonichi-weeks-mega-2027", "midnight-blue", "Hobonichi Weeks Mega 2027 Midnight Blue"),
    ("hobonichi-weeks-2027", "white-cat-wallpaper", "Hobonichi Weeks 2027 White Cat Wallpaper"),
    ("hobonichi-weeks-2027", "moomin-at-the-table", "Hobonichi Weeks 2027 Moomin: At the Table"),
)

VA_OPENING = ("V&A Series: Welcome to the V&A and V&A Series: Leicester are two separate "
              "2027 Weeks hardcover books, January start, Monday start.")


def meta(doc):
    desc = html.unescape(DESC_RE.search(doc).group(1))
    og = html.unescape(OG_RE.search(doc).group(1))
    tw = html.unescape(TW_RE.search(doc).group(1))
    return desc, og, tw


class WeeksDescriptionTests(unittest.TestCase):
    def test_batch_descriptions_name_hobonichi_and_2027_with_the_live_shop_count(self):
        for parent, slug, product in BATCH:
            d = next(x for x in site.DESIGNS if x["parent"] == parent and x["slug"] == slug)
            shops = len({l["store_id"] for l in site.design_listings(d)})
            word = "shop" if shops == 1 else "shops"
            expect = (f"Is the {product} in stock? Live status at {shops} {word}, "
                      "with a link to each shop's listing.")
            _fname, doc = site.build_design(d)
            desc, og, tw = meta(doc)
            with self.subTest(page=slug):
                self.assertEqual(desc, expect)
                self.assertEqual(og, desc)
                self.assertEqual(tw, desc)
                self.assertLessEqual(len(desc), site.DESC_LIMIT)
                self.assertIn("Hobonichi", desc)
                self.assertIn("2027", desc)

    def test_every_weeks_and_weeks_mega_design_uses_the_same_pattern(self):
        for d in site.DESIGNS:
            if d["parent"] not in site.WEEKS_DESC_PARENTS:
                continue
            shops = len({l["store_id"] for l in site.design_listings(d)})
            word = "shop" if shops == 1 else "shops"
            product = "Hobonichi Weeks Mega 2027" if d["parent"] == "hobonichi-weeks-mega-2027" else "Hobonichi Weeks 2027"
            name = site.design_search_name(d)
            designer = d.get("designer") or ""
            by = f" by {designer}" if designer and designer not in name and designer not in product else ""
            expect = (f"Is the {product} {name}{by} in stock? Live status at {shops} {word}, "
                      "with a link to each shop's listing.")
            if by and len(expect) > site.DESC_LIMIT:
                expect = expect.replace(by, "", 1)
            desc, og, tw = meta(site.build_design(d)[1])
            with self.subTest(page=site.design_fname(d)):
                self.assertEqual(desc, expect)
                self.assertEqual(og, desc)
                self.assertEqual(tw, desc)
                self.assertLessEqual(len(desc), 160)

    def test_other_design_families_keep_their_descriptions(self):
        for parent in ("hobonichi-techo-2027-hon", "hobonichi-techo-2027-covers",
                       "hobonichi-techo-2027-original-a6", site.DOTGRID_SLUG):
            d = next(x for x in site.DESIGNS if x["parent"] == parent and not site.design_is_link_only(x))
            desc = meta(site.build_design(d)[1])[0]
            with self.subTest(page=site.design_fname(d)):
                self.assertTrue(desc.startswith(f'Is {d["name"]} in stock?'), desc)
                self.assertNotIn("Is the Hobonichi Weeks", desc)


class VaIntroTests(unittest.TestCase):
    def test_v_and_a_intro_names_both_books(self):
        d = next(x for x in site.DESIGNS if x["parent"] == "hobonichi-weeks-2027" and x["slug"] == "v-and-a")
        about = site.design_about(d)
        self.assertTrue(about.startswith(VA_OPENING), about[:180])
        self.assertIn("Hobonichi's own listings include the English and Japanese books.", about)
        self.assertIn("Neither design is a Weeks Mega.", about)
        doc = site.build_design(d)[1]
        self.assertIn(html.escape(VA_OPENING), doc)
        self.assertNotIn("Welcome to the V&A and Leicester are two separate", doc)


class LlmsHobonichiTests(unittest.TestCase):
    def test_llms_lists_hon_planner_and_the_batch_under_hobonichi(self):
        txt = site.build_llms_txt("2026-12-15")
        block = txt.split("- [Hobonichi tracker]", 1)[1].split("- [Dot grid journals]", 1)[0]
        self.assertIn(
            "[HON restock tracker](https://stationerydropwatch.com/hobonichi-techo-2027-hon/): "
            "live stock for each tracked A5 and A6 HON book.", block)
        self.assertIn(
            "[Planner (A6) restock tracker](https://stationerydropwatch.com/hobonichi-techo-2027-planner-a6/): "
            "live stock for the English Planner Book.", block)
        for parent, slug, product in BATCH:
            name = product.split("2027 ", 1)[1]
            fmt = "Weeks Mega" if parent.endswith("mega-2027") else "Weeks"
            line = (f"- [Hobonichi {fmt} 2027 {name}](https://stationerydropwatch.com/{parent}/{slug}/): "
                    f"live stock for the {name} {fmt} design.")
            self.assertIn(line, block)
        self.assertIsNone(re.search(r"\$\s?\d", txt))
        self.assertNotIn("never sells", txt.lower())
        self.assertIn("we sell only our own planners, journals and printables", txt)

    def test_home_title_is_unchanged(self):
        title = re.search(r"<title>(.*?)</title>", site.build_index()).group(1)
        self.assertEqual(title, "Hobonichi, dot grid and ink restock tracker · Drop Watch")


if __name__ == "__main__":
    unittest.main()
