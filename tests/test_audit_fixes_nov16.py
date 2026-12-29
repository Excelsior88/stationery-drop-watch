"""Fixes from the Nov 16 2026 site audit: breadcrumbs, About copy, homepage restock switch, checker push."""
import datetime as dt
import html
import json
import re
import unittest
from pathlib import Path

import yaml

import scripts.build_site as site

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


def crumb_names(doc):
    nav = re.search(r'<nav class="crumbs" aria-label="Breadcrumb">(.*?)</nav>', doc, re.S).group(1)
    return [html.unescape(re.sub(r"<[^>]+>", "", p)).strip() for p in nav.split('<span aria-hidden="true">›</span>')]


def ld_crumb_names(doc):
    for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S):
        data = json.loads(raw)
        for d in data if isinstance(data, list) else [data]:
            if d.get("@type") == "BreadcrumbList":
                return [i["name"] for i in d["itemListElement"]]
    return None


class BreadcrumbTests(unittest.TestCase):
    def test_hobonichi_trackers_and_designs_sit_under_the_hub(self):
        weeks = (SITE / "hobonichi-weeks-2027/index.html").read_text()
        self.assertEqual(crumb_names(weeks), ["Home", "Hobonichi tracker", "Weeks"])
        self.assertEqual(ld_crumb_names(weeks), ["Home", "Hobonichi tracker", "Weeks"])
        star = (SITE / "hobonichi-weeks-2027/starlight/index.html").read_text()
        self.assertEqual(crumb_names(star), ["Home", "Hobonichi tracker", "Weeks", "tanakadaisuke: Starlight"])
        self.assertEqual(ld_crumb_names(star), ["Home", "Hobonichi tracker", "Weeks", "tanakadaisuke: Starlight"])
        self.assertIn('<a href="/hobonichi-restock-tracker/">Hobonichi tracker</a>', star)

    def test_other_sections_stay_top_level(self):
        # Stag folded into the A&O page on Nov 27, 2026; Storybook in Navy keeps its own page
        navy = (SITE / "dot-grid-journal-restock-tracker/archer-and-olive-storybook-navy/index.html").read_text()
        self.assertEqual(crumb_names(navy), ["Home", "Dot grid journals", "Archer and Olive Storybook in Navy"])
        tn = (SITE / "travelers-company-limited-edition/index.html").read_text()
        self.assertEqual(crumb_names(tn), ["Home", "Why Traveler's Company and MIDORI are gone"])

    def test_shop_crumb_matches_the_nav(self):
        shop = (SITE / "shop/index.html").read_text()
        self.assertEqual(crumb_names(shop), ["Home", "Shop"])
        self.assertEqual(ld_crumb_names(shop), ["Home", "Shop"])
        self.assertIn("<h1>Our planners and journals</h1>", shop)


class AboutTests(unittest.TestCase):
    def test_no_coming_soon_and_hamtramck_line_stays(self):
        about = (SITE / "about" / "index.html").read_text()
        self.assertNotIn("tag-soon", about)
        self.assertNotIn("Coming soon", about)
        self.assertNotIn("coming soon", about)
        self.assertIn("Stationery Drop Watch is built in Hamtramck, Michigan.</p>", about)
        self.assertIn("The couple behind Drop Watch</h2>", about)


class HomeRestockSwitchTests(unittest.TestCase):
    def test_all_lists_sold_out_restocks_in_time_order_like_the_hub(self):
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
        product = {"url": "https://example.test/hub-restock", "status": "sold_out", "section": "hobonichi",
                   "store_id": "fixture", "store": "Fixture", "label": "Hub Restock", "type": "Book"}
        event = {"url": product["url"], "to": "in_stock", "from": "sold_out", "at": now,
                 "label": product["label"], "store": product["store"]}
        orig_products, orig_changes = site.stock["products"], site.changes
        try:
            site.stock["products"] = list(orig_products) + [product]
            site.changes = list(orig_changes) + [event]
            home = site.build_index()
        finally:
            site.stock["products"] = orig_products
            site.changes = orig_changes
        self.assertNotIn("feed-fold", home)
        self.assertNotIn("Show earlier restocks", home)
        self.assertIn('class="restock-all" checked', home)
        self.assertIn('class="restock-in"', home)
        css = (SITE / "assets/style.css").read_text()
        self.assertNotIn("feed-fold", css)
        self.assertIn('.restocks:has(.restock-in:checked) .feed-item:not([data-now="in_stock"]){display:none}', css)
        self.assertNotIn("feed-fold", (SITE / "assets/app.js").read_text())


class CheckerWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.wf = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
        self.steps = self.wf["jobs"]["check"]["steps"]

    def test_one_checker_at_a_time(self):
        # Scrape, push rebuild, and Pages deploy share one production lock.
        concurrency = self.wf["concurrency"]
        self.assertFalse(concurrency["cancel-in-progress"])
        self.assertEqual(concurrency["group"], "sdw-production-publish")

    def test_run_starts_from_latest_main_before_the_checker(self):
        names = [s.get("name") or s.get("uses") for s in self.steps]
        sync = names.index("Start from the latest main")
        self.assertLess(sync, names.index("Run stock checker"))
        self.assertIn("git reset --hard origin/main", self.steps[sync]["run"])

    def test_rejected_push_rewrites_data_instead_of_rebasing_json(self):
        commit = next(s for s in self.steps if s.get("name", "").startswith("Commit data changes"))["run"]
        self.assertNotIn("pull --rebase", commit)
        self.assertNotIn("git rebase", commit)
        self.assertIn("git reset --hard origin/main", commit)
        self.assertIn('cp "$results/stock.json" "$results/changes.json" data/', commit)
        self.assertIn("python scripts/build_site.py", commit)


if __name__ == "__main__":
    unittest.main()
