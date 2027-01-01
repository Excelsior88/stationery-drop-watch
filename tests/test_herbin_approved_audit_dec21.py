"""Dec 21, 2026 approved-Herbin audit (owner: separate follow-up draft PR to audit and clean up the
48 already-approved Herbin 1670/1798/350th entries). All tracked Jacques Herbin inks were permanent
Prestige Collection catalog lines, so none remain on the Limited-Edition Inks tracker."""
import json, re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


def load(rel):
    return json.loads((ROOT / rel).read_text())


class HerbinApprovedAuditDec21Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = load("inks.json")
        cls.pending = load("data/inks/pending.json")

    def test_no_herbin_inks_tracked(self):
        self.assertEqual([i["id"] for i in self.cfg["inks"] if i["brand"] == "herbin"], [])
        self.assertFalse(any(l for i in self.cfg["inks"] for l in i["listings"] if "herbin" in l["url"].lower()))

    def test_the_48_approved_herbin_finds_are_rejected_with_a_dated_reason(self):
        flipped = [f for f in self.pending if f.get("brand") == "herbin" and "approved_into" in f]
        self.assertEqual(len(flipped), 48)
        for f in flipped:
            self.assertEqual(f["status"], "rejected", f["id"])
            self.assertEqual(f["rejected_at"], "2026-12-21", f["id"])
            self.assertIn("permanent", f["rejected_reason"])
        self.assertFalse(any(f["status"] == "approved" and f.get("brand") == "herbin" for f in self.pending))

    def assert_herbin_audit(self, rows):
        # PR #290 audited a fixed cohort. Daily discovery keeps adding new candidates.
        audited = [f for f in rows if f.get("brand") == "herbin" and f.get("rejected_at") == "2026-12-21"]
        herbin = [f for f in audited if "approved_into" not in f and not f.get("ledger_only")]
        self.assertEqual(len(herbin), 60)
        self.assertEqual(len({f["id"] for f in herbin}), 60)
        for f in herbin:
            self.assertEqual(f["status"], "rejected", f["id"])

        # Catch a second, requeued copy even if it has a new ID or variant query.
        ids = {f["id"] for f in audited}
        urls = {f["url"].split("?")[0] for f in audited}
        for f in rows:
            if f["status"] == "pending":
                self.assertNotIn(f["id"], ids)
                self.assertNotIn(f["url"].split("?")[0], urls)

    def test_the_60_herbin_rows_rejected_by_the_pending_audit_stay_rejected(self):
        self.assert_herbin_audit(self.pending)

    def test_new_discovery_is_allowed_but_requeueing_an_audited_ink_is_not(self):
        new = dict(id="new", brand="sailor", status="pending", url="https://example.test/new")
        for brand in ("sailor", "herbin"):
            with self.subTest(brand=brand):
                self.assert_herbin_audit([*self.pending, dict(new, brand=brand)])
        old = next(f for f in self.pending if f.get("brand") == "herbin" and f.get("rejected_at") == "2026-12-21")
        for duplicate in (dict(new, id=old["id"]), dict(new, url=old["url"].split("?")[0] + "?variant=123")):
            with self.subTest(duplicate=duplicate), self.assertRaises(AssertionError):
                self.assert_herbin_audit([*self.pending, duplicate])

    def test_every_removed_listing_is_remembered_so_discovery_cannot_requeue_it(self):
        seen = load("data/inks/discovery.json")["seen"]
        pend_bases = {f["url"].split("?")[0] for f in self.pending if f["status"] != "pending"}
        ledger = [f for f in self.pending if f.get("ledger_only")]
        self.assertEqual(len(ledger), 39)
        for f in ledger:
            self.assertEqual(f["status"], "rejected")
            h = re.search(r"/products/([^/?#]+)", f["url"]).group(1)
            self.assertIn(h, seen[f["store_id"]], f["id"])
            self.assertIn(f["url"], pend_bases)

    def test_public_ink_stock_has_no_herbin_rows(self):
        rows = load("data/inks/stock.json")["products"]
        self.assertFalse(any(str(r.get("ink_id", "")).startswith("herbin") and not r.get("hidden") for r in rows))
        pub = load("site/data/inks/stock.json")["products"]
        self.assertFalse(any("herbin" in r["url"].lower() for r in pub))

    def test_pages_drop_herbin_and_old_brand_page_redirects(self):
        hub = (SITE / "limited-edition-fountain-pen-ink" / "index.html").read_text()
        self.assertNotIn('id="brand-herbin"', hub)
        self.assertNotIn("1670 Anniversary inks", hub)
        self.assertEqual(hub.count('<form class="signup-form'), 1)
        stub = (SITE / "limited-edition-fountain-pen-ink" / "jacques-herbin" / "index.html").read_text()
        self.assertIn('http-equiv="refresh"', stub)
        self.assertIn("limited-edition-fountain-pen-ink/", stub)
        self.assertNotIn("jacques-herbin", (SITE / "sitemap.xml").read_text())
        for rel in ("index.html", "about/index.html", "llms.txt"):
            self.assertNotIn("Jacques Herbin", (SITE / rel).read_text(), rel)
        for slug in ("diamine", "sailor", "robert-oster", "wearingeul", "ferris-wheel-press"):
            self.assertNotIn("jacques-herbin", (SITE / "limited-edition-fountain-pen-ink" / slug / "index.html").read_text(), slug)
        self.assertNotIn("herbin", (SITE / "data" / "search-index.json").read_text().lower())

    def test_hobonichi_changes_untouched(self):
        self.assertFalse(any("herbin" in json.dumps(c).lower() for c in load("data/changes.json")))


if __name__ == "__main__":
    unittest.main()
