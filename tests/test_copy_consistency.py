"""Copy and metadata stay tied to tracker scope, not to a stale shop count or a narrow slug.

Shop totals are derived from data/stock.json. The default share-image alt describes the
Hobonichi card and does not repeat a shop count, because that image is reused on pages
whose totals differ and the artwork itself has no count.
"""
import html
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

ALT_RE = re.compile(r'(?:og:image:alt|twitter:image:alt)" content="([^"]*)"')
SHOP_COUNT_RE = re.compile(r"\d+\s+shops?")


def alts(doc):
    return [html.unescape(v) for v in ALT_RE.findall(doc)]


def plain(doc):
    return html.unescape(doc)


class ShareImageAltTests(unittest.TestCase):
    def test_default_alt_names_every_tracker_and_the_card_shop_count(self):
        self.assertIn("Hobonichi", site.OG_ALT)
        self.assertIn("dot grid journals", site.OG_ALT)
        self.assertNotIn("Traveler", site.OG_ALT)
        self.assertNotIn("MIDORI", site.OG_ALT)
        self.assertIn(site.CHECK_FREQ, site.OG_ALT)
        title = site.seo_title("Hobonichi, dot grid and ink restock tracker", home=True)  # the home title keeps its short suffix
        self.assertLessEqual(len(title), 60)
        self.assertIn("dot grid", title)
        # Since Nov 22, 2026 the default card prints "We check N shops for you" (owner request), so the alt says
        # the same number the image shows, and that number must still be the site-wide total.
        self.assertEqual(site.OG_SHOPS, site.N_STORES, "re-run scripts/brand/make_og.py")
        self.assertIn(f"We check {site.OG_SHOPS} shops for you", site.OG_ALT)
        self.assertIn("limited-edition inks", site.OG_ALT)
        # The year 2027 contains the digits of a shop total. Match the Hobonichi count only as its own number.
        if site.N_HOBO != site.N_STORES:
            self.assertNotRegex(site.OG_ALT, rf"(?<!\d){site.N_HOBO}(?!\d)")

    def test_pages_that_share_the_default_card_use_that_alt(self):
        pages = {
            "home": site.build_index(),
            "hobonichi tracker": site.build_hobo_tracker(),
            "about": site.build_about(),
            "404": site.build_404(),
            "calendar": site.build_hobonichi(),
        }
        for name, doc in pages.items():
            found = alts(doc)
            self.assertTrue(found, name)
            self.assertTrue(all(a == site.OG_ALT for a in found), (name, found))
            self.assertIn(site.OG_IMAGE, doc)
            self.assertNotIn("across 13 shops", doc)
            self.assertNotIn(f"across {site.N_HOBO} shops", plain(doc))

    def test_hobonichi_page_copy_still_uses_the_derived_hobonichi_shop_count(self):
        doc = plain(site.build_hobo_tracker())
        self.assertIn(f"at {site.N_HOBO} shops", doc)
        self.assertNotIn("Which shops do you check?", doc)
        self.assertIn("Which shops do you check?", site.build_index())
        faq = site.faq_block(only=site.HUB_FAQ)[1]
        shops = next(q for q in faq["mainEntity"] if q["name"] == "Which shops do you check?")
        text = shops["acceptedAnswer"]["text"]
        self.assertIn(f"{site.N_STORES} shops across all trackers", text)
        self.assertIn(f"Hobonichi: {site.N_HOBO} shops", text)
        self.assertIn("counted once in the total", text)

    def test_section_cards_keep_their_own_count_free_alts(self):
        oe = {}
        for key, expected_image in (
            ("dotgrid", site.OG_DOTGRID),
        ):
            group = next(g for g in site.GROUPS if g.get("section") == key)
            _fname, doc = site.build_group(group, oe)
            found = alts(doc)
            self.assertTrue(found)
            self.assertTrue(all(a == group["og_alt"] for a in found))
            self.assertNotRegex(group["og_alt"], SHOP_COUNT_RE)
            self.assertIn(expected_image, doc)
            design = next(d for d in site.DESIGNS if d["parent"] == group["slug"])
            _df, ddoc = site.build_design(design, oe)
            self.assertTrue(all(a == group["og_alt"] for a in alts(ddoc)))


class ShopCountDefinitionTests(unittest.TestCase):
    def test_sitewide_total_is_distinct_stores_not_the_sum_of_sections(self):
        products = site.stock["products"]
        # Link-only shops are counted too while COUNT_LINK_ONLY_IN_SHOP_TOTALS is True (the wording owner chose to keep).
        extra = {r["store_id"] for r in site.LINK_ROWS} if site.COUNT_LINK_ONLY_IN_SHOP_TOTALS else set()
        distinct = {p["store_id"] for p in products} | extra
        self.assertEqual(site.N_STORES, len(distinct))
        self.assertEqual(site.N_HOBO, site.N_SEC["hobonichi"])
        self.assertEqual(site.N_HOBO, len({p["store_id"] for p in products if site.section_of(p) == "hobonichi"}
                                          | {r["store_id"] for r in site.LINK_ROWS if site.section_of(r) == "hobonichi"} & extra))
        self.assertGreaterEqual(sum(site.N_SEC.values()), site.N_STORES)
        # Current catalog overlaps (a shop can sell more than one brand). The total must not add those twice.
        self.assertGreater(sum(site.N_SEC.values()), site.N_STORES)
        self.assertEqual(len(site.NAV_TRACKERS), 1 + len(site.LIVE) + (1 if site.INK_LIVE else 0))  # + limited inks tracker


class HeroAndScopeTests(unittest.TestCase):
    def test_home_counts_trackers_only_and_points_at_the_other_resources(self):
        doc = plain(site.build_index())
        self.assertIn(site.tracker_count_label(), doc)
        self.assertIn(f"{site.N_STORES} shops", doc)
        self.assertIn("More on the site:", doc)
        self.assertIn("2027 calendar", doc)
        self.assertIn('href="/guides/"', site.build_index())
        self.assertIn('href="/shop/"', site.build_index())
        self.assertNotIn(f"{len(site.NAV_TRACKERS) + len(site.NAV)} restock", doc)
        self.assertNotIn("refills and limited editions", doc)
        # Nov 23: the takedown notice card left the homepage; the notice page itself stays live.
        self.assertEqual(site.build_index().count("/travelers-company-limited-edition/"), 0)
        self.assertNotIn("/midori-md-limited-edition/", site.build_index())

    def test_dot_grid_page_names_every_maker_and_keeps_the_legacy_url(self):
        group = next(g for g in site.GROUPS if g.get("section") == "dotgrid")
        self.assertEqual(group["slug"], "dot-grid-journal-restock-tracker")
        self.assertEqual(site.REDIRECTS["archer-and-olive-bullet-journal"], site.AO_SLUG + "/")
        _fname, doc = site.build_group(group, {})
        text = plain(doc)
        self.assertIn("https://stationerydropwatch.com/dot-grid-journal-restock-tracker/", doc)
        self.assertIn("<h1>Dot grid journal restock tracker</h1>", doc)
        self.assertNotIn("<h1>Archer and Olive", doc)
        for name in ("Archer and Olive", "Leuchtturm1917", "Scribbles That Matter", "Notebook Therapy"):
            self.assertIn(name, text)
        self.assertIn("dot grid refills", text)
        self.assertIn("Dot grid journals", text)  # nav and breadcrumb
        # Our heading and intro say "dot grid". A maker's own product name may still say Bullet Journal.
        lede = re.search(r'<p class="lede">(.*?)</p>', text, re.S).group(1)
        self.assertNotIn("bullet journal", lede.lower())
        self.assertIn(site.OG_DOTGRID_ALT, alts(doc))




class FollowIconTests(unittest.TestCase):
    def test_follow_page_uses_the_real_marks_in_one_color(self):
        doc = site.build_follow()[1]
        self.assertEqual(doc.count("<svg"), len(site.SOCIALS))
        self.assertEqual(doc.count('aria-hidden="true" focusable="false"'), len(site.SOCIALS))
        self.assertEqual(doc.count('fill="currentColor"'), len(site.SOCIALS))
        self.assertNotIn(">IG<", doc)
        self.assertNotIn(">r/<", doc)
        for name in site.SOCIAL_GLYPHS:
            self.assertIn(f"<h2 class=\"h3\">{name}</h2>", doc)
            self.assertIn(f"Follow on {name}", doc)
            self.assertIn(site.SOCIAL_GLYPHS[name][:24], doc)
        for brand in ("#000000", "#1877F2", "#E4405F", "#FF4500", "#BD081C"):
            self.assertNotIn(brand, doc)


if __name__ == "__main__":
    unittest.main()
