"""Audit follow-ups, Nov 28, 2026 (owner t2151u): Archer and Olive size filter, cleaner displayed
shop titles, and the longer /privacy/ page.

Titles are cleaned for display only. The checker keeps the shop's exact title and status, and
nothing here changes a row's status, URL or key.
"""
import html
import json
import re
import unittest
from pathlib import Path

import scripts.build_site as site

ROOT = Path(__file__).resolve().parents[1]
RAW_STOCK = json.loads((ROOT / "data" / "stock.json").read_text())
AO_SLUG = "archer-and-olive-dot-grid-journal"


def text_of(doc):
    doc = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", doc)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", doc)).split())


def ao_doc():
    for g in site.GROUPS:
        if g["slug"] == AO_SLUG:
            return site.build_group(g, None)[1]
    raise AssertionError("Archer and Olive group not found")


class DotGridSizeTests(unittest.TestCase):
    def dg(self, label, title="", typ="Dot grid notebook"):
        return {"type": typ, "label": label, "title": title, "canonical": ""}

    def test_short_codes_get_plain_labels(self):
        cases = {
            "Storybook in Navy · letter white dot grid": "Letter",
            "Notebook · LS: 160 Pages": "Letter",
            "Majestic Skies · square dot grid": "Square",
            "Notebook · SQ: 160 Pages / Dot Grid": "Square",
            "Notebook · 8x8: 160 Pages": "Square",
            "Notebook · 8X8: 160 Pages": "Square",
            "Winter Train · TN dot grid": "TN",
            "Notebook · TN: 144 Pages": "TN",
            "Winter Train · pocket dot grid": "Pocket",
            "Notebook · PS: 112 Pages": "Pocket",
        }
        for label, want in cases.items():
            self.assertEqual(site.listing_size(self.dg(label)), want, label)

    def test_paper_sizes_still_win_and_unknown_stays_blank(self):
        self.assertEqual(site.listing_size(self.dg("Songbird · A5 dot grid")), "A5")
        self.assertEqual(site.listing_size(self.dg("Songbird · B6 dot grid")), "B6")
        self.assertEqual(site.listing_size(self.dg("Bullet Journal Edition 2 · Black")), "")

    def test_hobonichi_size_logic_is_untouched(self):
        # The new labels apply to dot grid listings only.
        for typ in ("Book", "Cover", "HON"):
            self.assertEqual(site.listing_size({"type": typ, "label": "Pocket TN SQ LS letter square", "title": "", "canonical": ""}), "")
        self.assertEqual(site.listing_size({"type": "Weeks", "label": "Weeks · Pocket", "title": ""}), "Weeks")
        self.assertEqual(site.listing_size({"type": "Book", "label": "Original A6 book", "title": ""}), "A6")
        extra = {"Letter", "Square", "TN", "Pocket"}
        for p in site.stock["products"]:
            if not (p.get("type") or "").startswith("Dot grid"):
                self.assertNotIn(site.listing_size(p), extra, p["url"])

    def test_ao_page_lists_every_size_and_tags_every_row(self):
        doc = ao_doc()
        select = re.search(r'<select data-filter="size">(.*?)</select>', doc).group(1)
        options = re.findall(r'<option value="([^"]*)">', select)
        for want in ("A5", "B6", "B5", "Letter", "Square", "TN", "Pocket"):
            self.assertIn(want, options)
        tagged = re.findall(r'<tr data-store="archerolive"[^>]*data-size="([^"]*)"', doc)
        self.assertTrue(tagged)
        self.assertEqual([s for s in tagged if not s], [], "every Archer and Olive row should name a size")
        for s in set(tagged):
            self.assertIn(s, options)


class DisplayTitleTests(unittest.TestCase):
    def test_leading_preview_is_removed(self):
        self.assertEqual(site.display_title("PREVIEW - Hobonichi 2027 - English Weeks - Colors: Midnight Blue"),
                         "Hobonichi 2027 - English Weeks - Colors: Midnight Blue")
        self.assertEqual(site.display_title("Preview: Hobonichi 2027 A6 Cover"), "Hobonichi 2027 A6 Cover")

    def test_stray_stock_words_are_removed(self):
        cases = {
            "Diamine Inkvent Calendar 2026 - 25 Ink Gift Set - Burgundy Edition In Stock": "Diamine Inkvent Calendar 2026 - 25 Ink Gift Set - Burgundy Edition",
            "Stag | Notebook · B6: 112 Pages / Dot Grid / In Stock - Ships Now": "Stag | Notebook · B6: 112 Pages / Dot Grid",
            "Stag | Notebook · B6: 112 Pages - In Stock - Ships Now": "Stag | Notebook · B6: 112 Pages",
            "Winter Train | Notebook · A5 / Preorder Only - Ships Mid February": "Winter Train | Notebook · A5 / Ships Mid February",
            "Winter Train | Notebook · A5 / Pre-Order Only - Ships Mid February": "Winter Train | Notebook · A5 / Ships Mid February",
            "Some Notebook A5 Pre-Order": "Some Notebook A5",
            "Some Notebook A5 [PRE-ORDER]": "Some Notebook A5",
            "Some Notebook A5 [SOLD OUT]": "Some Notebook A5",
        }
        for raw, want in cases.items():
            self.assertEqual(site.display_title(raw), want, raw)

    def test_real_title_words_stay(self):
        for t in ("Hobonichi Techo 2027 English Original Book",
                  "Preview Edition Notebook",
                  "Stock Photo Journal",
                  "Planner Preorder Edition Notebook"):
            self.assertEqual(site.display_title(t), t)

    def test_built_pages_show_no_preview_prefix_but_data_keeps_the_raw_title(self):
        name = "Hobonichi 2027 - English Weeks - Colors: Midnight Blue"
        self.assertEqual(site.display_title("PREVIEW - " + name), name)
        raw = {p["url"]: p.get("title") for p in RAW_STOCK["products"]}
        public = json.loads((ROOT / "site/data/stock.json").read_text())
        self.assertEqual({p["url"]: p.get("title") for p in public["products"]},
                         {p["url"]: raw[p["url"]] for p in site.stock["products"]})
        weeks = next(g for g in site.GROUPS if g["slug"] == "hobonichi-weeks-2027")
        doc = site.build_group(weeks, None)[1]
        self.assertNotRegex(text_of(doc), r"\bPREVIEW - ")

    def test_cleaning_never_changes_status_url_or_row_count(self):
        raw = {p["url"]: p for p in RAW_STOCK["products"]}
        for p in site.stock["products"]:
            self.assertIn(p["url"], raw)
            self.assertEqual(p["status"], raw[p["url"]]["status"], p["url"])
            self.assertEqual(p["store_id"], raw[p["url"]]["store_id"], p["url"])
            self.assertEqual(p.get("canonical"), raw[p["url"]].get("canonical"), p["url"])


class PrivacyPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = site.build_privacy()
        cls.text = text_of(cls.doc)

    def test_dated_and_in_the_sitemap(self):
        self.assertIn("updated Dec 31, 2026", self.text)
        self.assertEqual(site.STATIC_LASTMOD["privacy/"], "2026-12-31")

    def test_new_sections_exist(self):
        for heading in ("Email you send us", "How long we keep it", "If you are in the EU, UK or similar places",
                        "California residents", "Children", "Changes to this notice"):
            self.assertRegex(self.doc, rf"<h2[^>]*>{re.escape(heading)}</h2>")

    def test_names_proton_and_the_llc(self):
        self.assertIn("Proton Mail", self.text)
        self.assertIn("Proton AG", self.text)
        self.assertIn("proton.me/legal/privacy", self.doc)
        self.assertIn("Stationery Drop Watch LLC, a Michigan limited liability company", self.text)

    def test_eu_uk_and_california_rights(self):
        for phrase in ("Your consent", "Our legitimate interests", "withdraw your consent",
                       "local data protection authority", "We do not sell personal information",
                       "do not share it for cross-context behavioral advertising",
                       "do not use or disclose sensitive personal information",
                       "We don't make decisions about you by automated means"):
            self.assertIn(phrase.lower(), self.text.lower(), phrase)

    def test_children_stay_13_plus(self):
        self.assertIn("The site and alerts are for people 13 and older.", self.text)
        self.assertIn("under 13", self.text)
        self.assertIn("COPPA", self.text)

    def test_retention_matches_what_the_site_already_says(self):
        self.assertNotIn("buttondown", self.text.lower())  # Dec 8: move to Kit finished, old list deleted
        self.assertIn("until you unsubscribe", self.text)
        self.assertIn("for 7 days", self.text)
        self.assertIn("previous six months", self.text)

    def test_only_known_numbers_appear_in_the_new_sections(self):
        new = self.text.split("How long we keep it", 1)[1].split("Links to other sites", 1)[0]
        allowed = {"1", "3", "7", "8", "30", "31", "13", "2026"}  # 1 day token TTL, 3 requests per hour, 1 hour HMAC, Dec 7 and 8, 7 days, 30/31 days, age 13, year
        for n in re.findall(r"\b\d+\b", new):
            self.assertIn(n, allowed, f"unexpected number {n!r} in the new privacy text")

    def test_no_forbidden_names_and_no_affiliate_claims_reversed(self):
        self.assertNotRegex(self.text, re.compile(r"midori|traveler'?s company|designphil|bullet journal", re.I))
        self.assertIn(site.AFFILIATE_POLICY, self.text)
        self.assertNotIn("We don't use affiliate links on Stationery Drop Watch.", self.text)
        self.assertIn("This site doesn't set its own cookies and doesn't run ad trackers.", self.text)


if __name__ == "__main__":
    unittest.main()
