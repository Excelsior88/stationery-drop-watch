"""Dec 7, 2026 tracker additions: 22 Hobonichi designs (English edition only), 29 Archer and Olive
dot grid notebooks, and the Jacques Herbin 1670 Anniversary 50ml inks. See docs/tracker-additions-2026-12-07.md."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import scripts.checker as checker

ROOT = Path(__file__).resolve().parents[1]
NEW_HOBO = {
    "wb27_classicsilver", "wb27_colorspred", "wb27_lionni", "wb27_mother", "wb27_natal", "wb27_opmmerry",
    "wb27_paperbargyle", "wb27_smoothcafe", "wb27_smoothlavender", "wb27_sunsun", "wb27_tiecandy", "wb27_watanabe",
    "wb27_whitelinebk", "wb27_whitelineiv", "wb27_m_sneakerlgreen", "wb27_m_sneakermorange",
    "cb27_hon_kitagishi", "cb27_hon_kubota", "cb27_hon_vavine", "ob27_hon_kitagishi", "ob27_hon_kubota", "ob27_hon_vavine",
}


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


def _store(suffix="_me"):
    row = {"canonical": "weeks-smooth-lavender-milk", "label": "Weeks · Smooth: Lavender Milk", "type": "Weeks",
           "url": "https://www.1101.com/store/techo/en/2027/pc/detail_cover/wb27_smoothlavender/",
           "source_key": "wb27_smoothlavender", "source_title": "Smooth: Lavender Milk"}
    if suffix:
        row["sale_key_suffix"] = suffix
    return {"id": "1101", "name": "Hobonichi Online Store (official)", "platform": "hobonichi", "products": [row]}


def _feed(sales):
    return {"items": {"wb27_smoothlavender": {"soldout": 0, "sales": sales}}}


class EnglishOnlyOfficialRows(unittest.TestCase):
    def test_reads_only_the_english_sale_key(self):
        sales = {"d27_9_wb27_smoothlavender_m": {"soldout": 0, "unreleased": 0},
                 "d27_9_wb27_smoothlavender_me": {"soldout": 1, "unreleased": 0}}
        with patch.object(checker, "Host", _host(_feed(sales))):
            eng = checker.check_hobonichi(_store())[0]
            both = checker.check_hobonichi(_store(None))[0]
        self.assertEqual(eng["status"], "sold_out")
        self.assertEqual((eng["available_variants"], eng["total_variants"]), (0, 1))
        self.assertEqual(both["status"], "in_stock")  # rows without the field are read as before

    def test_english_live_japanese_sold_out_is_in_stock(self):
        sales = {"d27_9_wb27_smoothlavender_m": {"soldout": 1, "unreleased": 0},
                 "d27_9_wb27_smoothlavender_me": {"soldout": 0, "unreleased": 0}}
        with patch.object(checker, "Host", _host(_feed(sales))):
            self.assertEqual(checker.check_hobonichi(_store())[0]["status"], "in_stock")

    def test_missing_english_key_is_unknown_not_guessed(self):
        sales = {"d27_9_wb27_smoothlavender_m": {"soldout": 0, "unreleased": 0}}
        with patch.object(checker, "Host", _host(_feed(sales))):
            rec = checker.check_hobonichi(_store())[0]
        self.assertEqual(rec["status"], "unknown")
        self.assertIn("_me", rec["error"])


class Catalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.inks = json.loads((ROOT / "inks.json").read_text())
        cls.st = {s["id"]: s for s in cls.cfg["stores"]}

    def test_new_official_rows_are_english_only(self):
        rows = [p for p in self.st["1101"]["products"] if p.get("source_key") in NEW_HOBO and p.get("sale_key_suffix") != "_m"]
        self.assertEqual({p["source_key"] for p in rows}, NEW_HOBO)
        for p in rows:
            self.assertEqual(p.get("sale_key_suffix"), "_me", p["source_key"])
            self.assertEqual(p["url"], f"https://www.1101.com/store/techo/en/2027/pc/detail_cover/{p['source_key']}/")

    def test_existing_two_edition_official_rows_are_english_only(self):
        """Dec 7, 2026 (owner t2759s12308): every official Weeks, Weeks Mega and HON row whose page sells both an
        ENG (_me) and a JPN (_m) edition reads the English key only. Cover, Book and English-only rows are unchanged."""
        rows = {p["source_key"]: p for p in self.st["1101"]["products"] if p.get("sale_key_suffix") != "_m"}  # English or single rows
        for key in ("wb27_colorsmblue", "wb27_tdaisuke", "wb27_kubota", "wb27_m_tiecandy", "wb27_m_colorspred",
                    "cb27_hon_slashnv", "ob27_hon_tiesheep", "wb27_tiesheep", "wb27_classicfgreen"):
            self.assertEqual(rows[key].get("sale_key_suffix"), "_me", key)
        suffixed = [k for k, p in rows.items() if p.get("sale_key_suffix") == "_me"]
        self.assertEqual(len(suffixed), 48)
        for key in suffixed:
            self.assertRegex(key, r"^(wb27_|cb27_hon_|ob27_hon_)")
        for key in ("wb27_moomintable", "wb27_moominsnufkin", "ob27_jan", "ob27_jan_en", "cb27_avec"):
            self.assertNotIn("sale_key_suffix", rows[key], key)

    def test_new_designs_only_at_checked_shops(self):
        new = {p["canonical"] for p in self.st["1101"]["products"] if p.get("source_key") in NEW_HOBO}
        for s in self.cfg["stores"]:
            if s.get("link_only") or s.get("blocked") or s["id"] in ("jetpens", "milligram", "blesket", "kinousa", "kinosg", "notebooktherapy"):
                self.assertFalse([p for p in s["products"] if p["canonical"] in new], s["id"])

    def test_archer_and_olive_rows_are_dot_grid_notebooks(self):
        rows = [p for p in self.st["archerolive"]["products"]]
        for p in rows:
            self.assertNotRegex(p["url"], r"stencil|notepad(?!-refill)|album|reading-journal")
            self.assertIn("variant_id", p)

    def test_herbin_inks(self):
        # Dec 21, 2026: the Dec 7 Herbin 1670 Anniversary 50ml ink was removed (permanent catalog line).
        # The brand stays configured so discovery still watches Herbin dealers for genuinely limited inks.
        b = self.inks["brands"]["herbin"]
        self.assertEqual(set(b["shops"]), {"goulet", "penboutique", "atlas", "goldspot", "dromgooles"})
        self.assertNotIn("herbin-1670-anniversary", {i["id"] for i in self.inks["inks"]})

    @unittest.skip("Dec 21, 2026: superseded; the Herbin 1670 50ml ink was removed by the approved-Herbin audit.")
    def test_herbin_inks_dec07_listings(self):
        b = self.inks["brands"]["herbin"]
        self.assertEqual(set(b["shops"]), {"goulet", "penboutique", "atlas", "goldspot", "dromgooles"})
        ink = next(i for i in self.inks["inks"] if i["id"] == "herbin-1670-anniversary")
        for l in ink["listings"]:
            self.assertIn(l["store_id"], b["shops"])
            self.assertNotRegex(l["source_title"].lower(), r"15\s*ml|sample|gift set|shogun")
            if "variant_id" in l:
                self.assertEqual(l["variant_title"], "50ml")
        self.assertEqual(len({(l["store_id"], l["color"]) for l in ink["listings"]}), len(ink["listings"]))


if __name__ == "__main__":
    unittest.main()
