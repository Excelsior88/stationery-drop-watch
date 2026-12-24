"""Dec 21, 2026: ARCH Art Supplies (San Francisco, California), shop #30. Owner approval Dec 21, 2026 ("So long as their boilerplate is okay, lets do it").

Every ARCH URL was checked live on its Shopify .js endpoint before it was added. See docs/arch-art-supplies-2026-12-21.md."""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

BASE = "https://shop.archsupplies.com/products/"
# Five Dec 19 ARCH URLs that returned 404 on Dec 21, 2026. They are left out.
DEAD_DEC19 = {
    "hobonichi-techo-hon-2027-a6-bow-tie-sheep-sheep-sheep",
    "hobonichi-techo-cover-2027-a6-v-a-series-strawberry-thief",
    "hobonichi-techo-cover-2027-a5-yumi-kitagishi-white-cat-village",
    "hobonichi-techo-cover-2027-a5-v-a-series-blackthorn",
    "hobonichi-techo-weeks-2027-english-shirt-fabric-graph-plaid",
}
# Two Dec 22, 2026 ARCH URLs that returned 404. Owner-approved removal.
# The live lookalike hobonichi-techo-weeks-mega-2027-english-colors-canaria-yellow stays.
DEAD_DEC22 = {
    "hobonichi-techo-weeks-2027-english-colors-canaria-yellow",
    "hobonichi-techo-weeks-mega-2027-english-colors-sea-glass",
}
# Four Dec 24, 2026 ARCH URLs that returned 404. Owner-approved removal.
DEAD_DEC24 = {
    "hobonichi-techo-weeks-2027-english-v-a-series-welcome",
    "hobonichi-techo-weeks-2027-english-paper-series-smooth-lavender-milk",
    "hobonichi-techo-weeks-2027-english-colors-midnight-blue",
    "hobonichi-techo-weeks-2027-colors-sea-glass",
}


def git_show(ref_path):
    return subprocess.run(["git", "show", ref_path], cwd=ROOT, capture_output=True, text=True)


class ArchArtSuppliesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.canon = {c["id"]: c for c in cls.cfg["canonical"]}
        cls.shop = next(s for s in cls.cfg["stores"] if s["id"] == "arch")
        cls.stock_doc = json.loads((ROOT / "data" / "stock.json").read_text())
        cls.stock = {p["url"]: p for p in cls.stock_doc["products"]}

    def test_shop_entry_is_active_shopify(self):
        s = self.shop
        self.assertEqual(s["name"], "ARCH Art Supplies")
        self.assertEqual(s["url"], "https://shop.archsupplies.com/")
        self.assertEqual(s["platform"], "shopify")
        self.assertEqual(s["country"], "US")
        self.assertFalse(s.get("link_only"))
        self.assertNotIn("brand", s)  # a Hobonichi shop, not a dot grid brand store
        self.assertNotIn("partner_priority", s)  # partners stay Bosc, then Laywine's
        self.assertIn("San Francisco", s["note"])

    def test_partner_order_unchanged(self):
        self.assertEqual(site.PARTNER_LEAD, ("bosc", "laywines"))
        self.assertEqual(site.PRIORITY_SHOPS, {"bosc", "laywines"})

    def test_rows_are_well_formed_and_live_checked(self):
        rows = self.shop["products"]
        self.assertEqual(len(rows), 76)  # Dec 24, 2026: four more dead ARCH 404 listings removed, owner-approved
        hobo = [p for p in rows if not p.get("section")]
        everyday = [p for p in rows if p.get("section") == "everyday"]
        self.assertEqual(len(hobo), 57)  # Dec 24, 2026: Welcome, Lavender Milk, Midnight Blue, and Sea Glass 404s removed
        self.assertEqual(len(everyday), 19)
        urls = [p["url"] for p in rows]
        self.assertEqual(len(urls), len(set(urls)))
        for p in rows:
            self.assertTrue(p["url"].startswith(BASE), p["url"])
            self.assertRegex(p["url"], r"^https://shop\.archsupplies\.com/products/[a-z0-9-]+(\?variant=\d+)?$")
            self.assertIn(p["canonical"], self.canon)
            if "variant=" in p["url"]:
                self.assertEqual(int(p["url"].split("variant=")[1]), p["variant_id"])
            self.assertIn(p["url"], self.stock, p["url"])
            row = self.stock[p["url"]]
            self.assertEqual(row["store_id"], "arch")
            self.assertIn(row["status"], {"in_stock", "sold_out", "preorder", "coming_soon"}, p["url"])
            self.assertNotEqual(row["status"], "unknown", p["url"])
        arch_rows = [r for r in self.stock_doc["products"] if r["store_id"] == "arch"]
        self.assertEqual(len(arch_rows), 76)  # Dec 24, 2026: four more dead ARCH 404 listings removed, owner-approved
        self.assertEqual(sum(r["status"] == "unknown" for r in arch_rows), 0)

    def test_everyday_rows(self):
        everyday = [p for p in self.shop["products"] if p.get("section") == "everyday"]
        ids = sorted(p["canonical"] for p in everyday)
        self.assertEqual(ids, sorted([
            "hobo-graph-a5", "hobo-graph-a6", "hobo-lined-a5", "hobo-lined-a6", "hobo-blank-a5", "hobo-blank-a6",
            "hobo-makino-a5", "hobo-makino-a6", "hobo-moomin-a5", "hobo-moomin-a6",
            "rhodia-pad-16-graph", "rhodia-pad-16-graph", "rhodia-pad-18-graph", "rhodia-pad-18-graph",
            *(["lt-weekly-nb-dotted-a5-2027"] * 5),
        ]))
        # ARCH's Leuchtturm1917 A5 Weekly Planner & Notebook is the dotted hardcover (barcodes match Leuchtturm1917 US dotted),
        # not the ruled lt-weekly-nb-medium-2027.
        self.assertNotIn("lt-weekly-nb-medium-2027", ids)

    def test_english_weeks_only_and_dead_urls_left_out(self):
        handles = {p["url"][len(BASE):].split("?")[0] for p in self.shop["products"]}
        self.assertIn("hobonichi-techo-weeks-mega-2027-english-colors-canaria-yellow", handles)
        for p in self.shop["products"]:
            handle = p["url"][len(BASE):].split("?")[0]
            self.assertNotIn(handle, DEAD_DEC19)
            self.assertNotIn(handle, DEAD_DEC22)
            self.assertNotIn(handle, DEAD_DEC24)
            if p["canonical"].startswith("weeks"):
                self.assertNotIn("japanese", handle, p["url"])
                self.assertNotIn("JAPANESE", p["source_title"], p["url"])

    def test_no_designphil_or_midori(self):
        blob = json.dumps(self.shop)
        for word in ("MIDORI", "Midori", "Traveler", "Designphil"):
            self.assertNotIn(word, blob)

    def test_ink_change_log_has_no_arch_events(self):
        # ARCH is a Hobonichi/everyday shop. Stock changes after the Dec 21 first check stay in data/changes.json.
        changes = json.loads((ROOT / "data" / "inks" / "changes.json").read_text())
        self.assertFalse([c for c in changes if c.get("store_id") == "arch"])

    def test_change_logs_untouched_by_this_branch(self):
        # The scheduled checker keeps appending to main's change logs, so compare with this branch's merge base.
        mb = subprocess.run(["git", "merge-base", "HEAD", "origin/main"], cwd=ROOT, capture_output=True, text=True)
        ref = mb.stdout.strip() if mb.returncode == 0 and mb.stdout.strip() else "HEAD"
        for rel in ("data/changes.json", "data/inks/changes.json"):
            base = git_show(f"{ref}:{rel}")
            if base.returncode != 0:
                self.skipTest(f"{ref}:{rel} not available")
            self.assertEqual((ROOT / rel).read_text(), base.stdout, rel)

    def test_shop_count_is_30_everywhere(self):
        self.assertEqual(site.N_STORES, 30)
        home = (ROOT / "site" / "index.html").read_text()
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", home)
        self.assertIn('content="Live stock at 30 shops:', home)
        # "29 shops" may still appear as the Everyday notebooks section count; the site-wide total must be 30.
        self.assertNotRegex(home, r"(Live stock at|We check|shops across all trackers[^0-9]{0,20})29")
        self.assertNotIn("at 29 shops", home)
        for rel in ("about/index.html", "everyday-notebooks/index.html"):
            text = (ROOT / "site" / rel).read_text()
            self.assertIn("ARCH Art Supplies", text, rel)
        self.assertIn("It checks 30 shops", (ROOT / "site" / "llms.txt").read_text())
        readme = (ROOT / "README.md").read_text()
        self.assertIn("The site checks 30 shops", readme)
        self.assertEqual(json.loads((ROOT / "site" / "assets" / "brand" / "og-image.json").read_text())["shops"], 30)

    def test_one_signup_form_per_page(self):
        for rel in ("index.html", "about/index.html", "everyday-notebooks/index.html", "hobonichi-restock-tracker/index.html"):
            html = (ROOT / "site" / rel).read_text()
            forms = re.findall(r"<form\b[^>]*>", html)
            signups = [f for f in forms if "subscribe" in f or "signup" in f or "kit" in f.lower()]
            self.assertLessEqual(len(signups), 1, (rel, signups))


if __name__ == "__main__":
    unittest.main()
