"""The DMCA designated-agent block on Terms matches the Dec 1, 2026 filing.
The phone and email are the filed values, revealed by a button. The page source stores character codes, not the raw strings."""
import html
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_site as site  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# Dummy values only. The real agent name, phone and email live in GitHub Actions secrets (SDW_DMCA_AGENT_NAME,
# SDW_DMCA_PHONE, SDW_DMCA_EMAIL) and are never committed (Dec 14, 2026).
NAME = "Test Agent Name"
PHONE = "555-010-0199"
EMAIL = "agent-test@example.invalid"
ENV = {"SDW_DMCA_AGENT_NAME": NAME, "SDW_DMCA_PHONE": PHONE, "SDW_DMCA_EMAIL": EMAIL}
FILING_LINES = (
    f"Designated Agent: {NAME}",
    "Stationery Drop Watch LLC",
    "14943 E 9 Mile Rd, Unit #244",
    "Eastpointe, MI 48021",
    f"Phone: {PHONE}",
    f"Email: {EMAIL}",
)
VISIBLE_LINES = FILING_LINES[:4]
SUMMARY = "Click here for number"
EMAIL_SUMMARY = "Click here for email"


def codes(text):
    return ",".join(str(ord(c)) for c in text)


def article(doc):
    return doc.split("<article", 1)[1].split("</article>", 1)[0]


def visible_lines(html_block):
    visible = html.unescape(re.sub(r"<br\s*/?>", "\n", html_block))
    visible = re.sub(r"<[^>]+>", "", visible)
    return tuple(line.strip() for line in visible.splitlines() if line.strip())


class DmcaAgentTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, ENV)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_values_come_from_the_environment_not_the_repo(self):
        self.assertEqual(site.dmca_agent_lines(), FILING_LINES)
        self.assertEqual(site.dmca_values(), (NAME, PHONE, EMAIL))
        self.assertEqual(site.DMCA_PHONE_SUMMARY, SUMMARY)
        self.assertEqual(site.DMCA_EMAIL_SUMMARY, EMAIL_SUMMARY)
        source = (ROOT / "scripts/build_site.py").read_text()
        self.assertNotRegex(source, r"\b\d{3}-\d{3}-\d{4}\b(?<!555-010-0100)")
        self.assertNotRegex(source, r"and" + "rew@|And" + "rew F")

    def test_no_secrets_gives_dummy_values_and_ci_refuses_them(self):
        with mock.patch.dict(os.environ, {"SDW_DMCA_AGENT_NAME": "", "SDW_DMCA_PHONE": "", "SDW_DMCA_EMAIL": "",
                                          "GITHUB_ACTIONS": ""}):
            self.assertEqual(site.dmca_values(), tuple(d for _, d in site.DMCA_ENV))
            site.require_dmca_secrets()  # not CI: dummies are fine
            with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
                with self.assertRaises(SystemExit):
                    site.require_dmca_secrets()
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            site.require_dmca_secrets()  # secrets present: fine

    def test_terms_section_and_jump_menu(self):
        doc = site.build_terms()
        body = article(doc)
        self.assertIn('<h2 id="copyright-and-dmca">11. Copyright and DMCA</h2>', body)
        self.assertNotIn("copyright-and-trademark", body)
        self.assertIn('href="#copyright-and-dmca">Copyright and DMCA</a>', body)
        self.assertIn("17 U.S.C. 512(c)(3)", body)
        self.assertIn("under penalty of perjury", body)
        self.assertIn("updated Dec 29, 2026", body)
        self.assertNotIn("style=", site.dmca_agent_block())
        self.assertNotIn("<script", site.dmca_agent_block().lower())

    def test_phone_and_email_reveal_from_character_codes(self):
        html_block = site.dmca_agent_block()
        self.assertNotIn(PHONE, html_block)
        self.assertNotIn(EMAIL, html_block)
        self.assertNotIn("mailto:", html_block)
        self.assertNotIn("tel:", html_block)
        self.assertIn(f'data-dmca="phone" data-chars="{codes(PHONE)}"', html_block)
        self.assertIn(f'data-dmca="email" data-chars="{codes(EMAIL)}"', html_block)
        self.assertIn("Phone: " + '<button type="button" class="dmca-reveal"', html_block)
        self.assertIn(">" + SUMMARY + "</button>", html_block)
        self.assertIn(">" + EMAIL_SUMMARY + "</button>", html_block)
        lines = visible_lines(html_block)
        for line in VISIBLE_LINES:
            self.assertIn(line, lines)
        joined = " ".join(lines)
        self.assertIn("Phone: " + SUMMARY, joined)
        self.assertIn("Email: " + EMAIL_SUMMARY, joined)
        self.assertNotIn(PHONE, joined)
        self.assertNotIn(EMAIL, joined)
        self.assertIn('class="dmca-agent"', html_block)
        body = article(site.build_terms())
        self.assertIn('class="dmca-reveal"', body)
        self.assertNotIn(PHONE, body)
        self.assertNotIn(EMAIL, body)
        js = (ROOT / "site/assets/app.js").read_text()
        self.assertIn('button.dmca-reveal', js)
        self.assertIn('data-dmca") === "phone" ? "tel:" : "mailto:"', js)
        self.assertNotIn(PHONE, js)
        self.assertNotIn(EMAIL, js)
        self.assertEqual(site.STATIC_LASTMOD["terms/"], "2026-12-29")
        css = (ROOT / "site/assets/style.css").read_text()
        self.assertIn("button.dmca-reveal{display:inline;margin:0;padding:0;border:0;border-radius:0;background:none;", css)
        self.assertIn("button.dmca-reveal:focus-visible,a.dmca-revealed:focus-visible{outline:2px solid var(--ink);outline-offset:2px}", css)


if __name__ == "__main__":
    unittest.main()
