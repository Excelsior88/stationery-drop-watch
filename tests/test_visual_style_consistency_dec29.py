"""Visual uniformity VIS-04, VIS-05, VIS-07 (Dec 29, 2026).

VIS-06 Level Up! collection heading stays on the Nov 17 collection-card theme
from PR #53 (commit ce694fee90) and PR #58.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

CSS = (ROOT / "site" / "assets" / "style.css").read_text(encoding="utf-8")
HOBO_GUIDE = (ROOT / "site" / "hobonichi-techo-vs-cousin-vs-weeks" / "index.html").read_text(encoding="utf-8")
FN_GUIDE = (ROOT / "site" / "field-notes-quarterly-editions" / "index.html").read_text(encoding="utf-8")
WTB_GUIDE = (ROOT / "site" / "where-to-buy-hobonichi-2027" / "index.html").read_text(encoding="utf-8")
PRIVACY = (ROOT / "site" / "privacy" / "index.html").read_text(encoding="utf-8")
SHOP = (ROOT / "site" / "shop" / "index.html").read_text(encoding="utf-8")
TRACKER = (ROOT / "site" / "hobonichi-restock-tracker" / "index.html").read_text(encoding="utf-8")
FN_TRACKER = (ROOT / "site" / "field-notes-restock-tracker" / "index.html").read_text(encoding="utf-8")
PRODUCT = (ROOT / "site" / "hobonichi-techo-2027-original-a6" / "index.html").read_text(encoding="utf-8")
LAMY = (ROOT / "site" / "lamy-special-edition-release-calendar" / "index.html").read_text(encoding="utf-8")


class VisualStyleConsistencyTests(unittest.TestCase):
    def test_desktop_prose_rule_keeps_original_specificity(self):
        # The eyebrow fix must not raise the prose paragraph selector.
        # :not(.eyebrow) would outrank p.muted.tip-line and enlarge that line.
        self.assertIn(".prose p,.prose li,.faq p,.faq-item p,.faq dd{font-size:1.125rem}", CSS)
        self.assertNotIn(".prose p:not(.eyebrow)", CSS)
        self.assertIn(".prose p.eyebrow,.prose .eyebrow{font-size:.74rem}", CSS)
        self.assertIn('class="eyebrow"', PRIVACY)
        self.assertIn('class="prose"', PRIVACY)
        self.assertIn('class="muted tip-line"', FN_GUIDE)

    def test_guide_pages_do_not_take_tracker_body_classes(self):
        self.assertEqual(site.tracker_accent_class("hobonichi-techo-vs-cousin-vs-weeks/"), "")
        self.assertEqual(site.tracker_accent_class("field-notes-quarterly-editions/"), "")
        self.assertEqual(site.tracker_accent_class("where-to-buy-hobonichi-2027/"), "")
        self.assertNotIn('body class="trk-', HOBO_GUIDE)
        self.assertNotIn('body class="trk-', FN_GUIDE)
        self.assertNotIn('body class="trk-', WTB_GUIDE)

    def test_tracker_and_product_pages_keep_accent_classes(self):
        self.assertEqual(site.tracker_accent_class("hobonichi-restock-tracker/"), "trk-hobonichi")
        self.assertEqual(site.tracker_accent_class("field-notes-restock-tracker/"), "trk-fieldnotes")
        self.assertEqual(site.tracker_accent_class("hobonichi-techo-2027-original-a6/"), "trk-hobonichi")
        self.assertEqual(site.tracker_accent_class("hobonichi-weeks-2027/midnight-blue/"), "trk-hobonichi")
        self.assertIn('body class="trk-hobonichi"', TRACKER)
        self.assertIn('body class="trk-fieldnotes"', FN_TRACKER)
        self.assertIn('body class="trk-hobonichi"', PRODUCT)

    def test_shop_cards_and_lamy_entries_use_shared_card_color(self):
        self.assertRegex(CSS, r"\.shop-card\{[^}]*background:var\(--card\)")
        self.assertRegex(CSS, r"\.lamy-entry\{[^}]*background:var\(--card\)")
        self.assertIn('class="shop-card"', SHOP)
        self.assertIn('class="lamy-entry"', LAMY)

    def test_level_up_heading_theme_is_unchanged(self):
        self.assertIn("#level-up-collection h3{", CSS)
        self.assertIn("font-family:var(--sans)", CSS[CSS.find("#level-up-collection h3{"):CSS.find("#level-up-collection h3{") + 120])
        self.assertIn('id="level-up-collection"', SHOP)


if __name__ == "__main__":
    unittest.main()
