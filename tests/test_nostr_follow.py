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
        self.assertIn(f'<p class="muted small">{HANDLE}</p>', doc)
        self.assertIn(f'<a class="btn" href="{NJUMP}" rel="noopener" target="_blank">Follow on Nostr</a>', doc)
        self.assertIn(f"{len(site.SOCIALS)} apps", doc)
        self.assertEqual(len(site.SOCIALS), 8)
        self.assertIn("Facebook, Reddit and Nostr for restock", doc)

    def test_sameas_lists_nostr_once(self):
        same = site.organization()["sameAs"]
        self.assertEqual(same.count(NJUMP), 1)
        self.assertEqual(same, [s[2] for s in site.SOCIALS])

    def test_nostr_handle_matches_nip05_middleware(self):
        mw = (ROOT / "site/functions/_middleware.js").read_text()
        self.assertIn('stationerydropwatch: "dbad092b8c48d741a3051171f28c2ee57a2131847fb3054a701b90ffe03d85a2"', mw)


if __name__ == "__main__":
    unittest.main()
