"""Dec 26, 2026: Indie Tomoe River planner tracker (owner-approved 4-brand lineup).
Sterling Ink, TAKE A NOTE, Aura Estelle and Wonderland 222. See the verified catalog dated 2026-12-25."""
import json
import re
import sys
import unittest
from pathlib import Path

from listing_rows import assert_listing_rows
from urllib.parse import urlparse

from brand_tallies import expected_brand_tallies

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402
import catalog  # noqa: E402
import checker  # noqa: E402
import new_in_stock  # noqa: E402

PAGE = ROOT / "site" / "tomoe-river-planners" / "index.html"
BRANDS = ("sterling-ink", "take-a-note", "aura-estelle", "wonderland-222")
BRAND_NAMES = ["Sterling Ink", "TAKE A NOTE", "Aura Estelle", "Wonderland 222"]
SHOPS = {"sterlingink", "takeanote-official", "auraestelle", "wonderland222", "yoseka", "mlovewell", "atlas"}
NEED_VARIANT_HOSTS = {
    "sterling-ink.com",
    "take-a-note.store",
    "www.auraestelle.com",
    "yosekastationery.com",
    "wonderland222.com",
}
BLOCK = re.compile(
    r'<details class="fam-block brand-accordion" id="(brand-[a-z0-9-]+)">\s*'
    r'<summary><span class="fam-name">(.*?)</span><span class="fam-meta" data-brand-count>(.*?)</span></summary>')
DESIGNPHIL = re.compile(r"designphil|midori|traveler'?s company|plotter|papertess", re.I)
# Live checker rows may be "unknown" after a transient shop blip; that is a valid recorded status.
KNOWN_STOCK_STATUSES = set(catalog.STATUS_KEYS) | {"link_only"}


def text(path):
    return (ROOT / "site" / path).read_text()


class IndieTomoeRiverCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.canon = {c["id"]: c for c in cls.cfg["canonical"]}
        cls.rows = [(s, p) for s in cls.cfg["stores"] for p in s["products"] if p.get("section") == "tomoe"]
        cls.stock = {p["url"]: p for p in json.loads((ROOT / "data" / "stock.json").read_text())["products"]}
        cls.by_id = {s["id"]: s for s in cls.cfg["stores"]}

    def test_four_brands_and_approved_shops_only(self):
        self.assertEqual({s["id"] for s, _ in self.rows}, SHOPS)
        self.assertNotIn("baum", {s["id"] for s, _ in self.rows})
        self.assertEqual(self.by_id["takeanote-official"]["url"].rstrip("/"), "https://take-a-note.store")
        self.assertEqual(self.by_id["takenote"]["url"].rstrip("/"), "https://takenotestore.ca")
        self.assertNotEqual(self.by_id["takeanote-official"]["id"], "takenote")
        brands = {self.canon[p["canonical"]]["brand"] for _, p in self.rows}
        self.assertEqual(brands, set(BRANDS))
        for _, p in self.rows:
            c = self.canon[p["canonical"]]
            self.assertEqual(c["section"], "tomoe")
            self.assertEqual(p["section"], "tomoe")
            self.assertEqual(c["type"], "Planner")

    def test_verified_direct_counts_and_no_excluded_lines(self):
        sterling = [p for s, p in self.rows if s["id"] == "sterlingink"]
        tan = [p for s, p in self.rows if s["id"] == "takeanote-official"]
        aura = [p for s, p in self.rows if s["id"] == "auraestelle"]
        w222 = [p for s, p in self.rows if s["id"] == "wonderland222"]
        self.assertEqual(len({p["canonical"] for p in sterling}), 74)
        self.assertEqual(len({p["canonical"] for p in tan}), 9)
        self.assertEqual(len({p["canonical"] for p in aura}), 7)
        self.assertEqual(len({p["canonical"] for p in w222}), 16)
        blob = " ".join(p["url"] + " " + p["source_title"] + " " + p["label"] for _, p in self.rows)
        self.assertIsNone(DESIGNPHIL.search(blob))
        self.assertFalse(any("core-planner" in p["url"] for p in sterling))
        self.assertFalse(any("baum-kuchen" in p["url"] for _, p in self.rows))
        self.assertFalse(any("undated-weekly" in p["url"] for p in aura))

    def test_disagreeing_listings_are_tracked_per_variant(self):
        by_base = {}
        for _, p in self.rows:
            by_base.setdefault(p["url"].split("?")[0], []).append(p)
        # The 21 catalog listings whose named variants disagree on availability.
        need = [
            "https://sterling-ink.com/products/2026-2027-academic-planner-b6-horizontal-full-year-common-planner",
            "https://sterling-ink.com/products/2026-2027-pocket-daily-full-year-daily-planner",
            "https://sterling-ink.com/products/a5-daily-full-year-2027-daily-planner",
            "https://sterling-ink.com/products/a5-horizontal-compact-full-year-2027-common-planner",
            "https://sterling-ink.com/products/a5-horizontal-full-year-2027-common-planner",
            "https://sterling-ink.com/products/a5-vertical-full-year-2027-common-planner",
            "https://sterling-ink.com/products/b5-vertical-full-year-2027-common-planner",
            "https://sterling-ink.com/products/b6-horizontal-compact-full-year-2027-common-planner",
            "https://sterling-ink.com/products/b6-horizontal-full-year-2027-common-planner",
            "https://sterling-ink.com/products/b6-vertical-full-year-2027-common-planner",
            "https://sterling-ink.com/products/hardcover-a5-complete-vertical-full-year-2027-common-planner",
            "https://sterling-ink.com/products/softcover-a5-complete-horizontal-full-year-2027-common-planner",
            "https://sterling-ink.com/products/softcover-a5-complete-vertical-full-year-2027-common-planner",
            "https://sterling-ink.com/products/softcover-a6-complete-vertical-full-year-2027-common-planner",
            "https://take-a-note.store/products/2027-b6-limited-set",
            "https://wonderland222.com/products/2027-a5-weekly-planner-core-horizontal",
            "https://wonderland222.com/products/2027-a5-weekly-planner-core-stacked-weekends",
            "https://wonderland222.com/products/2027-b6-weekly-planner-core-horizontal",
            "https://wonderland222.com/products/2027-w1-weekly-planner-core-horizontal",
            "https://www.auraestelle.com/products/2027-a5-daily-magnet-planner",
            "https://yosekastationery.com/products/aura-estelle-magnet-planner-2027-daily-b6",
        ]
        self.assertEqual(len(need), 21)
        for url in need:
            rows = by_base[url]
            self.assertGreaterEqual(len(rows), 2, url)
            for p in rows:
                self.assertIn("variant_id", p, p["url"])
                self.assertEqual(p["url"].split("?variant=")[1], str(p["variant_id"]))
                self.assertIn(p["url"], self.stock)
                self.assertIn(self.stock[p["url"]]["status"], KNOWN_STOCK_STATUSES, p["url"])
        for s, p in self.rows:
            self.assertEqual(urlparse(p["url"]).netloc, urlparse(s["url"]).netloc, p["url"])
            self.assertIn(p["url"], self.stock)
            self.assertIn(self.stock[p["url"]]["status"], KNOWN_STOCK_STATUSES, p["url"])

    def test_checker_user_agent_identifies_the_agent(self):
        self.assertIn("Agent/StationeryDropWatch", checker.UA)


class IndieTomoeRiverPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = PAGE.read_text()
        cls.home = text("index.html")

    def test_page_nav_sitemap_and_homepage_title(self):
        self.assertIn("<h1>2027 Tomoe River Planner Restock Tracker</h1>", self.doc)
        self.assertIn("Indie Tomoe River planners", self.doc)
        self.assertIn('href="/tomoe-river-planners/">Tomoe River planners</a>', self.home)
        self.assertIn('id="hub-h-tomoe">Indie Tomoe River planners</h3>', self.home)
        self.assertIn("https://stationerydropwatch.com/tomoe-river-planners/</loc>", text("sitemap.xml"))
        self.assertIn("(https://stationerydropwatch.com/tomoe-river-planners/)", text("llms.txt"))
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", self.home)
        self.assertEqual(site.seo_title("Hobonichi, dot grid and ink restock tracker", home=True),
                         "Hobonichi, dot grid and ink restock tracker · Drop Watch")

    def test_single_signup_form(self):
        self.assertEqual(self.doc.count('class="signup-form kit-signup-form"'), 1)
        self.assertEqual(self.doc.count('id="alerts"'), 1)
        self.assertNotIn('id="alerts-bottom"', self.doc)
        self.assertNotIn('id="email-bottom"', self.doc)

    def test_collapsible_brand_accordions_in_owner_order(self):
        tracker = self.doc.split('id="tracker"', 1)[1]
        blocks = BLOCK.findall(tracker)
        self.assertEqual([b[1] for b in blocks], BRAND_NAMES)
        self.assertEqual([b[0] for b in blocks],
                         ["brand-sterling-ink", "brand-take-a-note", "brand-aura-estelle", "brand-wonderland-222"])
        self.assertEqual({bid: tally for bid, _, tally in blocks},
                         expected_brand_tallies(site, site.TOMOE_SLUG))
        self.assertNotRegex(tracker, r'<details class="fam-block brand-accordion"[^>]*\sopen')
        nav = re.search(r'<nav class="brand-jump" aria-label="Browse by brand">(.*?)</nav>', tracker, re.S).group(1)
        jumps = re.findall(r'data-brand-jump="(brand-[a-z0-9-]+)"', nav)
        self.assertEqual(jumps, [b[0] for b in blocks])
        inside = "".join(re.findall(r'<div class="fam-products">(.*?)\n</details>', tracker, re.S))
        rows = [p for p in site.stock["products"] if site.section_of(p) == "tomoe"]
        assert_listing_rows(self, inside, rows)
        self.assertIsNone(DESIGNPHIL.search(re.sub(r"<script.*?</script>", "", self.doc, flags=re.S)))

    def test_in_stock_before_sold_out(self):
        tracker = self.doc.split('id="tracker"', 1)[1]
        for body in re.findall(r"<tbody>(.*?)</tbody>", tracker, re.S):
            statuses = re.findall(r'data-status="([^"]+)"', body)
            ranked = [{"in_stock": 0, "preorder": 1, "coming_soon": 2, "sold_out": 3, "unknown": 4, "gone_confirmed": 4}.get(s, 9) for s in statuses]
            self.assertEqual(ranked, sorted(ranked), statuses)


def tracker_ticks(doc):
    top = doc[doc.index('id="alerts"'):doc.index("</section>", doc.index('id="alerts"'))]
    return re.findall(r'value="(\d+)" id="alerts-tag-([a-z-]+)" checked>', top)


class IndieTomoeRiverKitTagTests(unittest.TestCase):
    TAG_ID = "27864106"

    def test_tag_and_label_wiring(self):
        self.assertIn(("tomoe-river-planners", self.TAG_ID, "Tomoe River planners"), site.KIT_TAGS)
        self.assertEqual(site.SECTION_KIT_TAG["tomoe"], "tomoe-river-planners")
        self.assertEqual(site.SIGNUP_LABELS["tomoe"], "Get an email when Tomoe River planners restock")
        self.assertEqual(len({t[1] for t in site.KIT_TAGS}), len(site.KIT_TAGS))

    def test_tracker_page_ticks_only_its_own_tag_and_every_box_offers_it(self):
        doc = PAGE.read_text()
        self.assertIn("Get an email when Tomoe River planners restock", doc)
        self.assertEqual(tracker_ticks(doc), [(self.TAG_ID, "tomoe-river-planners")])
        home = text("index.html")
        self.assertIn(f'value="{self.TAG_ID}" id="alerts-tag-tomoe-river-planners" checked>', home)
        self.assertNotIn("instant:tomoe-river-planners", doc)
        self.assertNotIn("instant:tomoe-river-planners", home)

    def test_other_trackers_do_not_tick_tomoe(self):
        for page in ("everyday-notebooks", "field-notes-restock-tracker", "hobonichi-restock-tracker"):
            doc = text(f"{page}/index.html")
            self.assertNotIn(self.TAG_ID, [t for t, _ in tracker_ticks(doc)], page)

    def test_subscribe_and_prefs_map_the_tag_and_its_instant_mirror(self):
        js = (ROOT / "site/functions/api/subscribe.js").read_text()
        self.assertIn(f'"{self.TAG_ID}": "Tomoe River planners"', js)
        self.assertIn(f'"{self.TAG_ID}": "tomoe-river-planners"', js)
        prefs = (ROOT / "site/functions/api/email-prefs.js").read_text()
        tags = (ROOT / "site/functions/api/_sdw-tags.js").read_text()
        self.assertIn("TRACKER_TAGS", prefs)
        self.assertIn(f'"{self.TAG_ID}": "tomoe-river-planners"', tags)

    def test_alert_hold_is_lifted(self):
        self.assertNotIn("tomoe", new_in_stock.ALERT_HOLD_SECTIONS)
        self.assertEqual(new_in_stock.ALERT_HOLD_SECTIONS, ())

    def test_privacy_names_tomoe_river_planners(self):
        doc = text("privacy/index.html")
        self.assertIn("everyday notebooks, Field Notes, Tomoe River planners", doc)
        self.assertIn("Tomoe River planners", site.LIST_LINE)


if __name__ == "__main__":
    unittest.main()
