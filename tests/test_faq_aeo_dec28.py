"""FAQ answers stay short, JSON-LD parses, and the check-frequency question has one home.

The homepage FAQ is the canonical place for how often shops are checked. Product pages
used to repeat "How often do you check?" in the visible FAQ and in FAQPage JSON-LD.
"""
import html
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SITE = ROOT / "site"
LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
FAQ_ITEM_RE = re.compile(
    r'<details class="faq-item"[^>]*>\s*<summary>(.*?)</summary>\s*<p>(.*?)</p>',
    re.S,
)
CHECK_FREQ_Q = re.compile(r"^How often do you check(?: the shops)?\?$")
HOME_CHECK_Q = "How often do you check the shops?"
FAQ_ANSWER_LIMIT = 1000
HOME_TITLE = "Hobonichi, dot grid and ink restock tracker · Drop Watch"


def html_pages():
    return [
        (path.relative_to(SITE).as_posix(), path.read_text(encoding="utf-8"))
        for path in sorted(SITE.rglob("*.html"))
    ]


def jsonld_blocks(doc):
    blocks = []
    for raw in LD_RE.findall(doc):
        parsed = json.loads(html.unescape(raw.replace("<\\/", "</")))
        if isinstance(parsed, list):
            blocks.extend(parsed)
        else:
            blocks.append(parsed)
    return blocks


def visible_faq(doc):
    pairs = []
    for q, a in FAQ_ITEM_RE.findall(doc):
        pairs.append((
            html.unescape(re.sub(r"<[^>]+>", "", q)).strip(),
            html.unescape(re.sub(r"<[^>]+>", "", a)).strip(),
        ))
    return pairs


def schema_faq(doc):
    pairs = []
    for obj in jsonld_blocks(doc):
        if obj.get("@type") != "FAQPage":
            continue
        for q in obj.get("mainEntity") or []:
            pairs.append((q.get("name") or "", (q.get("acceptedAnswer") or {}).get("text") or ""))
    return pairs


class FaqAeoDec28Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = html_pages()

    def test_jsonld_parses_on_every_html_page(self):
        failed = []
        parsed_pages = 0
        for name, doc in self.pages:
            raws = LD_RE.findall(doc)
            if not raws:
                continue
            try:
                blocks = jsonld_blocks(doc)
            except json.JSONDecodeError as exc:
                failed.append((name, str(exc)))
                continue
            self.assertTrue(blocks, name)
            parsed_pages += 1
            for block in blocks:
                self.assertIsInstance(block, dict, name)
                self.assertIn("@type", block, name)
        self.assertEqual(failed, [])
        self.assertGreater(parsed_pages, 50)

    def test_faqpage_questions_match_the_visible_faq(self):
        mismatches = []
        for name, doc in self.pages:
            visible = [q for q, _a in visible_faq(doc)]
            schema = [q for q, _a in schema_faq(doc)]
            if visible != schema:
                mismatches.append((name, visible, schema))
            for _q, answer in schema_faq(doc):
                self.assertTrue(answer.strip(), name)
        self.assertEqual(mismatches, [])

    def test_faq_answers_stay_under_the_length_limit(self):
        long = []
        for name, doc in self.pages:
            for q, a in schema_faq(doc):
                if len(a) > FAQ_ANSWER_LIMIT:
                    long.append((name, q, len(a)))
            for q, a in visible_faq(doc):
                # Visible answers can include a shop URL as link text on the homepage.
                if len(a) > FAQ_ANSWER_LIMIT + 40:
                    long.append((name, q, len(a), "visible"))
        self.assertEqual(long, [])

    def test_check_frequency_question_stays_on_the_homepage_faq(self):
        found = []
        for name, doc in self.pages:
            visible_qs = [q for q, _a in visible_faq(doc) if CHECK_FREQ_Q.match(q)]
            schema_qs = [q for q, _a in schema_faq(doc) if CHECK_FREQ_Q.match(q)]
            if visible_qs or schema_qs or "How often do you check?" in doc:
                found.append((name, visible_qs, schema_qs))
        self.assertEqual(found, [("index.html", [HOME_CHECK_Q], [HOME_CHECK_Q])])
        home = dict(self.pages)["index.html"]
        self.assertIn(HOME_CHECK_Q, home)
        self.assertIn('<details class="how-check" id="how-we-check" open>', home)
        title = html.unescape(re.search(r"<title>(.*?)</title>", home).group(1))
        self.assertEqual(title, HOME_TITLE)

    def test_built_homepage_faq_answers_match_the_builder(self):
        built = site.build_index()
        home = dict(self.pages)["index.html"]
        self.assertEqual(schema_faq(built), schema_faq(home))
        for q, a in schema_faq(built):
            self.assertLessEqual(len(a), FAQ_ANSWER_LIMIT, q)

    def test_what_do_you_track_keeps_the_lamy_pointer_when_lamy_is_live(self):
        self.assertTrue(site.LAMY_LIVE)
        pointer = "Our Lamy release calendar lists special and limited edition pens, without stock checks."
        built = site.build_index()
        home = dict(self.pages)["index.html"]
        for doc in (built, home):
            answer = next(a for q, a in schema_faq(doc) if q == "What do you track?")
            self.assertIn(pointer, answer)
            self.assertLessEqual(len(answer), FAQ_ANSWER_LIMIT, answer)
            visible = next(a for q, a in visible_faq(doc) if q == "What do you track?")
            self.assertIn(pointer, visible)
            self.assertLessEqual(len(visible), FAQ_ANSWER_LIMIT, visible)
        for brand in (
            "Archer and Olive", "Leuchtturm1917", "Scribbles That Matter", "Rhodia",
            "Notebook Therapy", "Hobonichi", "Stalogy", "Maruman Mnemosyne", "Tomoe River",
            "Sterling Ink", "Aura Estelle", "Wonderland 222", "Nakabayashi Yu-Sari",
            "Sakae Iroful", "LIFE", "TAKE A NOTE", "Diamine", "Sailor", "Robert Oster",
            "Wearingeul", "Ferris Wheel Press", "Field Notes",
        ):
            self.assertIn(brand, answer, brand)


if __name__ == "__main__":
    unittest.main()
