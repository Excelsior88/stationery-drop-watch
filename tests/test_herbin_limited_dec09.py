"""Dec 9, 2026 Herbin approvals (owner pt2849u: "Only the ones that are limited edition").
See docs/herbin-limited-approvals-2026-12-09.md."""
import json, re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skip("Dec 21, 2026: the Dec 9 Herbin 1670/1798/350th approvals were reversed by the approved-Herbin audit "
               "(permanent Prestige Collection lines). See tests/test_herbin_approved_audit_dec21.py.")
class HerbinDec09Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inks = {i["id"]: i for i in json.loads((ROOT / "inks.json").read_text())["inks"]}

    def test_groups_by_line_and_size(self):
        for ink_id, size in [("herbin-1670-anniversary-15ml", "15ml"), ("herbin-1798", "50ml"), ("herbin-1798-15ml", "15ml")]:
            ink = self.inks[ink_id]
            self.assertEqual(ink["kind"], f"Single bottles, {size}")
            self.assertEqual(ink.get("display"), "colors")
            for l in ink["listings"]:
                self.assertNotRegex(l["source_title"].lower(), r"gift set|set of|sparkle|sample|shogun|paris")
                if "variant_id" in l:
                    self.assertEqual(l["variant_title"], size)
                    self.assertIn(f"?variant={l['variant_id']}", l["url"])
            self.assertEqual(len({(l["store_id"], l["color"]) for l in ink["listings"]}), len(ink["listings"]))

    def test_only_limited_lines(self):
        for ink_id in ("herbin-1670-anniversary-15ml", "herbin-1798", "herbin-1798-15ml"):
            for l in self.inks[ink_id]["listings"]:
                self.assertRegex(l["source_title"], r"1670|1798|350")

    def test_left_pending(self):
        # Dec 21, 2026 pending-ink audit (owner-approved): these four Herbin finds were rejected as
        # regular/ongoing Herbin lines, so they are "rejected" instead of "pending".
        pend = {f["id"]: f["status"] for f in json.loads((ROOT / "data/inks/pending.json").read_text())}
        for fid in ("find-penboutique-j-herbin-1670-340th-anniversary-ink-bottle-ocean-blue",
                    "find-penboutique-j-herbin-1670-340th-anniversary-ink-bottle-rouge-hematite",
                    "find-penboutique-j-herbin-1670-anniversary-ink-shogun",
                    "find-goulet-jacques-herbin-1670-anniversary-ink-gift-set"):
            self.assertEqual(pend[fid], "rejected")


if __name__ == "__main__":
    unittest.main()
