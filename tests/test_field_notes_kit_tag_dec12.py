"""Field Notes Kit tag (Dec 12, 2026, owner t3046u): tag field-notes (27299974), its signup label and pre-tick on the Field Notes
tracker, the subscribe function allow-list, the alert hold lifted, and the site-consistency fixes from audit SDWC-209
(share image cache-buster, alt text, About description, no double period after "Co."). No network."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402
import new_in_stock  # noqa: E402

TAG_ID = "27299974"
FN_URL = "https://stationerydropwatch.com/field-notes-restock-tracker/"


def tracker_ticks(doc):
    top = doc[doc.index('id="alerts"'):doc.index("</section>", doc.index('id="alerts"'))]
    return re.findall(r'value="(\d+)" id="alerts-tag-([a-z-]+)" checked>', top)


class FieldNotesKitTagTests(unittest.TestCase):
    def test_tag_and_label_wiring(self):
        self.assertIn(("field-notes", TAG_ID, "Field Notes"), site.KIT_TAGS)
        self.assertEqual(site.SECTION_KIT_TAG["fieldnotes"], "field-notes")
        self.assertEqual(site.SIGNUP_LABELS["fieldnotes"], "Get an email when Field Notes restock")
        self.assertEqual(len({t[1] for t in site.KIT_TAGS}), len(site.KIT_TAGS))

    def test_tracker_page_ticks_only_its_own_tag_and_every_box_offers_it(self):
        doc = (ROOT / "site/field-notes-restock-tracker/index.html").read_text()
        self.assertIn("Get an email when Field Notes restock", doc)
        self.assertEqual(tracker_ticks(doc), [(TAG_ID, "field-notes")])
        home = (ROOT / "site/index.html").read_text()
        self.assertIn(f'value="{TAG_ID}" id="alerts-tag-field-notes" checked>', home)
        self.assertNotIn("one-list", doc)

    def test_other_trackers_do_not_tick_field_notes(self):
        for page in ("everyday-notebooks", "archer-and-olive-dot-grid-journal", "hobonichi-restock-tracker"):
            doc = (ROOT / "site" / page / "index.html").read_text()
            self.assertNotIn(TAG_ID, [t for t, _ in tracker_ticks(doc)], page)

    def test_subscribe_function_allows_the_tag(self):
        js = (ROOT / "site/functions/api/subscribe.js").read_text()
        self.assertIn(f'"{TAG_ID}": "Field Notes"', js)

    def test_alert_hold_is_lifted(self):
        self.assertNotIn("fieldnotes", new_in_stock.ALERT_HOLD_SECTIONS)

    def test_copy_names_field_notes_wherever_email_alerts_are_described(self):
        self.assertIn("Field Notes", site.LIST_LINE)
        for page in ("index.html", "about/index.html", "privacy/index.html"):
            doc = (ROOT / "site" / page).read_text()
            self.assertNotIn("limited-edition inks and everyday notebooks", doc, page)
            self.assertIn("everyday notebooks, Field Notes and Tomoe River planners", doc.replace("<", " <"), page) if page == "index.html" else None


class SiteConsistencyTests(unittest.TestCase):
    def test_og_image_is_cache_busted(self):
        self.assertRegex(site.OG_IMAGE, r"/assets/brand/og-image\.png\?v=\d{8}-\d+$")
        home = (ROOT / "site/index.html").read_text()
        self.assertIn(f'property="og:image" content="{site.OG_IMAGE}"', home)
        self.assertIn(f'name="twitter:image" content="{site.OG_IMAGE}"', home)

    def test_og_alt_lists_all_five_trackers(self):
        for name in ("Hobonichi Techo 2027", "dot grid journals", "everyday notebooks", "Field Notes", "limited-edition inks"):
            self.assertIn(name, site.OG_ALT)

    def test_about_description_lists_every_tracker(self):
        doc = (ROOT / "site/about/index.html").read_text()
        desc = re.search(r'<meta name="description" content="([^"]+)"', doc).group(1)
        self.assertIn("everyday notebook", desc)
        self.assertIn("Field Notes", desc)

    def test_no_double_period_after_shop_names(self):
        for page in ROOT.glob("site/**/index.html"):
            text = page.read_text()
            self.assertNotIn("Supply Co..", text, page.relative_to(ROOT).as_posix())

    def test_home_title_unchanged(self):
        self.assertEqual(re.search(r"<title>(.*?)</title>", (ROOT / "site/index.html").read_text()).group(1),
                         "Hobonichi, dot grid and ink restock tracker · Drop Watch")


if __name__ == "__main__":
    unittest.main()
