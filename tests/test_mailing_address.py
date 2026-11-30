"""The LLC's business mailbox shows on Contact, Privacy and Terms, exactly as the owner gave it."""
import html
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_site as site  # noqa: E402

LINES = ("Stationery Drop Watch LLC", "14943 E 9 Mile Rd", "Unit #244", "Eastpointe, MI 48021")
INLINE = ", ".join(LINES)


def plain(doc):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", doc)))


class MailingAddressTests(unittest.TestCase):
    def test_constant_matches_owner_text(self):
        self.assertEqual(site.MAILING_ADDRESS_LINES, LINES)

    def test_contact_shows_each_line(self):
        _fname, doc = site.build_contact()
        main = doc.split('<main', 1)[1].split('</main>', 1)[0]
        self.assertIn("Mail can be sent to:<br>" + "<br>".join(html.escape(x) for x in LINES), main)
        self.assertIn("admin@stationerydropwatch.com", plain(main))

    def test_privacy_and_terms_show_inline_address(self):
        self.assertIn(INLINE, plain(site.build_privacy()))
        self.assertIn(INLINE, plain(site.build_terms()))
