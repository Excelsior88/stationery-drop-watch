"""The DMCA designated-agent block on Terms matches the Dec 1, 2026 filing exactly."""
import html
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_site as site  # noqa: E402

FILING_LINES = (
    "Designated Agent: Andrew F Robinson",
    "Stationery Drop Watch LLC",
    "14943 E 9 Mile Rd, Unit #244",
    "Eastpointe, MI 48021",
    "Phone: 313-650-9486",
    "Email: andrew@stationerydropwatch.com",
)


def article(doc):
    return doc.split("<article", 1)[1].split("</article>", 1)[0]


class DmcaAgentTests(unittest.TestCase):
    def test_constant_matches_filing(self):
        self.assertEqual(site.DMCA_AGENT_LINES, FILING_LINES)
        self.assertEqual(site.DMCA_AGENT_EMAIL, "andrew@stationerydropwatch.com")

    def test_terms_section_and_jump_menu(self):
        doc = site.build_terms()
        body = article(doc)
        self.assertIn('<h2 id="copyright-and-dmca">11. Copyright and DMCA</h2>', body)
        self.assertNotIn("copyright-and-trademark", body)
        self.assertIn('href="#copyright-and-dmca">Copyright and DMCA</a>', body)
        self.assertIn("17 U.S.C. 512(c)(3)", body)
        self.assertIn("under penalty of perjury", body)
        self.assertIn("updated Dec 1, 2026", body)

    def test_visible_agent_block_is_byte_for_byte(self):
        html_block = site.dmca_agent_block()
        # One visible line per filing line, including the mailto on the email.
        visible = html.unescape(re.sub(r"<br\s*/?>", "\n", html_block))
        visible = re.sub(r"<[^>]+>", "", visible)
        lines = tuple(line for line in visible.splitlines() if line.strip())
        self.assertEqual(lines, FILING_LINES)
        self.assertIn("<!--email_off-->", html_block)
        self.assertIn('href="mailto:andrew@stationerydropwatch.com"', html_block)
        self.assertIn("andrew@stationerydropwatch.com", article(site.build_terms()))
        self.assertEqual(site.STATIC_LASTMOD["terms/"], "2026-12-01")


if __name__ == "__main__":
    unittest.main()
