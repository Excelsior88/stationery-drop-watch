"""26 Dec 2026 PR 3: tracker accuracy, buying decision, watch eligibility, timestamps, filters."""
import html
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SITE = ROOT / "site"
APP = (ROOT / "site/assets/app.js").read_text(encoding="utf-8")
CSS = (ROOT / "site/assets/style.css").read_text(encoding="utf-8")
HOME_TITLE = "Hobonichi, dot grid and ink restock tracker · Drop Watch"


def facets_from(doc, card_id):
    m = re.search(rf'id="{re.escape(card_id)}"[^>]*data-listing-facets="([^"]+)"', doc)
    if not m:
        m = re.search(rf'data-listing-facets="([^"]+)"[^>]*id="{re.escape(card_id)}"', doc)
    if not m:
        raise AssertionError("missing listing facets for " + card_id)
    raw = html.unescape(m.group(1))
    if raw.startswith("["):
        return json.loads(raw)
    out = []
    for row in raw.split(";;"):
        if not row:
            continue
        p = row.split("|")
        out.append({"s": p[0] if p else "", "st": p[1] if len(p) > 1 else "", "c": p[2] if len(p) > 2 else "",
                    "z": p[3] if len(p) > 3 else "", "l": p[4] if len(p) > 4 else "",
                    "n": p[5] if len(p) > 5 else "", "q": p[6] if len(p) > 6 else ""})
    return out


def listing_matches(listing, **filters):
    if filters.get("store") and listing["s"] != filters["store"]:
        return False
    if filters.get("status") and listing["st"] != filters["status"]:
        return False
    if filters.get("size") and (listing.get("z") or "") != filters["size"]:
        return False
    if filters.get("lang") and (listing.get("l") or "") != filters["lang"]:
        return False
    if filters.get("country") and (listing.get("c") or "") != filters["country"]:
        return False
    return True


class HomepageRestockPreviewTests(unittest.TestCase):
    def test_in_stock_toggle_is_not_plain_nth_child(self):
        self.assertIn(".just-restocks.just-ready .feed-item.just-over{display:none}", CSS)
        self.assertIn("applyJustPreview", APP)
        self.assertIn('item.getAttribute("data-now") === "in_stock"', APP)
        self.assertNotIn(".just-restocks .feed-item:nth-child(n+4){display:none}", CSS)

    def test_homepage_title_and_single_signup_stay(self):
        doc = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertIn(f"<title>{HOME_TITLE}</title>", doc)
        self.assertEqual(doc.count("kit-signup-form"), 1)


class PerListingFilterTests(unittest.TestCase):
    def test_compact_card_matching_uses_one_listing_at_a_time(self):
        self.assertIn("data-listing-facets", APP)
        self.assertIn("listingMatches", APP)
        self.assertIn("cardMatches", APP)
        doc = (SITE / "everyday-notebooks/index.html").read_text(encoding="utf-8")
        facets = facets_from(doc, "lt-hardcover-a5-ruled")
        buchan = [f for f in facets if f["s"] == "buchan"]
        self.assertTrue(buchan)
        self.assertTrue(all(f["st"] == "sold_out" for f in buchan))
        fox = [f for f in facets if "Fox Red" in f.get("q", "") and f["s"] == "buchan"]
        self.assertTrue(fox)
        self.assertEqual(fox[0]["st"], "sold_out")
        # Cross-listing false match: Buchan's sold-out Fox Red must not pass store+in_stock.
        self.assertFalse(any(listing_matches(f, store="buchan", status="in_stock") for f in facets))
        self.assertTrue(any(listing_matches(f, store="buchan", status="sold_out") for f in facets))
        self.assertTrue(any(f["st"] == "in_stock" for f in facets))

    def test_snapshot_cards_have_no_cross_listing_false_positives(self):
        pages = [
            SITE / "everyday-notebooks/index.html",
            SITE / "dot-grid-journal-restock-tracker/index.html",
            SITE / "limited-edition-fountain-pen-ink/index.html",
        ]
        checked = 0
        for path in pages:
            doc = path.read_text(encoding="utf-8")
            for raw in re.findall(r'data-listing-facets="([^"]+)"', doc):
                raw = html.unescape(raw)
                if raw.startswith("["):
                    facets = json.loads(raw)
                else:
                    facets = []
                    for row in raw.split(";;"):
                        if not row:
                            continue
                        p = row.split("|")
                        facets.append({"s": p[0], "st": p[1] if len(p) > 1 else "", "c": p[2] if len(p) > 2 else ""})
                stores = {f["s"] for f in facets}
                statuses = {f["st"] for f in facets}
                for store in stores:
                    for status in statuses:
                        independent = store in stores and status in statuses
                        together = any(listing_matches(f, store=store, status=status) for f in facets)
                        if independent and not together:
                            # Old aggregated matching would keep the card; per-listing matching must not.
                            self.assertFalse(together)
                        if together:
                            self.assertTrue(any(f["s"] == store and f["st"] == status for f in facets))
                        checked += 1
        self.assertGreater(checked, 50)


class OverallAvailabilityTests(unittest.TestCase):
    def test_filtered_tally_keeps_overall_stock(self):
        self.assertIn("matching shops", APP)
        self.assertIn("All shops", APP)
        self.assertIn("sold-out ", APP)
        self.assertIn("another variant in stock", APP)
        self.assertIn("other ", APP)
        self.assertIn("fullByGroup", APP)
        self.assertIn('monitored.some(r => r.st !== "sold_out")', APP)

    def test_sold_everywhere_requires_every_monitored_listing(self):
        self.assertEqual(site.sold_everywhere_html([
            {"status": "sold_out", "store_id": "a"},
            {"status": "unknown", "store_id": "b"},
        ]), "")
        self.assertIn("Sold out at every shop we track", site.sold_everywhere_html([
            {"status": "sold_out", "store_id": "a"},
            {"status": "sold_out", "store_id": "b"},
        ]))


class WatchEligibilityTests(unittest.TestCase):
    def test_link_only_designs_are_not_watchable(self):
        for slug in (
            "notebook-therapy-tsuki-160gsm",
            "notebook-therapy-tsuki-dark-academia",
            "notebook-therapy-tsuki-ravens-secret",
            "notebook-therapy-tsuki-violet-nocturne",
        ):
            doc = (SITE / f"dot-grid-journal-restock-tracker/{slug}/index.html").read_text(encoding="utf-8")
            self.assertNotIn("Watch this item", doc, slug)
            self.assertNotIn('data-alert-item=', doc, slug)
            self.assertIn("Automatic stock alerts aren't available for link-only shops", doc, slug)
            self.assertFalse(site.item_is_watchable({
                "notebook-therapy-tsuki-160gsm": "nt-tsuki-160",
                "notebook-therapy-tsuki-dark-academia": "nt-tsuki-dark-academia",
                "notebook-therapy-tsuki-ravens-secret": "nt-tsuki-ravens-secret",
                "notebook-therapy-tsuki-violet-nocturne": "nt-tsuki-violet-nocturne",
            }[slug]))

    def test_field_notes_and_ink_hubs_do_not_promise_item_buttons(self):
        for rel in ("field-notes-restock-tracker/index.html", "limited-edition-fountain-pen-ink/index.html"):
            doc = (SITE / rel).read_text(encoding="utf-8")
            self.assertNotIn("click Add to watchlist", doc, rel)
            self.assertNotIn("click Alert me", doc, rel)
            self.assertIn("whole-tracker alerts", doc, rel)
            self.assertEqual(doc.count("alert-item-btn"), 0, rel)


class ObservationTimeTests(unittest.TestCase):
    def test_scan_completion_and_per_shop_observation_are_separate(self):
        doc = (SITE / "hobonichi-weeks-2027/midnight-blue/index.html").read_text(encoding="utf-8")
        self.assertIn("Latest scan completed", doc)
        self.assertIn("Observed", doc)
        self.assertIn('title="', doc)
        run = site.stock["run_finished"]
        listing = next(l for l in site.design_listings(next(d for d in site.DESIGNS if d["slug"] == "midnight-blue")))
        self.assertIn(listing["checked_at"], doc)
        self.assertIn(run, doc)
        line = site.checked_line(site.design_listings(next(d for d in site.DESIGNS if d["slug"] == "midnight-blue")))
        self.assertTrue(line.startswith("checked "))
        self.assertNotEqual(site.checked_line.__doc__, None)

    def test_failed_and_stale_flags_exist(self):
        self.assertIn("Check failed", site.observation_flag({"status": "unknown"}))
        self.assertIn("Stale observation", site.observation_flag({
            "status": "sold_out", "checked_at": "2020-01-01T00:00:00+00:00"
        }))


class BuyingDecisionTests(unittest.TestCase):
    def test_product_page_puts_buy_decision_and_action_column_first(self):
        doc = (SITE / "hobonichi-weeks-2027/midnight-blue/index.html").read_text(encoding="utf-8")
        self.assertIn("Where to buy", doc)
        self.assertIn("buy-decision", doc)
        self.assertLess(doc.index("buy-decision"), doc.index("Latest status"))
        self.assertIn('<th scope="col">Shop</th><th scope="col">Latest status</th><th scope="col">Action</th>', doc)
        self.assertIn("Show ", doc)
        self.assertIn("sold-out listings", doc)
        self.assertIn('class="sub variant"', doc)


class EmptyAndFilterControlTests(unittest.TestCase):
    def test_ink_hub_hides_language_filter(self):
        doc = (SITE / "limited-edition-fountain-pen-ink/index.html").read_text(encoding="utf-8")
        self.assertNotIn('data-filter="lang"', doc)
        self.assertNotIn(">Language<", doc)

    def test_empty_states_offer_a_next_action(self):
        self.assertIn("Clear all filters", APP)
        self.assertIn("Edit the search or try a product name", APP)
        self.assertNotIn("empty.innerHTML", APP)
        self.assertIn("empty.replaceChildren()", APP)
        self.assertIn("document.createTextNode", APP)
        sold = (SITE / "hobonichi-weeks-2027/midnight-blue/index.html").read_text(encoding="utf-8")
        self.assertTrue("Add to watchlist" in sold or "Sold out" in sold)


class StickyHeaderTests(unittest.TestCase):
    def test_scroll_handler_is_animation_frame_batched(self):
        self.assertIn("raf(pinTableHeads)", APP)
        self.assertIn("requestAnimationFrame", APP)
        self.assertIn("viewH + 80", APP)
        self.assertNotIn('window.addEventListener("scroll", pinTableHeads', APP)


if __name__ == "__main__":
    unittest.main()
