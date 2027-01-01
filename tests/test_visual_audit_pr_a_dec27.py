"""Visual Audit PR A (Dec 27, 2026): compact mobile filters, sticky Filters panel,
scroll-locked mobile menu, hash landings below sticky chrome, Tomoe 320px overflow,
and the homepage How we check stock disclosure collapsed by default.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

CSS = (ROOT / "site" / "assets" / "style.css").read_text(encoding="utf-8")
APP = (ROOT / "site" / "assets" / "app.js").read_text(encoding="utf-8")
HOME = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
EVERYDAY = (ROOT / "site" / "everyday-notebooks" / "index.html").read_text(encoding="utf-8")
TOMOE = (ROOT / "site" / "tomoe-river-planners" / "index.html").read_text(encoding="utf-8")
COUSIN = (ROOT / "site" / "hobonichi-techo-2027-cousin-a5" / "index.html").read_text(encoding="utf-8")


class VisualAuditPrATests(unittest.TestCase):
    def test_homepage_how_we_check_starts_collapsed(self):
        built = site.build_index()
        for doc in (built, HOME):
            self.assertIn('<details class="how-check" id="how-we-check">', doc)
            self.assertIn("<summary>How we check stock</summary>", doc)
        about = (ROOT / "site" / "about" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('id="how-we-check"', about)

    def test_compact_filter_markup_on_trackers(self):
        block = site.tracker_block(site.hobo_products()[:3], site.tracker_rows(site.hobo_products()[:3]), "test")
        for doc in (block, EVERYDAY, TOMOE, COUSIN):
            self.assertIn('class="filter-bar-compact"', doc)
            self.assertIn('class="filter-panel-toggle"', doc)
            self.assertIn('data-filter-match', doc)
            self.assertIn('class="filter-clear-compact" hidden', doc)
            self.assertIn('id="filter-panel"', doc)
            self.assertIn('<details class="filter-more" open>', doc)

    def test_compact_filter_css_keeps_bar_sticky(self):
        self.assertIn("@media (max-width:900px), (max-height:520px)", CSS)
        self.assertIn("html.has-js .filter-bar-compact{display:flex", CSS)
        self.assertIn("html.has-js .filters.is-open .filter-panel{display:flex}", CSS)
        self.assertIn("max-height:calc(100dvh - var(--mast, 4.5rem) - var(--filter-h, 3.5rem) - 8px)", CSS)
        self.assertNotIn(".filters:has(.filter-more[open]){position:static}", CSS)
        self.assertIn(".filters{position:sticky;top:var(--mast);", CSS)

    def test_mobile_menu_is_viewport_constrained(self):
        self.assertIn("max-height:calc(100dvh - var(--mast, 4.5rem) - 12px)", CSS)
        self.assertIn("flex-wrap:nowrap;justify-content:flex-start;align-items:stretch", CSS)
        self.assertIn(".nav-menu .nav-trackers,.nav-menu .nav-rest{display:flex;flex-direction:column;justify-content:flex-start;", CSS)
        self.assertIn("overflow-y:auto;overscroll-behavior:contain", CSS)
        self.assertIn("html.nav-locked{overscroll-behavior:none}", CSS)
        self.assertIn("position:fixed;right:14px;top:calc(var(--mast, 4.5rem) + 4px)", CSS)
        self.assertIn('rootEl.classList.add("nav-locked")', APP)
        self.assertIn("panel.scrollTop = 0", APP)
        self.assertIn("unlockNav", APP)

    def test_hash_landing_accounts_for_sticky_chrome(self):
        self.assertIn(
            ".shop-head,.group-sec,.fam-block,.group-fold,.compare,.group-fold>summary,.compare-head h2,.compare-head h3,.fam-name{scroll-margin-top:calc(var(--mast, 0px) + var(--filter-h, 0px) + 16px)}",
            CSS,
        )
        self.assertIn("window.DropWatchRevealHash", APP)
        self.assertIn("window.DropWatchStickyOffset", APP)
        self.assertIn('fold.querySelector("summary h2, summary .fam-name")', APP)
        self.assertIn('el.matches("details.brand-accordion")', APP)
        self.assertIn('brand.querySelector(":scope > summary")', APP)
        self.assertIn('id="brand-rhodia"', (ROOT / "site" / "dot-grid-journal-restock-tracker" / "index.html").read_text(encoding="utf-8"))
        self.assertIn('id="brand-rhodia"', EVERYDAY)

    def test_tomoe_and_filters_can_shrink_at_320(self):
        self.assertIn(".filters select,.filters input[type=search],.filter-sort,.filter-sort select{min-width:0;max-width:100%}", CSS)
        self.assertIn(".tracker-groups,#tracker,.card-filtered,.layout,.main-col{min-width:0;max-width:100%}", CSS)
        self.assertIn("a.brand-pill{display:inline-flex;flex-wrap:wrap;align-items:baseline;gap:2px 8px;min-height:44px;min-width:0;max-width:100%", CSS)
        self.assertIn("brand-pill", TOMOE)
        self.assertIn('data-filter="sort"', TOMOE)

    def test_compact_clear_hides_until_filters_are_active(self):
        self.assertIn('if (clearBtn) clearBtn.hidden = !n;', APP)
        self.assertIn("html.has-js .filter-clear-compact[hidden]{display:none}", CSS)
        self.assertIn('class="filter-clear-compact" hidden', EVERYDAY)

    def test_homepage_title_unchanged(self):
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", HOME)
