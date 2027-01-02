"""Dec 12, 2026 (owner t3027u): Trackers dropdown + five links in the desktop header, Follow us in the footer and
the mobile Menu, the homepage tracker grid, and the reworded shop-order sentence on /transparency/."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

CSS = (ROOT / "site/assets/style.css").read_text()
JS = (ROOT / "site/assets/app.js").read_text()
TRACKERS = ["/hobonichi-restock-tracker/", "/dot-grid-journal-restock-tracker/", "/everyday-notebooks/",
            "/field-notes-restock-tracker/", "/tomoe-river-planners/", "/limited-edition-fountain-pen-ink/", "/lamy-special-edition-release-calendar/"]


def bar(doc):
    return re.search(r'<nav class="site-nav site-nav-bar" aria-label="Main">(.*?)</nav>', doc, re.S).group(1)


def menu(doc):
    return re.search(r'<nav class="site-nav site-nav-panel" aria-label="Menu">(.*?)</nav>', doc, re.S).group(1)


class HeaderTests(unittest.TestCase):
    def setUp(self):
        self.home = (ROOT / "site/index.html").read_text()

    def test_desktop_bar_is_a_trackers_dropdown_and_five_links(self):
        b = bar(self.home)
        drop = re.match(r'<details class="nav-dropdown"><summary>Trackers</summary><div class="nav-dropdown-panel">(.*?)</div></details>(.*)$', b, re.S)
        self.assertIsNotNone(drop, b)
        self.assertEqual(re.findall(r'href="([^"]+)"', drop.group(1)), TRACKERS)
        self.assertEqual(re.findall(r'<a href="([^"]+)"[^>]*>([^<]+)</a>', drop.group(2)),
                         [("/hobonichi-2027/", "2027 calendar"), ("/guides/", "Guides"), ("/shop/", "Shop"), ("/about/", "About"), ("/#alerts", "Alerts")])
        self.assertNotIn("/follow/", b)

    def test_mobile_menu_has_every_link_and_follow_us(self):
        m = menu(self.home)
        self.assertEqual(re.findall(r'href="([^"]+)"', m), TRACKERS + [
            "/hobonichi-2027/", "/guides/", "/follow/", "/about/", "/shop/", "/#alerts"])

    def test_footer_keeps_follow_us(self):
        foot = re.search(r'<nav class="foot-nav"[^>]*>(.*?)</nav>', self.home, re.S).group(1)
        self.assertIn('<a href="/follow/">Follow us</a>', foot)

    def test_tracker_pages_mark_the_dropdown(self):
        doc = (ROOT / "site/everyday-notebooks/index.html").read_text()
        b = bar(doc)
        self.assertIn('<details class="nav-dropdown is-current">', b)
        self.assertIn('<a href="/everyday-notebooks/" aria-current=page>', b)
        self.assertIn('<details class="nav-dropdown">', bar((ROOT / "site/about/index.html").read_text()))

    def test_dropdown_css_and_js(self):
        self.assertIn(".nav-dropdown-panel{position:absolute;", CSS)
        self.assertIn("background:var(--paper);border:1px solid var(--line);border-radius:14px", CSS)
        self.assertIn("nav.site-nav-bar{flex-wrap:nowrap;justify-content:flex-end;margin:0}", CSS)
        self.assertIn('const sel = "details.nav-dropdown, details.nav-menu";', JS)
        self.assertIn('e.key !== "Escape"', JS)


class HubGridTests(unittest.TestCase):
    def test_illustrations_use_the_site_palette(self):
        # External SVGs cannot reference the page's custom properties.
        colors = r"#[a-fA-F0-9]{6}\b"
        palette = set(re.findall(colors, CSS.split("/* Per-tracker accents:", 1)[0]))
        for name in ("desk.svg", "stationery.svg", "lamy-pen.svg"):
            with self.subTest(name=name):
                svg = (ROOT / "site/assets/brand" / name).read_text()
                self.assertFalse(set(re.findall(colors, svg)) - palette)

    def test_two_columns_above_phones_and_one_column_on_phones(self):
        self.assertIn("grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}", CSS)
        self.assertIn("@media (max-width:560px){.hub-grid{grid-template-columns:1fr;gap:14px}}", CSS)
        self.assertIn(".hub-notice{grid-column:1/-1}", CSS)
        self.assertNotIn("grid-template-columns:repeat(3,minmax(0,1fr));gap:16px", CSS)
        self.assertNotIn("nth-child(3):not(.hub-notice):nth-last-child(2)", CSS)
        self.assertNotIn(".hub-grid{grid-template-columns:1fr 1fr", CSS)

    def test_home_has_six_tracker_cards(self):
        grid = re.search(r'<ul class="hub-grid(?: five)?">(.*?)</ul>', site.build_index(), re.S).group(1)
        self.assertEqual(len(re.findall(r'<li class="hub-card', grid)), 6)
        self.assertIn(".hub-grid.five>li:nth-child(n+4){grid-column:span 3}", CSS)
        self.assertIn("@media (min-width:561px) and (max-width:899px){.hub-grid.five>li:last-child{grid-column:1/-1}}", CSS)


class TransparencyTests(unittest.TestCase):
    def test_new_sentence(self):
        doc = (ROOT / "site/transparency/index.html").read_text()
        self.assertIn("We don&rsquo;t charge for this, and in-stock shops always appear ahead of sold-out ones.", doc)
        self.assertNotIn("better status", doc)


if __name__ == "__main__":
    unittest.main()
