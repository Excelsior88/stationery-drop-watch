"""The public answer and its machine-readable version have the same evidence and destinations."""
import html
import json
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_site as site


def schema(doc, kind):
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S)
    return next(b for b in map(json.loads, blocks) if b.get("@type") == kind)


class InkNoticeTests(unittest.TestCase):
    def assert_carried_ink(self, checkpoint):
        # Only the early stock update has checkpoint_shops. A failed final
        # check also carries the previous ink feed, without that marker.
        stock = dict(site.stock)
        stock.pop("checkpoint_shops", None)
        if checkpoint:
            stock["checkpoint_shops"] = ["example"]
        with patch.object(site, "stock", stock), patch.object(site, "INK_CARRIED", True):
            pages = [site.build_index(), site.build_inks()[1]]
            pages.extend(doc for _, doc in site.build_ink_brand_pages())
            sold = site.build_sold_out()[1]
            for doc in [*pages, sold]:
                self.assertEqual("Ink results are pending for this update." in doc, checkpoint)
                self.assertEqual("latest ink check failed" in doc, not checkpoint)
                self.assertNotIn("checkpoint_shops", doc)
            for doc in pages:
                self.assertIn("Ink availability was last checked " + site.time_tag(site.INK_STOCK["run_finished"]), doc)
            self.assertIn("Limited inks are excluded", sold)
            self.assertNotIn("#ink-", sold)
            self.assertNotIn("Limited ink check completed", sold)
            if checkpoint:
                self.assertIn("Last full planner and notebook check", sold)

    def test_early_stock_update_keeps_prior_ink_time_without_failure(self):
        self.assert_carried_ink(checkpoint=True)

    def test_failed_ink_check_keeps_failure_warning_and_excludes_inks(self):
        self.assert_carried_ink(checkpoint=False)

    def test_fresh_ink_has_no_delay_notice(self):
        with patch.object(site, "INK_CARRIED", False):
            self.assertEqual(site.ink_delay_notice(), "")
            sold = site.build_sold_out()[1]
            self.assertIn("Limited ink check completed " + site.time_tag(site.INK_STOCK["run_finished"]), sold)
            self.assertNotIn("Limited inks are excluded", sold)


class StockAnswerTests(unittest.TestCase):
    def test_unknown_is_not_evidence_of_success_or_sellout(self):
        d = next(d for d in site.DESIGNS if d["slug"] == "starlight")
        ls = site.design_listings(d)
        self.assertGreater(len(ls), 1)
        with patch.object(site, "design_listings", return_value=ls[:2]), \
                patch.dict(ls[0], status="unknown", robots_paused=True), \
                patch.dict(ls[1], status="unknown"):
            doc = site.build_design(d)[1]
            self.assertNotIn("Last successful observation:", doc)
            self.assertIn("Check paused", doc)
            self.assertIn("Check paused", site.compare_product(site.tracker_rows([ls[0]])))
            ls[1]["status"] = "sold_out"
            partial = site.build_design(d)[1]
            answer = schema(partial, "FAQPage")["mainEntity"][0]["acceptedAnswer"]["text"]
            self.assertIn("couldn't confirm", answer)
            self.assertIn(answer, html.unescape(re.sub(r"<[^>]*>", "", partial.split('<section class="card faq"')[1].split("</section>")[0])))
            self.assertNotIn("Sold out at every shop", partial)

    def test_preorders_are_separate_from_in_stock_shop_count(self):
        d = next(d for d in site.DESIGNS if d["slug"] == "starlight")
        ls = site.design_listings(d)
        other = next(l for l in ls if l["store_id"] != ls[0]["store_id"])
        with patch.object(site, "design_listings", return_value=[ls[0], other]), \
                patch.dict(ls[0], status="in_stock"), patch.dict(other, status="preorder"):
            answer = schema(site.build_design(d)[1], "FAQPage")["mainEntity"][0]["acceptedAnswer"]["text"]
            self.assertIn("1 of 2 shops", answer)
            self.assertIn("On preorder at", answer)
            ls[0]["status"] = "sold_out"
            doc = site.build_design(d)[1]
            self.assertTrue(schema(doc, "FAQPage")["mainEntity"][0]["acceptedAnswer"]["text"].startswith("On preorder"))
            self.assertIn('<strong>On preorder at', doc)

    def test_confirmed_missing_listing_has_no_outbound_action(self):
        row = dict(site.stock["products"][0], status="unknown", gone_confirmed=True)
        for doc in (site.status_rows([row]), site.compare_product(site.tracker_rows([row]))):
            self.assertNotIn(site.E(row["url"]), doc)
            self.assertNotIn(">Check shop<", doc)
            self.assertIn("unavailable", doc.lower())

    def test_only_complete_checked_sellouts_and_matching_links(self):
        base = dict(site.INK_ROWS[0], status="sold_out")
        second = dict(base, store_id="other")
        with patch.object(site, "INK_ROWS", [base, second]), patch.dict(site.stock, products=[]), \
                patch.object(site, "INK_CARRIED", False):
            for state in ("preorder", "coming_soon", "unknown", "in_stock", "unexpected"):
                second["status"] = state
                self.assertEqual(site.sold_out_everywhere()[0], [])
            second["status"] = "sold_out"
            page = site.build_sold_out()[1]
            items = schema(page, "ItemList")["itemListElement"]
            self.assertEqual(len(items), 1)
            self.assertIn("#ink-" + base["ink_id"], items[0]["url"])
            self.assertIn('href="/' + items[0]["url"].removeprefix(site.BASE) + '"', page)
            with patch.object(site, "INK_CARRIED", True):
                self.assertEqual(site.sold_out_everywhere()[0], [])
            second["robots_paused"] = True
            self.assertEqual(site.sold_out_everywhere()[0], [])

    def test_only_sold_out_at_every_listing_qualifies(self):
        base = dict(site.stock["products"][0], status="sold_out")
        second = dict(base, store_id="other", status="coming_soon")
        with patch.dict(site.stock, products=[base, second]), patch.object(site, "INK_ROWS", []):
            self.assertEqual(site.sold_out_everywhere()[0], [])
            second["status"] = "sold_out"
            x, = site.sold_out_everywhere()[0]
            self.assertEqual(x["sold"], 2)

    def test_product_links_in_schema_are_the_visible_destinations(self):
        page = site.build_sold_out()[1]
        items = site.sold_out_everywhere()[0]
        links = schema(page, "ItemList")["itemListElement"]
        self.assertEqual(len(links), len(items))
        for item, link in zip(items, links):
            path = link["url"].removeprefix(site.BASE)
            if item["sec"] != "inks" and not site.design_page_for(item["ls"]):
                self.assertTrue(path.endswith("#" + site.product_key(item["ls"][0])), path)
            self.assertIn('href="/' + html.escape(path) + '"', page)
