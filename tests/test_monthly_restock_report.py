"""Monthly Restock Report hub and November 2026 Issue #1 (owner-approved copy, Dec 23, 2026)."""
import html
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SITE = ROOT / "site"
HUB = SITE / "reports" / "index.html"
ISSUE = SITE / "reports" / "2026-11" / "index.html"


def ld_types(doc):
    return [json.loads(block)["@type"] for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S)]


class MonthlyRestockReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = HUB.read_text(encoding="utf-8")
        cls.issue = ISSUE.read_text(encoding="utf-8")
        cls.home = (SITE / "index.html").read_text(encoding="utf-8")

    def test_pages_are_built(self):
        self.assertTrue(HUB.is_file())
        self.assertTrue(ISSUE.is_file())

    def test_issue_title_and_description_are_the_approved_strings(self):
        self.assertIn("<title>November 2026 Restock Report: Sellout Speed · Drop Watch</title>", self.issue)
        self.assertIn(
            'content="In November 2026, 110 restocks began. For the 94 cycles that ended that month, the median time in stock was 2.75 hours and 35% ended within an hour."',
            self.issue,
        )
        self.assertIn("<h1>November 2026 Restock Report</h1>", self.issue)

    def test_issue_keeps_the_approved_headline_numbers(self):
        text = html.unescape(self.issue)
        for needle in ("110", "94", "2.75 h", "35.1%", "1.95 h", "20.11 h", "27.6 hours", "60.6%", "80.9%"):
            self.assertIn(needle, text)

    def test_issue_has_kpi_strip_and_both_charts(self):
        self.assertIn('class="kpi-strip"', self.issue)
        self.assertEqual(self.issue.count('class="kpi-strip"'), 1)
        self.assertIn('id="c1t"', self.issue)
        self.assertIn('id="c2t"', self.issue)
        self.assertIn("official brand stores 1.95 hours (64 cycles)", self.issue)
        self.assertIn("within 1 hour (35.1%), 4 hours (60.6%) and 24 hours (80.9%)", self.issue)
        self.assertNotIn("cdn.jsdelivr", self.issue)
        self.assertNotIn("chart.js", self.issue.lower())

    def test_issue_json_ld_and_one_signup_link(self):
        self.assertEqual(ld_types(self.issue), ["BreadcrumbList", "Article", "Dataset"])
        self.assertEqual(self.issue.count("kit-signup-form"), 0)
        body = self.issue.split('<main id="content"', 1)[1].split("</main>", 1)[0]
        self.assertEqual(body.count('href="/follow/"'), 1)
        self.assertNotIn("data/stock.json", self.issue)
        self.assertNotIn("changes.json", self.issue)
        self.assertNotIn("stock.json", self.issue)

    def test_issue_copy_rules(self):
        body = self.issue.split('<main id="content"', 1)[1].split("</main>", 1)[0]
        low = html.unescape(body).lower()
        self.assertNotIn("bullet journal", low)
        self.assertNotIn("weekday", low)
        self.assertNotRegex(low, r"\$\d")
        self.assertIn("dot grid", low)
        self.assertIn("never ranked against each other", low)

    def test_hub_intro_card_and_json_ld(self):
        self.assertIn("publishes monthly restock speed and availability reports", self.hub)
        self.assertIn("never ranked against each other", self.hub)
        self.assertIn('href="/reports/2026-11/"', self.hub)
        self.assertRegex(self.hub, r'<a href="/reports/2026-11/"><strong>Issue #1')
        self.assertIn("110 restocks began. Of the 94 cycles that ended, 35% closed within 1 hour. Median time in stock was 2.75 h", self.hub)
        self.assertIn("Issue #2 (December 2026) will follow in early January.", self.hub)
        self.assertEqual(ld_types(self.hub), ["BreadcrumbList", "CollectionPage", "Dataset"])
        self.assertEqual(self.hub.count("kit-signup-form"), 0)
        self.assertIn("Creative Commons Attribution 4.0 International (CC BY 4.0)", self.hub)
        self.assertIn("https://creativecommons.org/licenses/by/4.0/", self.hub)
        self.assertIn('href="https://github.com/Excelsior88/stationery-drop-watch-datasets"', self.hub)
        self.assertNotIn("data/stock.json", self.hub)
        self.assertNotIn("changes.json", self.hub.split('<main id="content"', 1)[1].split("</main>", 1)[0])

    def test_footer_links_reports_and_top_nav_does_not(self):
        foot = re.search(r'<nav class="foot-nav"[^>]*>(.*?)</nav>', self.home, re.S).group(1)
        self.assertIn('<a href="/reports/">Reports</a>', foot)
        bar = re.search(r'<nav class="site-nav site-nav-bar" aria-label="Main">(.*?)</nav>', self.home, re.S).group(1)
        self.assertNotIn("/reports/", bar)
        self.assertIn(
            "<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>",
            self.home,
        )

    def test_sitemap_lists_both_report_urls(self):
        sitemap = site.build_sitemap()
        self.assertIn("https://stationerydropwatch.com/reports/</loc>", sitemap)
        self.assertIn("https://stationerydropwatch.com/reports/2026-11/</loc>", sitemap)

    def test_issue_dataset_json_ld_matches_published_figures_and_cite_block(self):
        blocks = [json.loads(block) for block in re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', self.issue, re.S)]
        dataset = next(block for block in blocks if block.get("@type") == "Dataset")
        self.assertEqual(dataset["name"], "Stationery Drop Watch Monthly Restock Report Dataset — November 2026")
        self.assertEqual(dataset["url"], "https://stationerydropwatch.com/reports/2026-11/")
        self.assertEqual(dataset["license"], "https://creativecommons.org/licenses/by/4.0/")
        self.assertEqual(dataset["temporalCoverage"], "2026-11-01/2026-11-30")
        self.assertEqual(dataset["creator"], {
            "@type": "Organization",
            "name": "Stationery Drop Watch LLC",
            "url": "https://stationerydropwatch.com/",
        })
        self.assertNotIn("isBasedOn", dataset)
        dumped = json.dumps(dataset)
        self.assertNotIn("changes.json", dumped)
        self.assertNotIn("stock.json", dumped)
        self.assertEqual(dataset["keywords"], [
            "stationery restocks", "Hobonichi restock speed", "dot grid journals",
            "retail scarcity", "e-commerce inventory data"])
        self.assertIsInstance(dataset["sameAs"], list)
        self.assertIn("https://github.com/Excelsior88/stationery-drop-watch-datasets/tree/main/2026-11",
                      dataset["sameAs"])
        self.assertIn("https://www.kaggle.com/datasets/stationerydropwatch/stationery-restock-sellout-speed-nov-2026",
                      dataset["sameAs"])
        self.assertEqual(dataset["distribution"], [
            {"@type": "DataDownload",
             "name": "November 2026 restock summary (CSV)",
             "encodingFormat": "text/csv",
             "contentUrl": "https://raw.githubusercontent.com/Excelsior88/stationery-drop-watch-datasets/main/2026-11/sdw-restock-summary-2026-11.csv"},
            {"@type": "DataDownload",
             "name": "November 2026 restock summary (JSON)",
             "encodingFormat": "application/json",
             "contentUrl": "https://raw.githubusercontent.com/Excelsior88/stationery-drop-watch-datasets/main/2026-11/sdw-restock-summary-2026-11.json"},
            {"@type": "DataDownload",
             "name": "November 2026 restock events with shop names omitted (CSV)",
             "encodingFormat": "text/csv",
             "contentUrl": "https://raw.githubusercontent.com/Excelsior88/stationery-drop-watch-datasets/main/2026-11/sdw-restock-events-2026-11.csv"},
        ])
        for item in dataset["distribution"]:
            self.assertEqual(set(item), {"@type", "name", "encodingFormat", "contentUrl"})
            self.assertNotIn("changes.json", item["contentUrl"])
            self.assertNotIn("stock.json", item["contentUrl"])
        for needle in ("350 status changes", "110 restocks", "94 completed restock-to-sellout cycles",
                       "2.75 hours"):
            self.assertIn(needle, dataset["description"])
            self.assertIn(needle.split()[0], html.unescape(self.issue))
        self.assertIn("350 status changes", html.unescape(self.issue))
        self.assertIn("110 of them restocks", html.unescape(self.issue))
        self.assertIn("93 sold out in November", self.issue)
        self.assertIn("One more began in October", self.issue)
        self.assertIn("all 94 cycles that ended in November", self.issue)
        self.assertIn("may identify shops", self.issue)
        self.assertNotIn("±30 minutes", self.issue)
        self.assertNotIn("anonymized", self.issue)
        self.assertIn("2.75 h", html.unescape(self.issue))
        cite = ("Source: Stationery Drop Watch LLC, Monthly Restock Report — November 2026 "
                "(https://stationerydropwatch.com/reports/2026-11/). "
                "Summary dataset and charts licensed under CC BY 4.0.")
        self.assertIn(cite, html.unescape(self.issue))
        self.assertIn("Cite this data", self.issue)
        self.assertIn("Creative Commons Attribution 4.0 International (CC BY 4.0)", self.issue)
        cite_block = re.search(r'<section class="card" id="cite-this-data">(.*?)</section>', self.issue, re.S).group(1)
        self.assertIn('href="https://github.com/Excelsior88/stationery-drop-watch-datasets/tree/main/2026-11"', cite_block)
        self.assertIn("Download the November 2026 CSV and JSON dataset on", html.unescape(cite_block))
        self.assertNotIn("changes.json", cite_block)
        self.assertNotIn("stock.json", cite_block)

    def test_hub_dataset_json_ld_same_as_github_repo(self):
        blocks = [json.loads(block) for block in re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', self.hub, re.S)]
        dataset = next(block for block in blocks if block.get("@type") == "Dataset")
        self.assertEqual(dataset["sameAs"], "https://github.com/Excelsior88/stationery-drop-watch-datasets")
        self.assertNotIn("isBasedOn", dataset)
        dumped = json.dumps(dataset)
        self.assertNotIn("changes.json", dumped)
        self.assertNotIn("stock.json", dumped)
        self.assertNotIn("distribution", dataset)
        self.assertEqual(dataset["license"], "https://creativecommons.org/licenses/by/4.0/")
        notice = self.hub.split("Creative Commons Attribution 4.0 International (CC BY 4.0)", 1)[1]
        self.assertIn('href="https://github.com/Excelsior88/stationery-drop-watch-datasets"', notice)
        self.assertIn("The open dataset is published on", html.unescape(self.hub))


if __name__ == "__main__":
    unittest.main()
