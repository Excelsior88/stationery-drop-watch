"""Dec 8, 2026 (owner pt2772u: "you can add the japanese editions, just have them as a seperate line").

Every official-store row that reads the English edition only (sale_key_suffix "_me") and whose 1101.com page also sells
"[JPN / Jan Start]" (sale key ending "_m") gets a separate Japanese-edition row. The English row keeps its URL, so its
first_seen, status_since and changes history stay. The Japanese row uses the same page with "#japanese-edition", which
1101.com ignores, so the two rows have different history keys. See docs/japanese-edition-rows-2026-12-08.md."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import scripts.checker as checker

ROOT = Path(__file__).resolve().parents[1]
FRAG = "#japanese-edition"


class _Resp:
    ok, status_code, text, headers = True, 200, "", {"content-type": "application/json"}

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def _host(payload):
    class Host:
        def __init__(self, base):
            pass

        def get(self, url, check_robots=True):
            return _Resp(payload)
    return Host


def _store():
    base = {"canonical": "weeks-midnight-blue", "type": "Weeks", "source_key": "wb27_colorsmblue",
            "url": "https://www.1101.com/store/techo/en/2027/pc/detail_cover/wb27_colorsmblue/"}
    eng = dict(base, label="Weeks · Colors: Midnight Blue (English edition)", source_title="Midnight Blue (English edition)", sale_key_suffix="_me")
    jpn = dict(base, label="Weeks · Colors: Midnight Blue (Japanese edition)", source_title="Midnight Blue (Japanese edition)",
               url=base["url"] + FRAG, sale_key_suffix="_m")
    return {"id": "1101", "name": "Hobonichi Online Store (official)", "platform": "hobonichi", "products": [eng, jpn]}


class Checker(unittest.TestCase):
    def run_feed(self, sales):
        feed = {"items": {"wb27_colorsmblue": {"soldout": 0, "sales": sales}}}
        with patch.object(checker, "Host", _host(feed)):
            return checker.check_hobonichi(_store())

    def test_each_row_reads_only_its_own_edition(self):
        eng, jpn = self.run_feed({"d27_9_wb27_colorsmblue_m": {"soldout": 0, "unreleased": 0},
                                  "d27_9_wb27_colorsmblue_me": {"soldout": 1, "unreleased": 0}})
        self.assertEqual((eng["status"], jpn["status"]), ("sold_out", "in_stock"))
        self.assertEqual((jpn["available_variants"], jpn["total_variants"]), (1, 1))
        eng, jpn = self.run_feed({"d27_9_wb27_colorsmblue_m": {"soldout": 1, "unreleased": 0},
                                  "d27_9_wb27_colorsmblue_me": {"soldout": 0, "unreleased": 0}})
        self.assertEqual((eng["status"], jpn["status"]), ("in_stock", "sold_out"))

    def test_missing_japanese_key_is_unknown_not_guessed(self):
        eng, jpn = self.run_feed({"d27_9_wb27_colorsmblue_me": {"soldout": 0, "unreleased": 0}})
        self.assertEqual(eng["status"], "in_stock")
        self.assertEqual(jpn["status"], "unknown")
        self.assertIn("_m", jpn["error"])

    def test_new_japanese_row_is_a_first_observation_and_english_history_stays(self):
        eng, jpn = self.run_feed({"d27_9_wb27_colorsmblue_m": {"soldout": 0, "unreleased": 0},
                                  "d27_9_wb27_colorsmblue_me": {"soldout": 1, "unreleased": 0}})
        old = dict(eng, status="sold_out", first_seen="2026-10-25T21:40:51+00:00", status_since="2026-12-08T05:06:30+00:00")
        prev = {checker.canonical_stock_url(old["url"]): old}
        changes = []
        for r in (eng, jpn):
            checker.note_transition(prev.get(checker.canonical_stock_url(r["url"])), r, changes)
        self.assertEqual(changes, [])
        self.assertEqual(eng["first_seen"], "2026-10-25T21:40:51+00:00")
        self.assertEqual(jpn["first_seen"], jpn["status_since"])


class Catalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg = json.loads((ROOT / "stores.json").read_text())
        cls.rows = next(s for s in cfg["stores"] if s["id"] == "1101")["products"]
        cls.all_urls = [p["url"] for s in cfg["stores"] for p in s["products"]]

    def test_every_english_only_row_has_one_japanese_line(self):
        eng = [p for p in self.rows if p.get("sale_key_suffix") == "_me"]
        jpn = {p["source_key"]: p for p in self.rows if p.get("sale_key_suffix") == "_m"}
        self.assertEqual(len(eng), 48)
        self.assertEqual(len(jpn), 48)
        self.assertEqual(len([p for p in self.rows if p.get("sale_key_suffix") == "_m"]), 48)
        for e in eng:
            j = jpn[e["source_key"]]
            self.assertTrue(e["label"].endswith(" (English edition)"), e["label"])
            self.assertTrue(e["source_title"].endswith(" (English edition)"), e["source_title"])
            self.assertEqual(j["label"], e["label"].replace(" (English edition)", " (Japanese edition)"))
            self.assertEqual(j["source_title"], e["source_title"].replace(" (English edition)", " (Japanese edition)"))
            self.assertEqual((j["canonical"], j["type"]), (e["canonical"], e["type"]))
            self.assertEqual(e["url"], f"https://www.1101.com/store/techo/en/2027/pc/detail_cover/{e['source_key']}/")
            self.assertEqual(j["url"], e["url"] + FRAG)
            self.assertIn(e["type"], ("Weeks", "Weeks Mega", "HON"))

    def test_english_only_books_and_covers_get_no_japanese_line(self):
        by_key = {}
        for p in self.rows:
            by_key.setdefault(p["source_key"], []).append(p)
        for key in ("wb27_moomintable", "wb27_moominsnufkin", "ob27_jan", "ob27_jan_en", "cb27_jan_en", "pb27_jan", "ob27_op", "cb27_avec"):
            self.assertEqual(len(by_key[key]), 1, key)
            self.assertNotIn("sale_key_suffix", by_key[key][0], key)
        for p in self.rows:
            if p["type"] in ("Book", "Cover") or p["type"].endswith("cover"):
                self.assertNotEqual(p.get("sale_key_suffix"), "_m", p["source_key"])

    def test_urls_stay_unique(self):
        self.assertEqual(len(self.all_urls), len(set(self.all_urls)))


class ShopTable(unittest.TestCase):
    def test_where_to_buy_keeps_the_edition_label(self):
        import scripts.build_site as site
        canon = {"weeks-midnight-blue": "Weeks · Colors: Midnight Blue"}
        names = [site._shop_item_name(p, canon) for p in _store()["products"]]
        self.assertEqual(names, ["Weeks · Colors: Midnight Blue (English edition)", "Weeks · Colors: Midnight Blue (Japanese edition)"])
        self.assertEqual(site._shop_item_name({"canonical": "weeks-midnight-blue", "label": "Weeks · Colors: Midnight Blue"}, canon),
                         "Weeks · Colors: Midnight Blue")

    def test_hon_intro_describes_both_official_lines(self):
        import scripts.build_site as site
        g = next(g for g in site.GROUPS if g["slug"] == "hobonichi-techo-2027-hon")
        self.assertIn("separate English edition line and Japanese edition line", g["intro"])
        self.assertNotIn("English edition only", g["intro"])


if __name__ == "__main__":
    unittest.main()
