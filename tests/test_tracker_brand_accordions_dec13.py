"""Dec 13, 2026: Everyday notebooks and limited inks use the dot grid brand accordion.

Hobonichi already collapses by format (details.fam-block). Field Notes already uses the same
accordion, grouped by category. Both stay as they are.
"""
import re
import unittest
from pathlib import Path

from brand_tallies import expected_brand_tallies

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

BLOCK = re.compile(
    r'<details class="fam-block brand-accordion" id="(brand-[a-z0-9-]+)">\s*'
    r'<summary><span class="fam-name">(.*?)</span><span class="fam-meta" data-brand-count>(.*?)</span></summary>')
APP = (ROOT / "site" / "assets" / "app.js").read_text()
CSS = (ROOT / "site" / "assets" / "style.css").read_text()


def _tracker(doc):
    return doc.split('id="tracker"', 1)[1].split("<section class=\"card faq\"", 1)[0]


class EverydayBrandAccordionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.group = next(g for g in site.GROUPS if g["slug"] == site.EVERYDAY_SLUG)
        cls.doc = site.build_group(cls.group)[1]
        cls.tracker = _tracker(cls.doc)
        cls.blocks = BLOCK.findall(cls.tracker)

    def test_three_brands_in_owner_order_closed(self):
        self.assertEqual([b[0] for b in self.blocks],
                         ["brand-leuchtturm1917", "brand-rhodia", "brand-archerandolive",
                          "brand-hobonichi", "brand-stalogy", "brand-mnemosyne", "brand-tomoe-river",
                          "brand-sterling-ink", "brand-aura-estelle", "brand-wonderland-222",
                          "brand-yusari", "brand-iroful", "brand-life"])
        self.assertEqual([b[1] for b in self.blocks],
                         ["Leuchtturm1917", "Rhodia", "Archer and Olive", "Hobonichi", "Stalogy",
                          "Maruman Mnemosyne", "Tomoe River", "Sterling Ink", "Aura Estelle",
                          "Wonderland 222", "Nakabayashi Yu-Sari", "Sakae Iroful", "LIFE"])
        self.assertEqual({bid: tally for bid, _, tally in self.blocks},
                         expected_brand_tallies(site, site.EVERYDAY_SLUG))
        self.assertNotRegex(self.tracker, r'<details class="fam-block brand-accordion"[^>]*\sopen')
        self.assertNotIn("group-fold", self.tracker)
        self.assertNotIn('class="shop-head"', self.tracker)

    def test_jump_links_match_blocks_and_every_row_is_inside(self):
        nav = re.search(r'<nav class="brand-jump" aria-label="Browse by brand">(.*?)</nav>', self.tracker, re.S).group(1)
        jumps = re.findall(
            r'<a class="brand-pill" href="#(brand-[a-z0-9-]+)" data-brand-jump="\1">'
            r'<span class="brand-pill-name">(.*?)</span><span class="brand-pill-count" data-brand-count>(.*?)</span></a>',
            nav)
        self.assertEqual(self.blocks, jumps)
        inside = "".join(re.findall(r'<div class="fam-products">(.*?)\n</details>', self.tracker, re.S))
        listings = site.group_listings(self.group) + site.link_listings(self.group["match"])
        self.assertGreater(len(listings), 400)
        brand_pages = "".join(
            (ROOT / "site" / "everyday-notebooks" / slug / "index.html").read_text()
            for _bid, slug, _name in site.EVERYDAY_BRAND_PAGES
            if (ROOT / "site" / "everyday-notebooks" / slug / "index.html").exists())
        for l in listings:
            href = 'href="' + site.E(l["url"]) + '"'
            if l.get("gone_confirmed"):
                self.assertNotIn(href, inside + brand_pages)
                name = site.E(l.get("title") or l["label"])
                rows = re.findall(r'<tr data-store="' + re.escape(l["store_id"]) +
                                  r'" data-status="gone_confirmed"[^>]*>(.*?)</tr>', inside + brand_pages, re.S)
                self.assertTrue(any(name in row and "Listing unavailable" in row and
                                    "href=" not in row for row in rows), l["url"])
            else:
                self.assertTrue(href in inside or href in brand_pages, l["url"])
        self.assertEqual(inside.count('data-store="'), self.tracker.count('data-store="'))
        for cid in ("lt-hardcover-a5-ruled", "lt-hardcover-a5-squared", "lt-hardcover-a5-blank",
                    "rhodia-webbie-a5-lined", "rhodia-pad-16-graph", "ao-a5-lined", "ao-a5-blank"):
            self.assertIn(f'id="{cid}"', inside)

    def test_filters_and_partner_shop_order(self):
        self.assertIn('data-filter="store"', self.doc)
        self.assertIn('data-filter="status"', self.doc)
        self.assertIn('data-filter="q"', self.doc)
        self.assertIn("data-group-toggle", self.doc)
        select = self.doc.split('data-filter="store"', 1)[1].split("</select>", 1)[0]
        opts = re.findall(r'<option value="([^"]*)"', select)
        self.assertEqual(opts[1:3], ["bosc", "laywines"])
        for body in re.findall(r"<tbody>(.*?)</tbody>", self.tracker, re.S):
            ins = re.findall(r'<tr data-store="([^"]+)" data-status="in_stock"', body)
            if "bosc" in ins:
                self.assertEqual(ins[0], "bosc")
            if "bosc" in ins and "laywines" in ins:
                self.assertLess(ins.index("bosc"), ins.index("laywines"))


class InkBrandAccordionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = site.build_inks()[1]
        cls.tracker = _tracker(cls.doc)
        cls.blocks = BLOCK.findall(cls.tracker)

    def test_one_closed_block_per_ink_brand(self):
        names = {b: info["name"] for b, info in site.INK_CFG["brands"].items()}
        expected = []
        for b, info in site.INK_CFG["brands"].items():
            if any(i["brand"] == b and i["id"] not in site.INK_RETIRED
                   and any(r["ink_id"] == i["id"] for r in site.INK_ROWS) for i in site.INK_CFG["inks"]):
                expected.append(("brand-" + b, names[b]))
        self.assertEqual([(i, n) for i, n, _t in self.blocks], expected)
        self.assertTrue(self.blocks)
        for block, _name, tally in self.blocks:
            active = [r for r in site.INK_ROWS if block == "brand-" + r["brand"]
                      and r["ink_id"] not in site.INK_RETIRED]
            known = [r for r in active if r["status"] != "unknown"]
            if known:
                count = sum(r["status"] == "in_stock" for r in known)
                self.assertTrue(tally.startswith(f"{count} of {len(known)} in stock"), block)
            else:
                self.assertEqual(tally, site.E(f"couldn't check these {len(active)} listings"), block)
        self.assertNotRegex(self.tracker, r'brand-accordion"[^>]*\sopen')
        self.assertNotIn('class="shop-head"', self.tracker)
        self.assertNotIn("group-fold", self.tracker)
        self.assertIn("https://www.diamineinks.co.uk/pages/retailers", self.tracker)
        self.assertIn("Diamine&#x27;s retailer list", self.tracker)
        self.assertIn("Jacques Herbin", self.tracker)

    def test_every_ink_row_keeps_its_anchor(self):
        inside = "".join(re.findall(r'<div class="fam-products">(.*?)\n</details>', self.tracker, re.S))
        brand_pages = "".join(
            (ROOT / "site" / "limited-edition-fountain-pen-ink" / slug / "index.html").read_text()
            for _bid, slug, _name in site.INK_BRAND_PAGES
            if (ROOT / "site" / "limited-edition-fountain-pen-ink" / slug / "index.html").exists())
        seen = set()
        for r in site.INK_ROWS:
            href = 'href="' + site.E(r["url"]) + '"'
            if r["ink_id"] in site.INK_RETIRED:
                self.assertFalse(href in inside or href in brand_pages, r["url"])
                continue
            self.assertTrue(href in inside or href in brand_pages, r["url"])
            seen.add(r["ink_id"])
        for ink_id, info in site.INK_RETIRED.items():
            self.assertNotIn(f'id="ink-{ink_id}"', inside)
            retired = self.doc.split("<h2>No longer tracked</h2>", 1)[1].split("</section>", 1)[0]
            self.assertIn(f'<li>{site.E(info["name"])} ', retired)
            self.assertIn(info["sold_out_since"], retired)
        for ink_id in seen:
            self.assertIn(f'id="ink-{ink_id}"', inside)
        self.assertEqual(len(seen), inside.count('class="compare group-sec ink-card"'))

    def test_search_opens_matching_brand_accordions(self):
        self.assertIn('wrap.querySelectorAll(".group-sec")', APP)
        self.assertIn("if (filtersOn) b.open = matches > 0", APP)
        self.assertIn('b.dataset.fullTally', APP)
        self.assertIn('Showing inks that match "', APP)
        self.assertIn("prefers-reduced-motion", APP)
        self.assertIn("data-brand-jump", APP)
        # The shared page filter (everyday notebooks, dot grid, Field Notes) opens a matching brand.
        self.assertIn("if (filtersOn) b.open = matches > 0", APP)
        self.assertIn(".brand-accordion .fam-products>.compare:first-of-type{border-top:0}", CSS)


class UnchangedTrackerTests(unittest.TestCase):
    def test_hobonichi_stays_collapsed_by_format(self):
        doc = site.build_hobo_tracker()
        ids = re.findall(r'<details class="fam-block" id="([^"]+)">', doc)
        self.assertIn("hobonichi-weeks-2027", ids)
        self.assertIn("hobonichi-techo-2027-covers", ids)
        self.assertGreaterEqual(len(ids), 6)
        self.assertNotIn("brand-accordion", doc)
        self.assertTrue(all(" open" not in tag for tag in re.findall(r"<details class=\"fam-block\"[^>]*>", doc)))
        self.assertIn("const open = active || linkedHere", APP)

    def test_field_notes_stays_collapsed_by_category(self):
        g = next(x for x in site.GROUPS if x["slug"] == site.FIELDNOTES_SLUG)
        doc = site.build_group(g)[1]
        blocks = re.findall(r'<details class="fam-block brand-accordion" id="(fold-[a-z]+)">', _tracker(doc))
        self.assertEqual(blocks, ["fold-quarterly", "fold-series", "fold-core"])
        self.assertIn('aria-label="Browse by category"', doc)
        self.assertNotIn('class="card group-fold"', doc)


if __name__ == "__main__":
    unittest.main()
