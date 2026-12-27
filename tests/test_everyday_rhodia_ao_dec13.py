"""Dec 13, 2026: Rhodia and Archer and Olive rows on Everyday notebooks.

Classic Webnotebook A5 lined and blank, Rhodiarama hardcover A5 lined, No. 16 and No. 18
top-staplebound pads, and Archer and Olive A5 lined and blank (not dot grid).
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import checker  # noqa: E402

EVERYDAY = {
    "rhodia-webbie-a5-lined", "rhodia-webbie-a5-blank", "rhodia-rhodiarama-a5-lined",
    "rhodia-pad-16-lined", "rhodia-pad-16-graph", "rhodia-pad-16-blank",
    "rhodia-pad-18-lined", "rhodia-pad-18-graph", "rhodia-pad-18-blank",
    "ao-a5-lined", "ao-a5-blank",
}
WEBBIE_SHOPS = {"atlas", "cultpens", "dromgooles", "goldspot", "goulet", "journalshop",
                "papermouse", "penboutique", "wonder"}
RAMA_SHOPS = {"atlas", "dromgooles", "goldspot", "goulet"}
# Live checker rows may be "unknown" after a transient shop blip; that is a valid recorded status.
LIVE_STATUSES = {"in_stock", "preorder", "coming_soon", "sold_out", "unknown"}


def _shopify(title, variants):
    return {"title": title, "tags": [], "variants": variants, "available": any(v["available"] for v in variants)}


class PreorderVariantTests(unittest.TestCase):
    def test_preorder_only_variant_is_preorder_and_ships_now_stays_in_stock(self):
        """Archer and Olive lists both purchase windows on one product. Each variant is judged on its own."""
        js = _shopify("Ice Castle | Notebook", [
            {"id": 1, "title": "A5: 192 Pages / Lined / In Stock - Ships Now",
             "public_title": "A5: 192 Pages / Lined / In Stock - Ships Now", "available": True,
             "option1": "A5: 192 Pages", "option2": "Lined", "option3": "In Stock - Ships Now"},
            {"id": 2, "title": "A5: 192 Pages / Lined / Preorder Only - Ships Mid February",
             "public_title": "A5: 192 Pages / Lined / Preorder Only - Ships Mid February", "available": True,
             "option1": "A5: 192 Pages", "option2": "Lined", "option3": "Preorder Only - Ships Mid February"},
            {"id": 3, "title": "A5: 192 Pages / Dot Grid / Preorder Only - Ships Mid February",
             "public_title": "A5: 192 Pages / Dot Grid / Preorder Only - Ships Mid February", "available": True,
             "option1": "A5: 192 Pages", "option2": "Dot Grid", "option3": "Preorder Only - Ships Mid February"},
            {"id": 4, "title": "A5: 192 Pages / Blank / Preorder Only - Ships Mid February",
             "public_title": "A5: 192 Pages / Blank / Preorder Only - Ships Mid February", "available": False,
             "option1": "A5: 192 Pages", "option2": "Blank", "option3": "Preorder Only - Ships Mid February"},
        ])
        self.assertEqual(checker.classify_shopify_variant(js, 1)[0], "in_stock")
        self.assertEqual(checker.classify_shopify_variant(js, 2)[0], "preorder")
        self.assertEqual(checker.classify_shopify_variant(js, 3)[0], "preorder")
        self.assertEqual(checker.classify_shopify_variant(js, 4)[0], "sold_out")


class EverydayRhodiaAoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.stock = json.loads((ROOT / "data" / "stock.json").read_text())
        cls.canon = {c["id"]: c for c in cls.cfg["canonical"]}
        cls.rows = [(s, p) for s in cls.cfg["stores"] for p in s["products"] if p.get("canonical") in EVERYDAY]
        cls.saved = {p["url"]: p for p in cls.stock["products"]}

    def test_canonicals_are_everyday_and_named_brands(self):
        for cid in EVERYDAY:
            c = self.canon[cid]
            self.assertEqual(c["section"], "everyday")
            self.assertIn(c["brand"], {"rhodia", "archerandolive"})
            self.assertNotRegex(c["label"].lower(), r"dot grid|bullet")

    def test_rows_are_checked_and_not_dot_grid(self):
        self.assertGreaterEqual(len(self.rows), 270)
        for s, p in self.rows:
            self.assertFalse(s.get("link_only"))
            self.assertNotEqual(s["id"], "jetpens")
            self.assertEqual(p.get("section"), "everyday")
            # The design name can say "Dot Grid" (Field Mouse Dot Grid Notebook) while the
            # tracked option is Lined or Blank. The option itself must not be dot grid.
            option = p.get("source_title", "").split("·")[-1]
            self.assertNotRegex(option, r"Dot Grid|Dotted|\bDot\b")
            self.assertNotRegex(p["label"], r"· dot\b|· dotted\b")
            self.assertIn(p["url"], self.saved)
            self.assertIn(self.saved[p["url"]]["status"], LIVE_STATUSES, p["url"])
            if p.get("variant_id"):
                self.assertIn(f"variant={p['variant_id']}", p["url"])

    def test_webbie_and_rhodiarama_shop_coverage(self):
        webbie = {s["id"] for s, p in self.rows if p["canonical"].startswith("rhodia-webbie")}
        self.assertEqual(webbie, WEBBIE_SHOPS)
        rama = {s["id"] for s, p in self.rows if p["canonical"] == "rhodia-rhodiarama-a5-lined"}
        self.assertEqual(rama, RAMA_SHOPS)
        self.assertFalse(any(s["id"] == "penboutique" and "rhodiarama" in p["url"] for s, p in self.rows))

    def test_laywines_pads_and_no_new_shops(self):
        lay = [p for s, p in self.rows if s["id"] == "laywines"]
        self.assertTrue(any(p["canonical"].startswith("rhodia-pad-16") for p in lay))
        self.assertTrue(any(p["canonical"].startswith("rhodia-pad-18") for p in lay))
        known = {s["id"] for s in self.cfg["stores"]}
        self.assertTrue({s["id"] for s, _p in self.rows} <= known)

    def test_archer_and_olive_is_lined_and_blank_only(self):
        ao = [p for s, p in self.rows if s["id"] == "archerolive"]
        self.assertGreaterEqual(len(ao), 50)
        self.assertTrue(all(p["canonical"] in {"ao-a5-lined", "ao-a5-blank"} for p in ao))
        self.assertTrue(any("Preorder" in p["label"] for p in ao))
        self.assertTrue(all("A5: 192" in p["source_title"] for p in ao))
        for p in ao:
            option = p["source_title"].split("·")[-1].strip()
            self.assertRegex(option, r"^(Lined|Blank)( /|$)| / (Lined|Blank)( /|$)")

    def test_page_names_all_three_brands_and_partners_lead(self):
        page = (ROOT / "site" / "everyday-notebooks" / "index.html").read_text()
        self.assertIn("Leuchtturm1917, Rhodia, Archer and Olive, Hobonichi, Stalogy", page)
        self.assertNotRegex(page, r"only Leuchtturm|just Leuchtturm")
        body = re.sub(r"<script.*?</script>", "", page, flags=re.S)
        self.assertNotRegex(body, r"\$\d")
        self.assertNotRegex(body.lower(), r"midori|traveler'?s company|designphil|bullet journal")
        select = body.split('data-filter="store"')[1].split("</select>")[0]
        opts = re.findall(r'<option value="([^"]*)"', select)
        self.assertEqual(opts[1:3], ["bosc", "laywines"])


if __name__ == "__main__":
    unittest.main()
