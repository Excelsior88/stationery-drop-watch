"""Dec 12, 2026: collapsible brand sections on the dot grid tracker (owner t3040u, t3041u).
The Hobonichi tracker's family block (details.fam-block), one per brand, closed on load, with jump links and live counts."""
import json
import re
import unittest
from pathlib import Path

import scripts.build_site as site
from brand_tallies import expected_brand_tallies

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
PAGE = (SITE / "dot-grid-journal-restock-tracker" / "index.html").read_text()
APP = (SITE / "assets" / "app.js").read_text()
CSS = (SITE / "assets" / "style.css").read_text()
BLOCK = re.compile(r'<details class="fam-block brand-accordion" id="(brand-[a-z0-9-]+)">\s*<summary><span class="fam-name">(.*?)</span><span class="fam-meta" data-brand-count>(.*?)</span></summary>')


class DotGridBrandAccordionTests(unittest.TestCase):
    def test_one_closed_block_per_brand_with_listings(self):
        blocks = BLOCK.findall(PAGE)
        stock = json.loads((ROOT / "data" / "stock.json").read_text())
        self.assertGreaterEqual(len(blocks), 3)
        self.assertEqual(len({b[0] for b in blocks}), len(blocks))
        self.assertEqual(len(re.findall(r'<details class="fam-block brand-accordion"', PAGE)), len(blocks))
        self.assertNotRegex(PAGE, r'<details class="fam-block brand-accordion"[^>]*\sopen')
        names = [b[1] for b in blocks]
        self.assertEqual(names[0], "Archer and Olive")
        self.assertEqual({bid: tally for bid, _, tally in blocks},
                         expected_brand_tallies(site, site.DOTGRID_SLUG))
        self.assertGreater(len(stock["products"]), 1000)

    def test_every_product_table_sits_inside_a_brand_and_rows_are_unchanged(self):
        inside = "".join(re.findall(r'<div class="fam-products">(.*?)\n</details>', PAGE, re.S))
        self.assertEqual(inside.count("<tr "), PAGE.count("<tr "))
        self.assertNotIn("group-fold", PAGE.split('id="tracker"', 1)[1].split("Good to know", 1)[0])

    def test_jump_links_match_blocks_and_show_counts(self):
        nav = re.search(r'<nav class="brand-jump" aria-label="Browse by brand">(.*?)</nav>', PAGE, re.S).group(1)
        jumps = re.findall(r'<a class="brand-pill" href="#(brand-[a-z0-9-]+)" data-brand-jump="\1"><span class="brand-pill-name">(.*?)</span><span class="brand-pill-count" data-brand-count>(.*?)</span></a>', nav)
        self.assertEqual([(b[0], b[1], b[2]) for b in BLOCK.findall(PAGE)], jumps)
        self.assertLess(PAGE.index('class="brand-jump"'), PAGE.index('class="fam-block brand-accordion"'))

    def test_filter_form_keeps_expand_all_and_partner_order(self):
        self.assertIn("data-group-toggle", PAGE)
        self.assertIn('data-filter="store"', PAGE)
        self.assertIn('details.fam-block', APP)  # the shared Expand all / Collapse all button covers brand blocks

    def test_js_and_css_hooks(self):
        for needle in ("details.brand-accordion", "data-brand-jump", "fullTally", "prefers-reduced-motion", "preFilter"):
            self.assertIn(needle, APP)
        for needle in (".brand-pill", ".brand-jump", ".brand-accordion>summary::before{transition"):
            self.assertIn(needle, CSS)

    def test_single_brand_and_hobonichi_pages_are_not_brand_blocks(self):
        # Archer and Olive is one maker, so it stays a product list. Hobonichi already collapses by format.
        for p in ("archer-and-olive-dot-grid-journal", "hobonichi-restock-tracker"):
            self.assertNotIn("brand-accordion", (SITE / p / "index.html").read_text())

    def test_cache_bust_versions_match_assets(self):
        import hashlib
        for name in ("style.css", "app.js"):
            v = hashlib.md5((SITE / "assets" / name).read_bytes()).hexdigest()[:8]
            self.assertIn(f"assets/{name}?v={v}", PAGE)


if __name__ == "__main__":
    unittest.main()
