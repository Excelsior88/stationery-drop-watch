"""New coverage rows are a first observation only.

Shop URLs were read from each store's catalog and then checked with the same
Shopify or Hobonichi reader the live checker uses. A first observation sets
first_seen and writes no event. Existing rows and data/changes.json stay as they were.
"""
import json
import unittest
from pathlib import Path

from scripts import checker
from reviewed_urls import awaiting_stock, check_moves, reviewed_url

ROOT = Path(__file__).resolve().parents[1]
OLD_SEA = "https://www.atlasstationers.com/products/hobonichi-techo-weeks-colors-sea-glass"
FELICE = "https://www.1101.com/store/techo/en/2027/pc/detail_cover/oc27_minafelice/"
FOREST = "https://www.1101.com/store/techo/en/2027/pc/detail_cover/wb27_classicfgreen/"


class FullStoreCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.stock = json.loads((ROOT / "data" / "stock.json").read_text())
        cls.changes = json.loads((ROOT / "data" / "changes.json").read_text())

    def test_new_rows_are_baseline_and_old_history_stays(self):
        urls = [p["url"] for s in self.cfg["stores"] for p in s["products"]]
        self.assertEqual(len(urls), len(set(urls)))
        saved = {p["url"]: p for p in self.stock["products"]}
        # Link-only shops (Nov 23, 2026 on) are never fetched, so they have no saved row or history.
        lo = {s["id"] for s in self.cfg["stores"] if s.get("link_only")}
        checked = {p["url"] for s in self.cfg["stores"] if s["id"] not in lo for p in s["products"]}
        # stock.json may still hold rows for listings just removed from stores.json
        # until the next checker run. The build already ignores those URLs.
        self.assertTrue(checked <= set(saved) | awaiting_stock(self.cfg["stores"], self.stock))
        check_moves(self.cfg, self.stock["products"])
        event_urls = {c["url"] for c in self.changes}
        # A first observation writes no event. A later restock moves status_since, so the
        # event list may grow; a row still on its first status never appears in it.
        for row in self.stock["products"]:
            self.assertLessEqual(row["first_seen"], row["status_since"])
            if row["first_seen"] == row["status_since"]:
                self.assertNotIn(row["url"], event_urls)
        for event in self.changes:
            self.assertNotEqual(event["from"], event["to"])
            self.assertNotIn(event["from"], ("unknown", None, ""))
            self.assertNotIn(event["to"], ("unknown", None, ""))
            # PR #132 removed dead listings and left their past events in changes.json.
            # first_seen is only checked while that listing is still saved.
            if event["url"] in saved:
                self.assertGreater(event["at"], saved[event["url"]]["first_seen"])
        sea = saved[reviewed_url(OLD_SEA)]
        self.assertEqual(sea["first_seen"], "2026-10-25T21:40:57+00:00")
        self.assertGreaterEqual(sea["status_since"], sea["first_seen"])
        # Live status can change after later checker runs, including "unknown" when Atlas cannot be read.
        self.assertIn(sea["status"], ("in_stock", "preorder", "coming_soon", "sold_out", "unknown"), OLD_SEA)

    def test_first_observation_and_recovery_are_silent_until_a_real_flip(self):
        listing = dict(store="Fixture", store_id="fixture", label="A5", url="https://example.test/a5")
        for initial in ("in_stock", "sold_out", "coming_soon", "preorder", "unknown"):
            with self.subTest(initial=initial):
                events = []
                previous = None
                first_real = "sold_out" if initial == "unknown" else initial
                for minute, status in enumerate((initial, "unknown", first_real)):
                    row = dict(listing, status=status, checked_at=f"2026-01-01T00:0{minute}:00+00:00")
                    checker.note_transition(previous, row, events, link_only=set())
                    self.assertEqual(row["first_seen"], "2026-01-01T00:00:00+00:00")
                    if initial != "unknown" or minute == 0:
                        self.assertEqual(row["status_since"], row["first_seen"])
                    self.assertEqual(events, [])
                    previous = row
                changed = "sold_out" if first_real == "in_stock" else "in_stock"
                row = dict(listing, status=changed, checked_at="2026-01-01T00:03:00+00:00")
                checker.note_transition(previous, row, events, link_only=set())
                self.assertEqual([(c["from"], c["to"], c["at"]) for c in events],
                                 [(first_real, changed, row["checked_at"])])

    def test_official_keys_and_blocked_stores(self):
        official = {p["source_key"]: p for s in self.cfg["stores"] if s["id"] == "1101" for p in s["products"] if p.get("sale_key_suffix") != "_m"}
        self.assertEqual(official["oc27_minafelice"]["canonical"], "cover-a6-mina-felice")
        self.assertEqual(official["oc27_minafelice"]["url"], FELICE)
        self.assertEqual(official["wb27_classicfgreen"]["canonical"], "weeks-leather-forest")
        self.assertEqual(official["wb27_classicfgreen"]["url"], FOREST)
        self.assertEqual(official["wb27_moominsnufkin"]["canonical"], "weeks-moomin-snufkin")
        self.assertEqual(official["wb27_m_colorspred"]["canonical"], "weeks-mega-poppy-red")
        jet = next(s for s in self.cfg["stores"] if s["id"] == "jetpens")
        self.assertEqual(jet["products"], [])
        self.assertEqual(jet["platform"], "blocked")
        self.assertFalse(any(s["id"] == "nanami" or "nanami" in (s.get("url") or "") for s in self.cfg["stores"]))
        self.assertEqual([n["id"] for n in self.stock["not_checked"]], ["jetpens"])
        felice = [p for s in self.cfg["stores"] for p in s["products"] if p.get("canonical") == "cover-a6-mina-felice"]
        tragen = [p for s in self.cfg["stores"] for p in s["products"] if p.get("canonical") == "cover-a6-tragen-black"]
        self.assertGreaterEqual(len(felice), 8)
        self.assertGreaterEqual(len(tragen), 7)
        self.assertTrue(all("a5" not in p["url"] and "pouch" not in p["url"] for p in tragen))
