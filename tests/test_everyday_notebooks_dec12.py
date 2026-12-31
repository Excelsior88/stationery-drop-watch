"""Dec 12, 2026: Everyday notebooks tracker (owner t3011u, t3018u) and six new Leuchtturm1917 dotted colors.
See docs/everyday-notebooks-2026-12-12.md."""
import html
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
EVERYDAY = {"lt-hardcover-a5-ruled", "lt-hardcover-a5-squared", "lt-hardcover-a5-blank"}
NEW_DOTTED = {"Powder", "Rising Sun", "Port Red", "Forest Green", "Stone Blue", "Pacific Green"}
LT_SHOPS = {"leuchtturm-us", "papermouse", "atlas", "penboutique", "yoseka", "goulet", "lovenotebooks",
            "journalshop", "buchan", "dromgooles", "cultpens", "goldspot",
            "bosc",  # Bosc Paper Supply Co. added Dec 12, 2026
            "laywines"}  # Laywine's Leuchtturm1917 ruled, squared and blank, Dec 13, 2026
# Live checker rows may be "unknown" after a timeout, 404, or shop challenge; that is a valid recorded status.
LIVE_STATUSES = {"in_stock", "preorder", "coming_soon", "sold_out", "unknown"}


def text(path):
    return (SITE / path).read_text()


class EverydayNotebooksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / "stores.json").read_text())
        cls.stock = json.loads((ROOT / "data" / "stock.json").read_text())
        cls.canon = {c["id"]: c for c in cls.cfg["canonical"]}
        cls.rows = [(s, p) for s in cls.cfg["stores"] for p in s["products"]]

    def test_canonicals_are_their_own_section(self):
        for cid in EVERYDAY:
            c = self.canon[cid]
            self.assertEqual(c["section"], "everyday")
            self.assertEqual(c["brand"], "leuchtturm1917")
            self.assertNotIn("dot", c["label"].lower())

    def test_rows_sit_at_existing_leuchtturm_shops_and_were_checked(self):
        saved = {p["url"]: p for p in self.stock["products"]}
        ev = [(s, p) for s, p in self.rows if p.get("canonical") in EVERYDAY]
        self.assertGreaterEqual(len(ev), 120)
        for s, p in ev:
            self.assertIn(s["id"], LT_SHOPS)
            self.assertFalse(s.get("link_only"))
            self.assertEqual(p.get("section"), "everyday")
            self.assertIn(p["url"], saved)
            self.assertIn(saved[p["url"]]["status"], LIVE_STATUSES, p["url"])
            self.assertRegex(p["label"], r"^Hardcover Medium \(A5\) · (ruled|squared|blank) · ")
        dotted = [p for s, p in self.rows if p.get("canonical") == "lt-hardcover-a5" and p["label"].split(" · ")[-1] in NEW_DOTTED]
        self.assertGreaterEqual(len(dotted), 50)
        for p in dotted:
            self.assertNotIn("section", p)
            self.assertIn(saved[p["url"]]["status"], LIVE_STATUSES, p["url"])

    def test_page_nav_sitemap_and_cross_links(self):
        page = text("everyday-notebooks/index.html")
        self.assertIn("<h1>Everyday notebooks restock tracker</h1>", page)
        self.assertIn('property="og:image" content="https://stationerydropwatch.com/assets/brand/og-image.png?v=20261226-1"', page)
        self.assertNotIn("og-dotgrid.png", page)
        self.assertIn("everyday notebooks, Field Notes, indie Tomoe River planners and limited-edition inks", page)
        self.assertNotRegex(page.lower(), r"miscellaneous|bullet journal(?! edition 2)")
        self.assertNotIn("Dot grid notebook", re.sub(r"<script.*?<\/script>", "", page, flags=re.S).split('id="tracker"')[1].split("Good to know")[0])
        self.assertIn('href="/everyday-notebooks/">Everyday notebooks</a>', text("index.html"))
        self.assertIn("https://stationerydropwatch.com/everyday-notebooks/</loc>", text("sitemap.xml"))
        see = 'Looking for ruled, squared or blank? See <a href="/everyday-notebooks/">Everyday notebooks</a>.'
        self.assertIn(see, text("dot-grid-journal-restock-tracker/index.html"))
        for slug in ("leuchtturm1917-hardcover-a5-dotted", "leuchtturm1917-120g-a5-dotted", "leuchtturm1917-edition-2"):
            self.assertIn(see, text(f"dot-grid-journal-restock-tracker/{slug}/index.html"), slug)
        self.assertIn('href="/dot-grid-journal-restock-tracker/leuchtturm1917-hardcover-a5-dotted/"', page)
        self.assertNotIn("Default Title", page)
        self.assertNotIn('data-filter="lang"', page)

    def test_no_static_prices_or_designphil(self):
        page = text("everyday-notebooks/index.html")
        body = re.sub(r"<script.*?<\/script>", "", page, flags=re.S)
        self.assertNotRegex(body, r"\$\d")
        self.assertNotRegex(body.lower(), r"midori|traveler'?s company|designphil")

    def test_dotgrid_page_keeps_only_dotgrid(self):
        page = text("dot-grid-journal-restock-tracker/index.html")
        everyday = text("everyday-notebooks/index.html")
        leuchtturm = text("everyday-notebooks/leuchtturm1917/index.html")
        saved = {r["url"]: r for r in self.stock["products"]}
        for s, p in self.rows:
            if p.get("canonical") in EVERYDAY:
                expected, other = everyday + leuchtturm, page
            elif p.get("canonical") == "lt-hardcover-a5" and p["label"].split(" · ")[-1] in NEW_DOTTED:
                expected, other = page, everyday + leuchtturm
            else:
                continue
            url = html.escape(p["url"])
            self.assertNotIn(url + '"', other)
            row = saved[p["url"]]
            if row.get("gone_confirmed"):
                self.assertNotIn('href="' + url + '"', expected)
                title = html.escape(row.get("title") or row["label"])
                matches = re.findall(r'<tr data-store="' + re.escape(s["id"]) +
                                     r'" data-status="gone_confirmed"[^>]*>(.*?)</tr>', expected, re.S)
                self.assertTrue(any(title in tr and "Listing unavailable" in tr and "href=" not in tr
                                    for tr in matches), p["url"])
            else:
                self.assertIn('href="' + url + '"', expected, p["url"])


if __name__ == "__main__":
    unittest.main()
