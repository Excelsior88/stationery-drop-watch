"""Limited-edition ink tracker: statuses, baselines, discovery, approval gate and retirement."""
import datetime as dt
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import checker  # noqa: E402
import ink_tracker as ink  # noqa: E402


def js(available, tags=(), title="Diamine Inkvent Ruby - 50ml Bottled Ink", variants=None):
    return {"title": title, "available": available, "tags": list(tags),
            "variants": variants or [{"id": 1, "title": "Default Title", "available": available}]}


class StatusTests(unittest.TestCase):
    def test_unavailable_in_coming_soon_collection_is_not_sold_out(self):
        st = checker.classify_shopify(js(False))[0]
        self.assertEqual(st, "sold_out")
        self.assertEqual(ink.apply_collections(st, "h", {"h"}, None), "coming_soon")
        self.assertEqual(ink.apply_collections(st, "other", {"h"}, None), "sold_out")

    def test_available_in_preorder_collection_is_preorder(self):
        self.assertEqual(ink.apply_collections("in_stock", "h", None, {"h"}), "preorder")
        self.assertEqual(ink.apply_collections("in_stock", "x", None, {"h"}), "in_stock")

    def test_preorder_tag_is_preorder(self):
        self.assertEqual(checker.classify_shopify(js(True, tags=["Pre-order"]))[0], "preorder")

    def test_in_stock_in_a_title_is_ignored(self):
        # Goldspot's sold-out Inkvent title ends with "In Stock"; only availability counts.
        self.assertEqual(checker.classify_shopify(js(False, title="Diamine Inkvent Calendar 2026 In Stock"))[0], "sold_out")


class BaselineTests(unittest.TestCase):
    def test_first_observation_writes_no_change(self):
        changes = []
        rec = {"checked_at": "2026-11-22T03:00:00+00:00", "status": "in_stock", "store_id": "atlas",
               "store": "Atlas", "label": "x", "url": "u", "section": "inks"}
        checker.note_transition(None, rec, changes)
        self.assertEqual(changes, [])
        self.assertEqual(rec["first_seen"], rec["checked_at"])

    def test_failed_check_is_not_a_change(self):
        changes = []
        old = {"status": "sold_out", "status_since": "2026-11-01T00:00:00+00:00", "first_seen": "2026-11-01T00:00:00+00:00"}
        rec = {"checked_at": "2026-11-22T03:00:00+00:00", "status": "unknown", "store_id": "a", "store": "A", "label": "x", "url": "u"}
        checker.note_transition(old, rec, changes)
        self.assertEqual(changes, [])
        self.assertEqual(rec["status_since"], old["status_since"])

    def test_ink_files_stay_under_data_inks(self):
        self.assertEqual(ink.DATA, ROOT / "data" / "inks")


class RetireTests(unittest.TestCase):
    def rows(self, since, status="sold_out"):
        return [{"ink_id": "i", "ink": "Ink", "brand": "sailor", "store_id": s, "status": status, "status_since": since} for s in ("a", "b")]

    def test_sold_out_everywhere_for_60_days_retires(self):
        now = "2026-11-22T00:00:00+00:00"
        retired = {}
        self.assertEqual(ink.retire(self.rows("2026-09-20T00:00:00+00:00"), retired, now), ["i"])
        self.assertIn("i", retired)

    def test_everywhere_since_starts_when_the_last_store_sells_out(self):
        rows = self.rows("2026-01-02T01:00:00+00:00")
        rows[1]["status_since"] = "2026-01-01T23:30:00-05:00"
        rows.append(dict(rows[0], store_id="c", status_since="2025-12-10T02:00:00+00:00"))
        retired = {}
        self.assertEqual(ink.retire(rows, retired, "2026-03-03T04:29:59+00:00"), [])
        self.assertEqual(ink.retire(rows, retired, "2026-03-03T04:30:00+00:00"), ["i"])
        self.assertEqual(retired["i"]["sold_out_since"], rows[1]["status_since"])

    def test_59_days_or_one_shop_in_stock_does_not_retire(self):
        now = "2026-11-22T00:00:00+00:00"
        self.assertEqual(ink.retire(self.rows("2026-09-25T00:00:00+00:00"), {}, now), [])
        rows = self.rows("2026-01-01T00:00:00+00:00")
        rows[1]["status"] = "in_stock"
        self.assertEqual(ink.retire(rows, {}, now), [])
        rows[1]["status"] = "unknown"
        self.assertEqual(ink.retire(rows, {}, now), [])


class DiscoveryTests(unittest.TestCase):
    RX = r"\bsailor\b"

    def p(self, title, vendor="Sailor", tags=(), ptype="Bottled Ink", available=False, handle="h"):
        return {"title": title, "vendor": vendor, "tags": list(tags), "product_type": ptype, "handle": handle,
                "variants": [{"available": available, "title": "Default Title"}]}

    def test_limited_ink_matches(self):
        self.assertTrue(ink.is_candidate(self.p("Sailor Manyo Ink Bottle - Kaki - 50ml (Limited Edition)"), self.RX))
        self.assertTrue(ink.is_candidate(self.p("Sailor x Pentel 2026 Advent Calendar - Keep the Sparkle", ptype="Pens"), self.RX))

    def test_pens_regular_ink_other_brands_and_designphil_do_not_match(self):
        self.assertFalse(ink.is_candidate(self.p("Sailor Pro Gear Fountain Pen - Limited Edition", ptype="Fountain Pen"), self.RX))
        self.assertFalse(ink.is_candidate(self.p("Sailor Jentle Ink - Blue Black - 50ml"), self.RX))
        self.assertFalse(ink.is_candidate(self.p("Sailor Ink Cartridges - Limited Edition"), self.RX))
        self.assertFalse(ink.is_candidate(self.p("Pilot Iroshizuku Limited Ink", vendor="Pilot"), self.RX))
        self.assertFalse(ink.is_candidate(self.p("MIDORI Sailor limited ink", vendor="Midori"), self.RX))

    def test_upcoming(self):
        self.assertEqual(ink.upcoming_kind(self.p("Sailor ink (Coming Soon)"), set()), "coming_soon")
        self.assertEqual(ink.upcoming_kind(self.p("Sailor ink", handle="z"), {"z"}), "coming_soon")
        self.assertEqual(ink.upcoming_kind(self.p("Sailor ink PRE-ORDER", available=True), set()), "preorder")
        self.assertIsNone(ink.upcoming_kind(self.p("Sailor ink"), set()))

    def test_owner_note_only_when_there_are_finds(self):
        self.assertEqual(ink.owner_note([], {}, {}), "")


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT / "inks.json").read_text())
        self.shops = ink.stores_by_id()

    def test_config_is_valid_and_only_verified_pairs(self):
        ink.validate(self.cfg, self.shops)
        verified = {"diamine": {"atlas", "dromgooles", "goldspot", "penboutique", "goulet", "cultpens"},
                    "sailor": {"yoseka", "goulet", "dromgooles", "penboutique", "wonder", "cultpens", "hunterpaper"},
                    "robert-oster": {"atlas", "goulet", "blesket", "cultpens"},
                    "herbin": {"goulet", "penboutique", "atlas", "goldspot", "dromgooles"},  # Dec 7, 2026 (Exaclair list)
                    "wearingeul": {"atlas", "bobo", "buchan", "colorswatch", "cultpens", "dromgooles", "goldspot",
                                  "goulet", "jennibick", "mlovewell", "papermouse", "penboutique", "wonder", "zakkajoy"},
                    "ferris-wheel-press": {"laywines", "atlas", "buchan", "colorswatch", "cultpens", "goulet",
                                           "jennibick", "papermouse", "penboutique", "wonder", "zakkajoy"}}
        self.assertEqual({b: set(v["shops"]) for b, v in self.cfg["brands"].items()}, verified)

    def test_no_banned_brands_or_shops(self):
        blob = json.dumps(self.cfg).lower()
        for word in ("midori", "traveler", "designphil", "milligram.com", "pelikan", "colorverse", "lamy", "montblanc"):
            self.assertNotIn(word, re.sub(r'"about": "[^"]*"', "", blob), word)

    def test_validate_rejects_unverified_pair(self):
        bad = json.loads(json.dumps(self.cfg))
        bad["inks"][0]["listings"].append({"store_id": "yoseka", "url": "https://yosekastationery.com/products/x"})  # Diamine at Yoseka
        with self.assertRaises(SystemExit):
            ink.validate(bad, self.shops)

    def test_every_ink_shop_is_already_a_tracked_shop(self):
        ids = {l["store_id"] for i in self.cfg["inks"] for l in i["listings"]}
        self.assertTrue(ids <= set(self.shops))


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import build_site as site
        cls.site = site

    def test_hidden_and_unapproved_rows_never_render(self):
        s = self.site
        self.assertFalse(s._ink_public({"hidden": True, "ink_id": next(iter(s.INKS)), "url": next(iter(s._INK_URLS)), "store_id": "atlas"}))
        self.assertFalse(s._ink_public({"ink_id": "find-atlas-x", "url": "https://www.atlasstationers.com/products/x", "store_id": "atlas"}))

    def test_page_copy(self):
        s = self.site
        if not s.INK_LIVE:
            self.skipTest("no ink data yet")
        fname, doc = s.build_inks()
        self.assertEqual(fname, "limited-edition-fountain-pen-ink/")
        low = doc.lower()
        self.assertNotIn("bullet journal", low)
        self.assertNotIn("amazon.", low)
        self.assertNotIn("tag=", low)
        self.assertNotRegex(doc, "[\U0001F300-\U0001FAFF\u2600-\u27BF]")
        self.assertIn("Not yet on sale", doc) if any(r["status"] == "coming_soon" for r in s.INK_ROWS) else None
        self.assertIn(("limited-edition-fountain-pen-ink/", "Limited inks"), s.NAV_TRACKERS)
        self.assertIn("limited-edition-fountain-pen-ink/", s.build_sitemap())

    def test_color_table_waits_for_a_shops_first_check(self):
        """A shop added to inks.json gets a column only after its first check, never a column of "Not listed"."""
        s = self.site
        ink = {"id": "t", "listings": [{"store_id": "atlas", "url": "a", "color": "Red"},
                                       {"store_id": "goldspot", "url": "g", "color": "Red"}]}
        rows = [dict(store_id="atlas", store="Atlas Stationers", url="a", color="Red", label="Red", status="in_stock")]
        html = s.ink_color_table(ink, rows)
        self.assertIn("Atlas Stationers", html)
        self.assertIn('data-label="Atlas Stationers"', html)
        self.assertNotIn("Goldspot", html)
        self.assertNotIn("Not listed", html)
        rows.append(dict(store_id="goldspot", store="Goldspot Pens", url="g", color="Red", label="Red", status="sold_out"))
        both = s.ink_color_table(ink, rows)
        self.assertIn("Goldspot Pens", both)
        self.assertIn('data-label="Goldspot Pens"', both)

    def test_teal_singles_listings_are_unique_colors_per_shop(self):
        """Each Teal Edition 50ml colour appears at most once per shop, using the tracker's own colour names."""
        cfg = json.loads((ROOT / "inks.json").read_text())
        ink = next(i for i in cfg["inks"] if i["id"] == "diamine-inkvent-teal-singles")
        names = {l["color"] for l in ink["listings"] if l["store_id"] == "atlas"}
        self.assertEqual(len(names), 25)
        seen = set()
        for l in ink["listings"]:
            self.assertIn(l["color"], names, l["url"])
            self.assertNotIn((l["store_id"], l["color"]), seen, l["url"])
            seen.add((l["store_id"], l["color"]))
            if l.get("variant_id"):
                self.assertIn(f"variant={l['variant_id']}", l["url"])

    def test_shop_count_is_union_not_sum(self):
        s = self.site
        ids = {p["store_id"] for p in s.stock["products"]} | {r["store_id"] for r in s.INK_ROWS}
        if s.COUNT_LINK_ONLY_IN_SHOP_TOTALS:
            ids |= {r["store_id"] for r in s.LINK_ROWS}
        self.assertEqual(s.N_STORES, len(ids))


class AddedNov27Tests(unittest.TestCase):
    """Robert Oster shop exclusives and Sailor's Voyage set (owner yes, Nov 27, 2026)."""
    def setUp(self):
        self.inks = {i["id"]: i for i in json.loads((ROOT / "inks.json").read_text())["inks"]}

    def test_shop_exclusives_list_only_their_own_shop(self):
        atlas = self.inks["robert-oster-atlas-exclusives"]["listings"]
        self.assertEqual({l["store_id"] for l in atlas}, {"atlas"})
        self.assertEqual(len({l["color"] for l in atlas}), 10)
        self.assertTrue(all("atlas-exclusive" in l["url"] for l in atlas))
        cult = self.inks["robert-oster-cultpens-shake-n-shimmy"]["listings"]
        self.assertEqual({l["store_id"] for l in cult}, {"cultpens"})
        for l in cult:
            self.assertIn(f"variant={l['variant_id']}", l["url"])

    def test_voyage_set_covers_every_verified_sailor_shop_that_sells_it(self):
        shops = {l["store_id"] for l in self.inks["sailor-voyage-20th"]["listings"]}
        self.assertEqual(shops, {"dromgooles", "penboutique", "wonder", "yoseka", "hunterpaper"})

    def test_post_inkvent_limited_inks_nov30(self):
        """Diamine 160th, Manyo 5th Anniversary, Compass Dipton Sheen, Robert Oster Holiday Season."""
        want = {"diamine-160th-anniversary": ({"dromgooles", "goldspot", "penboutique", "cultpens"}, 6, 24),
                "sailor-manyo-5th-anniversary": ({"yoseka", "wonder", "cultpens"}, 5, 13),
                "sailor-compass-dipton-sheen": ({"dromgooles", "penboutique"}, 3, 6),
                "robert-oster-holiday-season": ({"cultpens"}, 8, 8)}
        for iid, (shops, colors, rows) in want.items():
            ls = self.inks[iid]["listings"]
            self.assertEqual({l["store_id"] for l in ls}, shops, iid)
            self.assertEqual(len({l["color"] for l in ls}), colors, iid)
            self.assertEqual(len(ls), rows, iid)
            self.assertEqual(len({l["url"] for l in ls}), rows, iid)
            for l in ls:
                if l.get("variant_id"):
                    self.assertIn(f"variant={l['variant_id']}", l["url"])


class AddedDec7Tests(unittest.TestCase):
    """Sailor Pen Show 2025 and 2026 inks at Pen Boutique were removed Dec 20, 2026 after both product pages returned 404."""
    def test_pen_show_inks_removed_after_pen_boutique_404(self):
        inks = {i["id"]: i for i in json.loads((ROOT / "inks.json").read_text())["inks"]}
        pending = {f["id"]: f for f in json.loads((ROOT / "data" / "inks" / "pending.json").read_text())}
        page = (ROOT / "site" / "limited-edition-fountain-pen-ink" / "index.html").read_text()
        for year in ("2025", "2026"):
            self.assertNotIn(f"sailor-pen-show-{year}", inks)
            url = f"https://www.penboutique.com/products/sailor-bottled-ink-{year}-pen-show-20ml-north-america-exclusive"
            self.assertNotIn(url, page)
            find = pending[f"find-penboutique-sailor-bottled-ink-{year}-pen-show-20ml-north-america-exclusive"]
            self.assertEqual(find["status"], "approved")



if __name__ == "__main__":
    unittest.main()
