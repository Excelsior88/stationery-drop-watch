"""30-day restock counts: URL-to-canonical mapping, design-page copy, hub badges."""
import datetime as dt
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

NOW = "2026-12-26T03:35:06+00:00"
OLD_START = "2026-10-25T21:40:51+00:00"  # more than 30 days before NOW
NEW_START = "2026-12-12T15:00:00+00:00"  # fewer than 30 days before NOW

PRODUCTS = [
    {"url": "https://shop-a.example/midnight", "canonical": "weeks-midnight-blue",
     "label": "Midnight Blue", "first_seen": OLD_START},
    {"url": "https://shop-b.example/other-title", "canonical": "weeks-midnight-blue",
     "label": "Weeks Colors Midnight Blue", "first_seen": OLD_START},
    {"url": "https://shop-a.example/canaria", "canonical": "weeks-canaria-yellow",
     "label": "Midnight Blue", "first_seen": OLD_START},  # same label, different product
    {"url": "https://shop-a.example/candy", "canonical": "weeks-candy-dream",
     "label": "Candy Dream", "first_seen": NEW_START},
]


def event(url, at, frm="sold_out", to="in_stock", label="ignored"):
    return {"url": url, "at": at, "from": frm, "to": to, "label": label, "store": "Shop", "store_id": "shop"}


class RestockCountHelpers(unittest.TestCase):
    def test_url_maps_to_canonical_and_never_uses_label(self):
        mapping = site.url_canonical_map(PRODUCTS)
        self.assertEqual(mapping["https://shop-a.example/midnight"], "weeks-midnight-blue")
        self.assertEqual(mapping["https://shop-b.example/other-title"], "weeks-midnight-blue")
        # Same label as Midnight Blue, different URL: must stay Canaria Yellow.
        self.assertEqual(mapping["https://shop-a.example/canaria"], "weeks-canaria-yellow")
        self.assertNotIn("Midnight Blue", mapping)

    def test_restock_count_uses_url_match_and_restock_semantics(self):
        changes = [
            event("https://shop-a.example/midnight", "2026-12-20T12:00:00+00:00"),
            event("https://shop-b.example/other-title", "2026-12-21T12:00:00+00:00",
                  frm="coming_soon", to="preorder"),
            event("https://shop-a.example/canaria", "2026-12-22T12:00:00+00:00",
                  label="Midnight Blue"),  # label matches midnight, URL is canaria
            event("https://shop-a.example/midnight", "2026-12-23T12:00:00+00:00",
                  frm="coming_soon", to="sold_out"),  # not a restock
            event("https://shop-a.example/midnight", "2026-11-01T12:00:00+00:00"),  # older than 30 days
            event("https://unknown.example/x", "2026-12-20T12:00:00+00:00"),  # no stock URL
        ]
        counts = site.restock_counts_by_canonical(changes, PRODUCTS, now=NOW)
        self.assertEqual(counts.get("weeks-midnight-blue"), 2)
        self.assertEqual(counts.get("weeks-canaria-yellow"), 1)
        self.assertNotIn("weeks-candy-dream", counts)

    def test_design_copy_full_window_zero_and_positive(self):
        self.assertEqual(
            site.restock_count_copy(0, OLD_START, now=NOW),
            "No restocks recorded in the last 30 days")
        self.assertEqual(
            site.restock_count_copy(1, OLD_START, now=NOW),
            "Restocked once in the last 30 days")
        self.assertEqual(
            site.restock_count_copy(4, OLD_START, now=NOW),
            "Restocked 4 times in the last 30 days")

    def test_design_copy_short_tracking_window(self):
        self.assertEqual(
            site.restock_count_copy(0, NEW_START, now=NOW),
            "No restocks recorded since we started tracking on Dec 12, 2026")
        self.assertEqual(
            site.restock_count_copy(1, NEW_START, now=NOW),
            "Restocked once since we started tracking on Dec 12, 2026")
        self.assertEqual(
            site.restock_count_copy(3, NEW_START, now=NOW),
            "Restocked 3 times since we started tracking on Dec 12, 2026")
        self.assertFalse(site.tracked_full_window(NEW_START, now=NOW))
        self.assertTrue(site.tracked_full_window(OLD_START, now=NOW))

    def test_hub_badge_only_when_count_positive(self):
        self.assertEqual(site.restock_badge_label(0, OLD_START, now=NOW), "")
        self.assertEqual(site.restock_badge_html(0, OLD_START, now=NOW), "")
        self.assertEqual(site.restock_badge_label(1, OLD_START, now=NOW), "1 restock in 30 days")
        self.assertEqual(site.restock_badge_label(4, OLD_START, now=NOW), "4 restocks in 30 days")
        html = site.restock_badge_html(4, OLD_START, now=NOW)
        self.assertIn('class="badge restock-count"', html)
        self.assertIn("4 restocks in 30 days", html)
        # Short window still badges when count > 0, without claiming a full 30 days.
        self.assertEqual(site.restock_badge_label(2, NEW_START, now=NOW), "2 restocks")


class RestockCountPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.now = site.stock["run_finished"]
        cls.counts = site.restock_counts_by_canonical()
        cls.starts = site.canonical_tracking_starts()

    def _design(self, pred):
        for d in site.DESIGNS:
            ls = site.design_listings(d)
            if ls and pred(d, ls):
                return d, ls
        self.fail("no design page matched the requested restock-count case")

    def test_live_url_map_covers_filtered_change_urls(self):
        mapping = site.url_canonical_map()
        missing = [c["url"] for c in site.changes if c["url"] not in mapping]
        self.assertEqual(missing, [])
        # A label is not a key.
        labels = {p["label"] for p in site.stock["products"]}
        self.assertTrue(labels)
        self.assertFalse(labels & set(mapping))

    def test_design_page_shows_line_under_hero_for_zero_and_positive_counts(self):
        def full_window(ls):
            return site.tracked_full_window(site.tracking_start_for_listings(ls), now=self.now)

        zero_d, zero_ls = self._design(
            lambda d, ls: full_window(ls) and site.restock_count_for_listings(ls) == 0)
        plus_d, plus_ls = self._design(
            lambda d, ls: full_window(ls) and site.restock_count_for_listings(ls) > 0)
        for d, ls, expect_zero in ((zero_d, zero_ls, True), (plus_d, plus_ls, False)):
            fname, doc = site.build_design(d)
            line = site.restock_count_copy(
                site.restock_count_for_listings(ls), site.tracking_start_for_listings(ls), now=self.now)
            self.assertIn(f'<p class="muted small restock-count-line">{site.E(line)}</p>', doc, fname)
            hero_end = doc.find("</section>", doc.find('<section class="hero'))
            line_at = doc.find('class="muted small restock-count-line"')
            layout_at = doc.find('<div class="layout">')
            self.assertGreater(line_at, hero_end, fname)
            self.assertLess(line_at, layout_at, fname)
            if expect_zero:
                self.assertIn("No restocks recorded in the last 30 days", doc, fname)
            else:
                self.assertRegex(doc, r"Restocked (once|\d+ times) in the last 30 days", fname)

    def test_design_page_short_window_copy(self):
        d, ls = self._design(
            lambda d, ls: not site.tracked_full_window(site.tracking_start_for_listings(ls), now=self.now))
        fname, doc = site.build_design(d)
        started = site.tracking_start_for_listings(ls)
        line = site.restock_count_copy(site.restock_count_for_listings(ls), started, now=self.now)
        self.assertIn("since we started tracking on ", line)
        self.assertNotIn("in the last 30 days", line)
        self.assertIn(site.fmt_track_date(started), line)
        self.assertIn(f'<p class="muted small restock-count-line">{site.E(line)}</p>', doc, fname)

    def test_every_design_page_with_listings_has_the_line(self):
        missing = []
        for d in site.DESIGNS:
            ls = site.design_listings(d)
            if not ls:
                continue
            _, doc = site.build_design(d)
            if 'class="muted small restock-count-line"' not in doc:
                missing.append(site.design_fname(d))
        self.assertEqual(missing, [])

    def test_hobonichi_hub_badges_only_when_count_positive(self):
        rows = site.tracker_rows(site.hobo_products())
        by_canon = {}
        for r in rows:
            if r.get("st") == "link_only" or not r.get("c"):
                continue
            by_canon.setdefault(r["c"], r)
        self.assertTrue(by_canon)
        saw_badge = saw_clean = False
        for canon, row in by_canon.items():
            count = self.counts.get(canon, 0)
            if count > 0:
                self.assertIn("rl", row, canon)
                self.assertTrue(row["rl"].startswith("1 restock") or " restocks" in row["rl"], row["rl"])
                saw_badge = True
            else:
                self.assertNotIn("rl", row, canon)
                saw_clean = True
        self.assertTrue(saw_badge)
        self.assertTrue(saw_clean)
        html = site.compare_product([r for r in rows if r.get("c") == next(
            c for c, row in by_canon.items() if self.counts.get(c, 0) > 0)])
        self.assertIn('class="badge restock-count"', html)
        zero = next(c for c, row in by_canon.items() if self.counts.get(c, 0) == 0)
        html0 = site.compare_product([r for r in rows if r.get("c") == zero])
        self.assertNotIn("restock-count", html0)

    def test_other_hubs_badge_only_positive_counts(self):
        pages = {
            "dot-grid-journal-restock-tracker": site.build_group(
                next(g for g in site.GROUPS if g["slug"] == "dot-grid-journal-restock-tracker"))[1],
            "everyday-notebooks": site.build_group(
                next(g for g in site.GROUPS if g["slug"] == "everyday-notebooks"))[1],
            "field-notes-restock-tracker": site.build_group(
                next(g for g in site.GROUPS if g["slug"] == "field-notes-restock-tracker"))[1],
        }
        for name, doc in pages.items():
            badges = re.findall(r'<span class="badge restock-count">([^<]+)</span>', doc)
            self.assertTrue(badges, name)
            for text in badges:
                self.assertNotRegex(text, r"^0 restocks?")
                self.assertRegex(text, r"^[1-9]\d* restocks?( in 30 days)?$")

    def test_ink_pages_and_homepage_title_are_unchanged_by_this_feature(self):
        home = site.build_index()
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", home)
        ink = (ROOT / "site/limited-edition-fountain-pen-ink/index.html").read_text(encoding="utf-8")
        self.assertNotIn("restock-count-line", ink)
        self.assertNotIn("badge restock-count", ink)
        self.assertNotIn("Restocked once in the last 30 days", ink)


if __name__ == "__main__":
    unittest.main()
