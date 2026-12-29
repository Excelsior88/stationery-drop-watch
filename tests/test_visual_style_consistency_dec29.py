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
    def test_desktop_prose_paragraphs_keep_size_and_eyebrows_do_not(self):
        # Edge case: the 1200px prose rule must still enlarge ordinary paragraphs,
        # including legal-page copy, without enlarging <p class="eyebrow">.
        self.assertIn(
            "@media (min-width:1200px){.prose p:not(.eyebrow),.prose li,.faq p,.faq-item p,.faq dd{font-size:1.125rem}}",
            CSS,
        )
        self.assertNotIn(
            "@media (min-width:1200px){.prose p,.prose li,.faq p,.faq-item p,.faq dd{font-size:1.125rem}}",
            CSS,
        )
        self.assertIn(".eyebrow{font:600 .74rem/1.2 var(--sans);", CSS)
        self.assertIn('<p class="eyebrow">Privacy · updated', PRIVACY)
        self.assertIn("<p>If you sign up for restock alerts,", PRIVACY)
        self.assertIn('<article class="prose">', PRIVACY)

    def test_guide_pages_do_not_take_tracker_body_classes(self):
        self.assertEqual(site.tracker_accent_class("hobonichi-techo-vs-cousin-vs-weeks/"), "")
        self.assertEqual(site.tracker_accent_class("field-notes-quarterly-editions/"), "")
        self.assertEqual(site.tracker_accent_class("where-to-buy-hobonichi-2027/"), "")
        self.assertIn("</head><body>", HOBO_GUIDE)
        self.assertIn("</head><body>", FN_GUIDE)
        self.assertNotIn('body class="trk-', HOBO_GUIDE)
        self.assertNotIn('body class="trk-', FN_GUIDE)
        self.assertIn("</head><body>", WTB_GUIDE)

    def test_tracker_and_product_pages_keep_accent_classes(self):
        self.assertEqual(site.tracker_accent_class("hobonichi-restock-tracker/"), "trk-hobonichi")
        self.assertEqual(site.tracker_accent_class("field-notes-restock-tracker/"), "trk-fieldnotes")
        self.assertEqual(site.tracker_accent_class("hobonichi-techo-2027-original-a6/"), "trk-hobonichi")
        self.assertEqual(site.tracker_accent_class("hobonichi-weeks-2027/midnight-blue/"), "trk-hobonichi")
        self.assertIn('<body class="trk-hobonichi">', TRACKER)
        self.assertIn('<body class="trk-fieldnotes">', FN_TRACKER)
        self.assertIn('<body class="trk-hobonichi">', PRODUCT)
        self.assertIn('body[class*="trk-"] .eyebrow{', CSS)
        self.assertIn("background:var(--tracker-accent-strong);color:#fff", CSS)

    def test_shop_cards_and_lamy_entries_use_shared_card_color(self):
        self.assertIn(".shop-card{", CSS)
        self.assertRegex(CSS, r"\.shop-card\{[^}]*background:var\(--card\)")
        self.assertNotRegex(CSS, r"\.shop-card\{[^}]*background:#fff")
        self.assertRegex(CSS, r"\.lamy-entry\{[^}]*background:var\(--card\)")
        self.assertNotRegex(CSS, r"\.lamy-entry\{[^}]*background:#fff")
        self.assertIn('class="shop-card"', SHOP)
        self.assertIn('class="lamy-entry"', LAMY)
        # Collection cards keep their own theme fills.
        self.assertIn("#level-up-collection{background:#fffaf0;border-color:#22223a}", CSS)
        self.assertIn("#cute-pastel-collection{background:#fff5f8;border-color:#f3c6d6}", CSS)

    def test_level_up_heading_theme_is_unchanged(self):
        self.assertIn(
            "#level-up-collection h3{font-family:var(--sans);font-weight:700;color:#22223a;letter-spacing:.02em}",
            CSS,
        )
        self.assertIn("#level-up-collection h3::after{", CSS)
        self.assertIn('id="level-up-collection"', SHOP)


if __name__ == "__main__":
    unittest.main()
