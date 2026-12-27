"""Visual Audit PR B (Dec 27, 2026): filtered card copy, sold-out wording,
watchlist/Shop affordances, and /api/email-prefs button hierarchy.
"""
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

CSS = (ROOT / "site" / "assets" / "style.css").read_text(encoding="utf-8")
APP = (ROOT / "site" / "assets" / "app.js").read_text(encoding="utf-8")
PREFS = (ROOT / "site" / "functions" / "api" / "email-prefs.js").read_text(encoding="utf-8")
HOME = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
EVERYDAY = (ROOT / "site" / "everyday-notebooks" / "index.html").read_text(encoding="utf-8")
BRAND = (ROOT / "site" / "everyday-notebooks" / "leuchtturm1917" / "index.html").read_text(encoding="utf-8")


def run_filter_copy(script):
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout or "node filter copy failed")
    return json.loads(proc.stdout)


COPY_BOOT = r"""
const fs = require("fs");
const vm = require("vm");
const APP = fs.readFileSync("site/assets/app.js", "utf8");
const document = {
  getElementById: () => null,
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener() {},
  documentElement: { style: { setProperty() {} }, classList: { add() {} } },
  body: { insertBefore() {}, firstChild: null },
  createElement: () => ({ style: {}, setAttribute() {}, append() {}, addEventListener() {} }),
};
const context = {
  document,
  location: { pathname: "/", search: "", hash: "", href: "", replace() {} },
  history: { replaceState() {}, pushState() {} },
  URLSearchParams,
  fetch: async () => ({ ok: false }),
  console,
  setTimeout,
  clearTimeout,
  addEventListener() {},
  matchMedia() { return { matches: false }; },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  requestAnimationFrame: (fn) => { fn(); return 1; },
};
context.window = context;
context.globalThis = context;
vm.createContext(context);
vm.runInContext(APP, context);
const F = context.DropWatchFilters;
"""


class VisualAuditPrBTests(unittest.TestCase):
    def test_homepage_title_unchanged(self):
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", HOME)

    def test_v5_filtered_copy_has_no_duplicate_sentence_and_labels_scopes(self):
        self.assertIn("writeFilteredTally", APP)
        self.assertIn("See every shop listing \\u2192", APP)
        self.assertIn("tally-primary", APP)
        self.assertIn("tally-secondary", APP)
        self.assertIn("filteredBrandCopy", APP)
        self.assertIn("filtersOn", APP)
        self.assertNotIn("shopLine.append(document.createTextNode(copy + \". \"));", APP)
        result = run_filter_copy(COPY_BOOT + r"""
const listings = [
  { s: "atlas", st: "in_stock", n: "Atlas Stationers" },
  { s: "atlas", st: "sold_out", n: "Atlas Stationers" },
  { s: "atlas", st: "in_stock", n: "Atlas Stationers" },
  { s: "goulet", st: "in_stock", n: "The Goulet Pen Company" },
];
const matched = F.matchingListings(listings, { store: "atlas", status: "in_stock" });
const parts = F.filteredCardParts(listings, matched, { store: "atlas", status: "in_stock" });
const brand = F.filteredBrandCopy(listings, matched, { store: "atlas", status: "in_stock" }, "414 of 680 in stock");
process.stdout.write(JSON.stringify({ parts, copy: F.filteredCardCopy(listings, matched, { store: "atlas", status: "in_stock" }), brand }));
""")
        self.assertEqual(result["parts"]["primary"], "Atlas Stationers · 2 of 3 listings in stock")
        self.assertIn("All shops ·", result["parts"]["secondary"])
        self.assertEqual(result["copy"].count("Atlas Stationers"), 1)
        self.assertIn("matching listings at Atlas Stationers", result["brand"])
        self.assertIn("All shops · 414 of 680 in stock", result["brand"])
        self.assertNotIn("100 in stock · 100 matching", result["brand"])

    def test_v5_ink_shop_line_is_marked_so_clear_can_restore_it(self):
        self.assertIn('c.querySelector("[data-shop-line]")', APP)
        self.assertIn('line.dataset.shopLine = "1"', APP)
        self.assertIn("shopLine.dataset.fullHtml", APP)
        ink = (ROOT / "site" / "limited-edition-fountain-pen-ink" / "index.html").read_text(encoding="utf-8")
        self.assertGreaterEqual(ink.count("See every shop listing"), 42)
        self.assertIn("listings in stock or on preorder at", ink)

    def test_v5_sort_only_does_not_rewrite_unfiltered_copy(self):
        self.assertIn("const filtersOn = !!(qRaw.trim() || store || status || size || lang || country);", APP)
        self.assertIn("if (filtersOn) {", APP)
        self.assertIn("const text = !filtersOn ? b.dataset.fullTally : filteredBrandCopy", APP)
        self.assertIn("tr.hidden = filtersOn && !hit;", APP)
        self.assertNotIn("tr.hidden = active && !hit;", APP)

    def test_v6_store_sold_out_leads_with_sold_out_count(self):
        result = run_filter_copy(COPY_BOOT + r"""
const listings = [
  { s: "atlas", st: "in_stock", n: "Atlas Stationers" },
  { s: "atlas", st: "sold_out", n: "Atlas Stationers" },
  { s: "atlas", st: "in_stock", n: "Atlas Stationers" },
  { s: "goulet", st: "in_stock", n: "The Goulet Pen Company" },
];
const matched = F.matchingListings(listings, { store: "atlas", status: "sold_out" });
const parts = F.filteredCardParts(listings, matched, { store: "atlas", status: "sold_out" });
process.stdout.write(JSON.stringify(parts));
""")
        self.assertEqual(result["primary"], "Atlas Stationers · 1 sold-out listing · 2 available")
        self.assertNotIn("2 of 3 listings in stock", result["primary"])

    def test_v6_overlapping_and_disjoint_sold_out_wording(self):
        result = run_filter_copy(COPY_BOOT + r"""
const overlap = [
  { s: "atlas", st: "sold_out", n: "Atlas Stationers" },
  { s: "atlas", st: "in_stock", n: "Atlas Stationers" },
  { s: "goulet", st: "in_stock", n: "The Goulet Pen Company" },
];
const disjoint = [
  { s: "atlas", st: "sold_out", n: "Atlas Stationers" },
  { s: "goulet", st: "in_stock", n: "The Goulet Pen Company" },
];
const overlapMatched = F.matchingListings(overlap, { status: "sold_out" });
const disjointMatched = F.matchingListings(disjoint, { status: "sold_out" });
process.stdout.write(JSON.stringify({
  overlap: F.filteredCardParts(overlap, overlapMatched, { status: "sold_out" }),
  disjoint: F.filteredCardParts(disjoint, disjointMatched, { status: "sold_out" }),
  overlapNote: F.soldOutShopNote(overlap, overlapMatched),
  disjointNote: F.soldOutShopNote(disjoint, disjointMatched),
}));
""")
        self.assertIn("1 sold-out listing", result["overlap"]["primary"])
        self.assertIn("another variant in stock", result["overlap"]["primary"])
        self.assertNotIn("other shop", result["overlap"]["primary"])
        self.assertIn("other shop has stock", result["disjoint"]["primary"])
        self.assertNotIn("another variant", result["disjoint"]["primary"])
        self.assertEqual(result["overlapNote"], "2 shops have another variant in stock")
        self.assertEqual(result["disjointNote"], "1 other shop has stock")

    def test_v6_other_status_filters_lead_with_selected_condition(self):
        result = run_filter_copy(COPY_BOOT + r"""
const listings = [
  { s: "atlas", st: "preorder", n: "Atlas Stationers" },
  { s: "atlas", st: "in_stock", n: "Atlas Stationers" },
  { s: "atlas", st: "unknown", n: "Atlas Stationers" },
  { s: "atlas", st: "coming_soon", n: "Atlas Stationers" },
];
process.stdout.write(JSON.stringify({
  preorder: F.conditionLead(listings, "preorder"),
  unknown: F.conditionLead(listings, "unknown"),
  coming: F.conditionLead(listings, "coming_soon"),
  storePre: F.filteredCardParts(listings, F.matchingListings(listings, { store: "atlas", status: "preorder" }), { store: "atlas", status: "preorder" }),
}));
""")
        self.assertEqual(result["preorder"], "1 preorder listing · 1 in stock")
        self.assertEqual(result["unknown"], "1 listing couldn't be checked")
        self.assertEqual(result["coming"], "1 listing not yet on sale")
        self.assertTrue(result["storePre"]["primary"].startswith("Atlas Stationers · 1 preorder listing"))

    def test_v10_watchlist_shop_and_email_prefs_hierarchy(self):
        self.assertIn("min-height:44px;min-width:44px", CSS)
        self.assertIn("nav.brand-jump a.brand-pill,nav.brand-jump .brand-pill-name,nav.brand-jump .brand-pill-count{white-space:normal}", CSS)
        self.assertIn(".alert-item-btn{", CSS)
        self.assertIn("border-radius:10px", CSS)
        self.assertIn(".badge.restock-count{", CSS)
        self.assertIn(".stock td.shop-action a,a.shop-action,.compare-shops a.shop-action{color:var(--accent);font-weight:700;text-decoration:underline;", CSS)
        self.assertIn('content:" \\2192"', CSS)
        self.assertIn('btn.textContent = on ? "On watchlist"', APP)
        self.assertIn('class="alert-item-btn"', EVERYDAY)
        self.assertIn(">Shop</a>", BRAND)
        self.assertIn('class="btn"', PREFS)
        self.assertIn('class="back-link"', PREFS)
        self.assertIn("Back to the site", PREFS)
        self.assertNotIn('<a class="btn" href="${HOME}">Back to the site</a>', PREFS)
        self.assertIn(".back-link{", PREFS)
        self.assertIn("background:#a8452e", PREFS)
        self.assertIn('data-size="flexible"', PREFS)
        self.assertNotIn(".email-prefs .btn", CSS)
        self.assertNotIn("a.back-link", CSS)
        built = site.build_index()
        self.assertEqual(built.count("kit-signup-form"), 1)
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", built)
