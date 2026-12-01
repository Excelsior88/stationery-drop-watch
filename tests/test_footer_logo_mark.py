"""v3.1 SDW mark beside the footer brand name on every page (owner t2394u, Dec 1 2026). Footer only."""
import hashlib
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARK = ROOT / "site" / "assets" / "brand" / "sdw-mark-footer.png"
MARK_SHA = "eae528eaa624c00782b5f763ba28c3545a0972116c5ed5c03b22965e5325a9fc"


class FooterLogoMarkTests(unittest.TestCase):
    def test_asset_is_the_small_v31_export(self):
        data = MARK.read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", data[16:24]), (223, 102))  # 3x of the 74x34 box
        self.assertEqual(hashlib.sha256(data).hexdigest(), MARK_SHA)
        self.assertLess(len(data), 10_000)

    def test_template_puts_mark_before_brand_name_only_in_footer(self):
        src = (ROOT / "scripts" / "build_site.py").read_text()
        self.assertIn('<p class="foot-brand"><img class="foot-mark" src="assets/brand/sdw-mark-footer.png" alt="" '
                      'width="74" height="34" loading="lazy" decoding="async"><strong>Stationery Drop Watch</strong>', src)
        self.assertEqual(src.count("sdw-mark-footer.png"), 1)
        # header logo and favicons unchanged
        self.assertIn('<img class="brand-logo" src="assets/brand/logo.svg"', src)
        self.assertIn('<link rel="icon" href="assets/brand/favicon.svg" type="image/svg+xml">', src)

    def test_css_box_matches_attributes(self):
        css = (ROOT / "site" / "assets" / "style.css").read_text()
        self.assertIn(".foot-mark{display:inline-block;width:74px;height:34px;vertical-align:middle;margin:0 8px 0 0}", css)

    def test_built_pages_with_full_footer_have_the_mark(self):
        pages = [p for p in (ROOT / "site").rglob("index.html") if 'class="foot-brand"' in p.read_text()]
        self.assertGreater(len(pages), 20)
        for p in pages:
            self.assertIn('class="foot-mark"', p.read_text(), str(p))


if __name__ == "__main__":
    unittest.main()
