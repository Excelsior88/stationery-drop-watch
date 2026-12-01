"""The DMCA designated-agent block on Terms matches the Dec 1, 2026 filing, with the phone behind a no-JS details control."""
import html
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_site as site  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

FILING_LINES = (
    "Designated Agent: Andrew F Robinson",
    "Stationery Drop Watch LLC",
    "14943 E 9 Mile Rd, Unit #244",
    "Eastpointe, MI 48021",
    "Phone: 313-650-9486",
    "Email: andrew@stationerydropwatch.com",
)
OTHER_LINES = FILING_LINES[:4] + (FILING_LINES[5],)
PHONE = "313-650-9486"
SUMMARY = "Click here for number"


def article(doc):
    return doc.split("<article", 1)[1].split("</article>", 1)[0]


def visible_lines(html_block):
    visible = html.unescape(re.sub(r"<br\s*/?>", "\n", html_block))
    visible = re.sub(r"<[^>]+>", "", visible)
    return tuple(line.strip() for line in visible.splitlines() if line.strip())


class DmcaAgentTests(unittest.TestCase):
    def test_constant_matches_filing(self):
        self.assertEqual(site.DMCA_AGENT_LINES, FILING_LINES)
        self.assertEqual(site.DMCA_AGENT_EMAIL, "andrew@stationerydropwatch.com")
        self.assertEqual(site.DMCA_PHONE, PHONE)
        self.assertEqual(site.DMCA_PHONE_SUMMARY, SUMMARY)

    def test_terms_section_and_jump_menu(self):
        doc = site.build_terms()
        body = article(doc)
        self.assertIn('<h2 id="copyright-and-dmca">11. Copyright and DMCA</h2>', body)
        self.assertNotIn("copyright-and-trademark", body)
        self.assertIn('href="#copyright-and-dmca">Copyright and DMCA</a>', body)
        self.assertIn("17 U.S.C. 512(c)(3)", body)
        self.assertIn("under penalty of perjury", body)
        self.assertIn("updated Dec 1, 2026", body)
        self.assertNotIn("style=", site.dmca_agent_block())
        self.assertNotIn("<script", site.dmca_agent_block().lower())

    def test_phone_is_inside_details_with_exact_summary(self):
        html_block = site.dmca_agent_block()
        self.assertRegex(
            html_block,
            r'<details class="dmca-phone"><summary>Click here for number</summary>\s*(?:<span class="dmca-phone-number">)?313-650-9486(?:</span>)?</details>',
        )
        self.assertIn("Phone: " + '<details class="dmca-phone">', html_block)
        bare = re.sub(
            r'<details class="dmca-phone">.*?</details>',
            "Click here for number",
            html_block,
            flags=re.S,
        )
        self.assertNotIn(PHONE, bare)
        self.assertIn(PHONE, re.search(r'<details class="dmca-phone">(.*?)</details>', html_block, re.S).group(1))
        # Other five filing lines stay verbatim in the rendered text.
        lines = visible_lines(html_block)
        for line in OTHER_LINES:
            self.assertIn(line, lines)
        self.assertIn("Phone: Click here for number", " ".join(lines))
        self.assertIn("class=\"dmca-agent\"", html_block)
        body = article(site.build_terms())
        self.assertIn('<details class="dmca-phone"><summary>Click here for number</summary>', body)
        self.assertIn(PHONE, body)
        self.assertEqual(site.STATIC_LASTMOD["terms/"], "2026-12-01")
        css = (ROOT / "site/assets/style.css").read_text()
        self.assertIn(".dmca-phone{display:inline;margin:0;padding:0;font:inherit;color:inherit}", css)
        self.assertIn(".dmca-phone:not([open])>.dmca-phone-number{display:none}", css)


if __name__ == "__main__":
    unittest.main()
