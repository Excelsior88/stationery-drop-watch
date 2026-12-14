"""Nov 30, 2026 (owner t2326u): Nostr card on Follow us, and in the Organization sameAs (both read SOCIALS)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

NJUMP = "https://njump.me/npub1mwksj2uvfrt5rgc9z9cl9rpwu4azzvvy07es2jnsrwg0lcpask3q9x8ahv"
HANDLE = "stationerydropwatch@stationerydropwatch.com"


class NostrFollowTests(unittest.TestCase):
    def test_follow_page_has_nostr_card(self):
        doc = site.build_follow()[1]
        self.assertIn('<h2 class="h3">Nostr</h2>', doc)
        self.assertIn(f'<p class="muted small"><!--email_off-->{HANDLE}<!--/email_off--></p>', doc)
        self.assertIn(f'<a class="btn" href="{NJUMP}" rel="noopener" target="_blank">Follow on Nostr</a>', doc)
        self.assertIn(f"{len(site.SOCIALS)} apps", doc)
        self.assertEqual(len(site.SOCIALS), 8)  # Reddit removed Dec 14, 2026
        self.assertIn("Threads, TikTok, Bluesky, Pinterest, Facebook and Nostr for restock", doc)

    def test_nostr_icon_is_the_cc0_ostrich_in_site_colors(self):
        doc = site.build_follow()[1]
        self.assertTrue(site.SOCIAL_GLYPHS["Nostr"].startswith("M210.8 199.4c0 3.1-2.5 5.7-5.7 5.7h-68"))
        self.assertIn('<svg viewBox="51 46 161 161" width="22" height="22" aria-hidden="true" focusable="false">'
                      f'<path fill="currentColor" d="{site.SOCIAL_GLYPHS["Nostr"]}"/></svg>', doc)
        self.assertNotIn("M5 3h3.2l7.6", doc)
        self.assertEqual(doc.count('viewBox="0 0 24 24"'), len(site.SOCIALS) - 1)

    def test_sameas_lists_nostr_once(self):
        same = site.organization()["sameAs"]
        self.assertEqual(same.count(NJUMP), 1)
        self.assertEqual(same, [s[2] for s in site.SOCIALS])

    def test_nostr_handle_matches_nip05_middleware(self):
        mw = (ROOT / "site/functions/_middleware.js").read_text()
        self.assertIn('stationerydropwatch: "dbad092b8c48d741a3051171f28c2ee57a2131847fb3054a701b90ffe03d85a2"', mw)


if __name__ == "__main__":
    unittest.main()
