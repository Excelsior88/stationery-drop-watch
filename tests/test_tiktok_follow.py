"""Dec 2, 2026 (owner t2444u): TikTok card on Follow us, and in the Organization sameAs (both read SOCIALS)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

URL = "https://www.tiktok.com/@stationerydrop"
HANDLE = "@stationerydrop"
NOTE = "Short videos on stationery and planner news."


class TikTokFollowTests(unittest.TestCase):
    def test_follow_page_has_tiktok_card(self):
        doc = site.build_follow()[1]
        self.assertIn('<h2 class="h3">TikTok</h2>', doc)
        self.assertIn(f'<p class="muted small">{HANDLE}</p>', doc)
        self.assertIn(f'<p class="small">{NOTE}</p>', doc)
        self.assertIn(f'<a class="btn" href="{URL}" rel="noopener" target="_blank">Follow on TikTok</a>', doc)
        self.assertIn(f"{len(site.SOCIALS)} apps", doc)
        self.assertEqual(len(site.SOCIALS), 8)  # Reddit removed Dec 14, 2026
        self.assertIn("Threads, TikTok, Bluesky, Pinterest, Facebook and Nostr for restock", doc)
        names = [row[0] for row in site.SOCIALS]
        self.assertEqual(names[names.index("Threads") + 1], "TikTok")

    def test_tiktok_icon_is_the_simple_icons_glyph_in_site_colors(self):
        doc = site.build_follow()[1]
        glyph = site.SOCIAL_GLYPHS["TikTok"]
        self.assertTrue(glyph.startswith("M12.525.02c1.31-.02"))
        self.assertIn(
            f'<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false">'
            f'<path fill="currentColor" d="{glyph}"/></svg>',
            doc,
        )
        # Nine cards, one Nostr ostrich on a cropped viewBox, the rest on Simple Icons' 24-unit grid.
        self.assertEqual(doc.count('viewBox="0 0 24 24"'), len(site.SOCIALS) - 1)

    def test_sameas_lists_tiktok_once(self):
        same = site.organization()["sameAs"]
        self.assertEqual(same.count(URL), 1)
        self.assertEqual(same, [s[2] for s in site.SOCIALS])
        self.assertIn(URL, same)


if __name__ == "__main__":
    unittest.main()
