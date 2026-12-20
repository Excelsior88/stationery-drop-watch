"""Dec 20, 2026 Wave 1: Wearingeul and Ferris Wheel Press limited inks, plus Hunter Paper Co. as a Sailor dealer."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Wave1LimitedInkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "inks.json").read_text())
        cls.inks = {i["id"]: i for i in cls.cfg["inks"]}

    def test_dealer_lists_match_the_approved_shop_sets(self):
        wear = self.cfg["brands"]["wearingeul"]
        self.assertEqual(wear["dealer_list"], "https://wearingeul.com/Locations")
        self.assertEqual(set(wear["shops"]), {
            "atlas", "bobo", "buchan", "colorswatch", "cultpens", "dromgooles", "goldspot",
            "goulet", "jennibick", "mlovewell", "papermouse", "penboutique", "wonder", "zakkajoy"})
        self.assertFalse({"yoseka", "journalshop", "laywines"} & set(wear["shops"]))
        fwp = self.cfg["brands"]["ferris-wheel-press"]
        self.assertEqual(fwp["dealer_list"], "https://ferriswheelpress.com/pages/find-us-in-store")
        self.assertEqual(set(fwp["shops"]), {
            "laywines", "atlas", "buchan", "colorswatch", "cultpens", "goulet", "jennibick",
            "papermouse", "penboutique", "wonder", "zakkajoy"})
        # FWP lists Take Note Boutique in Hamilton; SDW's Take Note is a different Toronto shop.
        self.assertNotIn("takenote", fwp["shops"])
        self.assertIn("hunterpaper", self.cfg["brands"]["sailor"]["shops"])

    def test_wearingeul_christmas_and_hope_are_limited_bottles_not_samples(self):
        christmas = self.inks["wearingeul-night-before-christmas"]
        santa = self.inks["wearingeul-kidnapped-santa-claus"]
        hope = self.inks["wearingeul-hope-april-fools"]
        self.assertGreaterEqual(len(christmas["listings"]), 8)
        self.assertGreaterEqual(len(santa["listings"]), 6)
        self.assertEqual({l["store_id"] for l in hope["listings"]}, {"buchan", "dromgooles", "mlovewell"})
        for ink in (christmas, santa, hope):
            self.assertEqual(ink["brand"], "wearingeul")
            for l in ink["listings"]:
                self.assertNotRegex(l["source_title"].lower(), r"sample|swatch")
                self.assertNotIn("yoseka", l["url"])
                self.assertNotIn("laywines", l["url"])

    def test_fwp_groups_are_limited_or_collab_and_skip_regular_ferritales(self):
        fwp = [i for i in self.cfg["inks"] if i["brand"] == "ferris-wheel-press"]
        self.assertGreaterEqual(len(fwp), 10)
        blob = " ".join(i["name"] + " " + " ".join(l["source_title"] for l in i["listings"]) for i in fwp).lower()
        for banned in ("bearrington", "cobalt estates", "malibu blush", "jelly bean blue"):
            self.assertNotIn(banned, blob)
        self.assertIn("fwp-twilight-symphony-20ml", self.inks)
        self.assertIn("fwp-harry-potter-38ml", self.inks)
        for ink in fwp:
            for l in ink["listings"]:
                self.assertNotRegex(l["source_title"].lower(), r"\bsample\b")
                if l.get("variant_id"):
                    self.assertIn(f"variant={l['variant_id']}", l["url"])

    def test_hunter_paper_carries_the_tracked_sailor_voyage_set(self):
        voyage = self.inks["sailor-voyage-20th"]
        hunter = [l for l in voyage["listings"] if l["store_id"] == "hunterpaper"]
        self.assertEqual(len(hunter), 1)
        self.assertEqual(hunter[0]["url"], "https://hunterpaperco.com/products/sailor-studio-ink-voyage-set")


if __name__ == "__main__":
    unittest.main()
