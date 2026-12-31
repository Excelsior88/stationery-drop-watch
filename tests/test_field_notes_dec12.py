"""Field Notes tracker (Dec 12, 2026, owner t3038u and t3041s13725). See docs/field-notes-tracker-2026-12-12.md."""
import json
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402
import new_in_stock  # noqa: E402

SHOPS = {"atlas", "jennibick", "wonder", "penboutique", "mlovewell", "hunterpaper", "papermouse", "zakkajoy",
         "greenstar", "takenote", "bosc"}  # the 10 shops on Field Notes' retail locator, plus Bosc
NOT_IN_V1 = {"dromgooles", "journalshop", "presentandcorrect"}
PAGE = ROOT / "site" / "field-notes-restock-tracker" / "index.html"


class FieldNotesCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.canon = {c["id"]: c for c in cls.cfg["canonical"]}
        cls.rows = [(s, p) for s in cls.cfg["stores"] for p in s["products"] if p.get("section") == "fieldnotes"]
        cls.stock = {p["url"]: p for p in json.loads((ROOT / "data" / "stock.json").read_text())["products"]}

    def test_exactly_the_approved_shops(self):
        self.assertEqual({s["id"] for s, _ in self.rows}, SHOPS)
        self.assertFalse({s["id"] for s, _ in self.rows} & NOT_IN_V1)

    def test_rows_are_shopify_listings_on_each_shops_own_host(self):
        for s, p in self.rows:
            self.assertEqual(urlparse(p["url"]).netloc, urlparse(s["url"]).netloc, p["url"])
            self.assertRegex(urlparse(p["url"]).path, r"^/products/[a-z0-9-]+$", p["url"])
            if "?variant=" in p["url"]:
                self.assertEqual(p["url"].split("?variant=")[1], str(p["variant_id"]))
            else:
                self.assertNotIn("variant_id", p)
            c = self.canon[p["canonical"]]
            self.assertEqual((c["brand"], c["section"]), ("field-notes", "fieldnotes"))
            self.assertIn(c["fold"], dict(site.FIELDNOTES_FOLDS))
            self.assertTrue(p["label"])
            self.assertNotRegex(p["url"] + p["source_title"], r"(?i)midori|traveler|designphil|pencil|\bpens?\b")
            self.assertIn(p["url"], self.stock)  # checked once before merge (first observation)

    def test_every_canonical_has_rows_and_a_category(self):
        used = {p["canonical"] for _, p in self.rows}
        fn = [c["id"] for c in self.cfg["canonical"] if c.get("section") == "fieldnotes"]
        self.assertEqual(set(fn), used)
        self.assertEqual({self.canon[c]["fold"] for c in fn}, {"quarterly", "series", "core"})

    def test_bosc_is_a_partner_and_lists_first_within_a_status(self):
        self.assertIn("bosc", site.PRIORITY_SHOPS)
        doc = PAGE.read_text()
        for body in re.findall(r"<tbody>(.*?)</tbody>", doc, re.S):
            ins = re.findall(r'<tr data-store="([^"]+)" data-status="in_stock"', body)
            if "bosc" in ins:
                self.assertEqual(ins[0], "bosc")


class FieldNotesPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = PAGE.read_text()

    def test_category_accordions_start_closed_with_counts_and_jump_links(self):
        blocks = re.findall(r'<details class="fam-block brand-accordion" id="(fold-[a-z]+)">\s*<summary><span class="fam-name">([^<]+)</span><span class="fam-meta" data-brand-count>([^<]+)</span>', self.doc)
        self.assertEqual([(b, site.html.unescape(n)) for b, n, _ in blocks],
                         [("fold-quarterly", "Quarterly & Limited Editions"), ("fold-series", "Special Series"), ("fold-core", "Core Editions")])
        for _, _, tally in blocks:
            self.assertRegex(tally, r"^\d+ of \d+ in stock")
        self.assertEqual(re.findall(r'data-brand-jump="(fold-[^"]+)"', self.doc), [b for b, _, _ in blocks])
        self.assertNotIn('brand-accordion" open', self.doc)
        self.assertIn('<nav class="brand-jump" aria-label="Browse by category">', self.doc)
        self.assertNotIn('class="card group-fold"', self.doc)  # every product sits inside its category block

    def test_every_field_notes_row_is_on_the_page(self):
        rows = [p for p in site.stock["products"] if site.section_of(p) == "fieldnotes"]
        for p in rows:
            href = 'href="' + site.E(p["url"]) + '"'
            if p.get("gone_confirmed"):
                self.assertNotIn(href, self.doc)
                name = site.E(p.get("title") or p["label"])
                matches = re.findall(r'<tr data-store="' + re.escape(p["store_id"]) +
                                  r'" data-status="gone_confirmed"[^>]*>(.*?)</tr>', self.doc, re.S)
                self.assertTrue(any(name in row and "Listing unavailable" in row and
                                    "href=" not in row for row in matches), p["url"])
            else:
                self.assertIn(href, self.doc)
        self.assertEqual(self.doc.count('<section class="compare group-sec"'), len({p["canonical"] for p in rows}))

    def test_site_wide_links(self):
        home = (ROOT / "site" / "index.html").read_text()
        self.assertIn('<a href="/field-notes-restock-tracker/">Field Notes</a>', home)  # Trackers dropdown
        self.assertIn('id="hub-h-fieldnotes">Field Notes</h3>', home)
        self.assertIn("https://stationerydropwatch.com/field-notes-restock-tracker/</loc>", (ROOT / "site" / "sitemap.xml").read_text())
        self.assertIn("(https://stationerydropwatch.com/field-notes-restock-tracker/)", (ROOT / "site" / "llms.txt").read_text())
        self.assertIn('field-notes-restock-tracker/">Field Notes memo books</a>', (ROOT / "site" / "about" / "index.html").read_text())
        self.assertIn("On a separate Field Notes page", home)
        self.assertIn("/field-notes-restock-tracker  /field-notes-restock-tracker/  301", (ROOT / "cloudflare" / "_redirects").read_text())

    def test_no_prices_on_the_page(self):
        text = re.sub(r"<script.*?<\/script>", "", self.doc, flags=re.S)
        self.assertNotRegex(text, r"[$£€]\s?\d")

    def test_collector_resources_card_links_the_fan_archive(self):
        self.assertIn('<section class="card" id="collector-resources">', self.doc)
        self.assertIn("<h2>Collector Resources</h2>", self.doc)
        self.assertIn(
            '<a href="https://fncarchive.com/" target="_blank" rel="noopener noreferrer">FN Collectors Archive</a>',
            self.doc,
        )
        self.assertIn(
            "A free, fan-run Field Notes catalogue where collectors can log editions they own, "
            "keep a wishlist, and match trades for older or sold-out releases.",
            self.doc,
        )
        faq_at = self.doc.find('id="faq"')
        card_at = self.doc.find('id="collector-resources"')
        more_at = self.doc.find("More restock pages")
        self.assertTrue(0 <= faq_at < card_at < more_at)
        self.assertEqual(self.doc.count("kit-signup-form"), 1)
        self.assertEqual(self.doc.count("https://fncarchive.com/"), 1)


class FieldNotesAlertHoldTests(unittest.TestCase):
    EVENTS = [{"at": "2026-12-13T00:00:00+00:00", "store_id": "atlas", "label": "x", "from": "sold_out", "to": "in_stock", "url": "u1", "section": "fieldnotes"},
              {"at": "2026-12-13T00:00:00+00:00", "store_id": "atlas", "label": "y", "from": "sold_out", "to": "in_stock", "url": "u2", "section": "everyday"}]

    def test_field_notes_restocks_reach_the_webhook_now_that_the_kit_tag_exists(self):
        # Hold lifted Dec 12, 2026 (owner t3046u): Kit tag field-notes (27299974) and the box alert routing handle "fieldnotes".
        self.assertNotIn("fieldnotes", new_in_stock.ALERT_HOLD_SECTIONS)
        self.assertEqual(new_in_stock.ALERT_HOLD_SECTIONS, ())
        out = new_in_stock.fresh_in_stock([], self.EVENTS)
        self.assertEqual([(c["url"], c["section"]) for c in out], [("u1", "fieldnotes"), ("u2", "everyday")])

    def test_the_hold_mechanism_still_works_for_a_future_section(self):
        old = new_in_stock.ALERT_HOLD_SECTIONS
        new_in_stock.ALERT_HOLD_SECTIONS = ("fieldnotes",)
        try:
            self.assertEqual([c["url"] for c in new_in_stock.fresh_in_stock([], self.EVENTS)], ["u2"])
        finally:
            new_in_stock.ALERT_HOLD_SECTIONS = old


if __name__ == "__main__":
    unittest.main()
