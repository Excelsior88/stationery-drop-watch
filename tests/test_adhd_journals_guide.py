"""ADHD and neurodivergent journals guide: slug, registration, approved copy, SEO and content rules."""
import datetime as dt
import html
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

SLUG = "adhd-neurodivergent-journals"
TITLE = "ADHD & Neurodivergent Journals: Pick What Fits · Drop Watch"
DESC = ("Short, no-pressure guide to ADHD and neurodivergent journals: brain dumps, evening wind-downs, "
        "trackers and dot grid, plus why skipped days don't count.")
H1 = "ADHD and neurodivergent journals: pick what fits, and skip days without guilt"
FAQ = [
    ("What's a good journal for ADHD or neurodivergent adults?",
     "Look for undated pages, simple layouts and low-pressure prompts, so skipping days doesn't leave a trail of blank dates. Brain dump journals like our own Dump First, Sort Later are built around that idea."),
    ("Do I have to journal every day?",
     "No. Missing a day, a week or a month isn't failure. Flip to the next blank page and keep going."),
    ("What's a brain dump journal?",
     "A place to get everything out of your head onto paper first, without organizing it as you go. You can sort it later, or not at all."),
    ("Should I buy a new journal after a long break?",
     "You don't need to. An undated journal lets you pick up on the next blank page, whenever you come back."),
]


class AdhdJournalsGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fname, cls.doc = site.build_adhd_guide()
        cls.text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cls.doc)))

    def test_slug_and_registration(self):
        self.assertEqual(self.fname, SLUG + "/")
        self.assertIn("https://stationerydropwatch.com/adhd-neurodivergent-journals/", site.build_sitemap())
        self.assertIn('href="/adhd-neurodivergent-journals/"', site.build_guides_index()[1])
        self.assertIn('href="/adhd-neurodivergent-journals/"', site.build_index())
        self.assertIn(SLUG + "/", dict(site.GUIDES))
        self.assertIn(SLUG + "/", site.GUIDE_BLURBS)

    def test_title_description_and_canonical(self):
        title = html.unescape(re.search(r"<title>(.*?)</title>", self.doc).group(1))
        desc = html.unescape(re.search(r'<meta name="description" content="(.*?)">', self.doc).group(1))
        self.assertEqual(title, TITLE)
        self.assertEqual(desc, DESC)
        self.assertLessEqual(len(site.title_core(title)), site.TITLE_LIMIT)
        self.assertLessEqual(len(title), site.TITLE_FULL_LIMIT)
        self.assertLessEqual(len(desc), site.DESC_LIMIT)
        self.assertIn('<link rel="canonical" href="https://stationerydropwatch.com/adhd-neurodivergent-journals/">', self.doc)
        self.assertIn('<meta property="og:type" content="article">', self.doc)
        escaped = TITLE.replace("&", "&amp;")
        self.assertIn(f'<meta property="og:title" content="{escaped}">', self.doc)
        self.assertIn(f'<meta name="twitter:title" content="{escaped}">', self.doc)
        modified = dt.date.fromisoformat(site.guide_modified(site.build_adhd_guide))
        self.assertIn(f'<p class="eyebrow">Guide · Journals · updated {modified:%b %Y}</p>', self.doc)
        self.assertIn(f"<h1>{H1}</h1>", self.doc)

    def test_approved_copy_and_links(self):
        for snippet in (
            "A journal doesn't have to be daily to count.",
            "Pick undated.",
            "Your head feels like 47 open tabs?",
            "Bedtime thoughts won't switch off?",
            "You like seeing patterns?",
            "You'd rather have a blank page?",
            "You want pages built your way?",
            "Don't catch up.",
            "Coming back is the habit that matters, not doing it every day.",
            "These journals are organizing and reflection tools, not medical or mental health advice.",
        ):
            self.assertIn(snippet, self.text, snippet)
        for href in (
            "/shop/dump-first-sort-later/",
            "/shop/5-minute-shutdown/",
            "/shop/habit-and-mood-tracker-journal/",
            "/best-dot-grid-journals/",
            "/dot-grid-journal-restock-tracker/",
            "/shop/",
            "https://theprintdrop.com/",
        ):
            self.assertIn(f'href="{href}"', self.doc, href)

    def test_one_signup_and_content_rules(self):
        self.assertEqual(self.doc.count("kit-signup-form"), 1)
        self.assertIn('id="email-top"', self.doc)
        self.assertNotIn('id="email-bottom"', self.doc)
        low = self.text.lower()
        for banned in ("designphil", "midori", "traveler", "bullet journal", "amazon.com", "amzn."):
            self.assertNotIn(banned, low, banned)
        self.assertNotRegex(self.text, r"\$\s?\d")
        self.assertIn("sold on Amazon", self.text)

    def test_structured_data(self):
        lds = [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', self.doc, re.S)]
        types = {d["@type"]: d for d in lds}
        self.assertEqual({"BreadcrumbList", "Article", "FAQPage"}, set(types))
        art = types["Article"]
        self.assertEqual(art["headline"], H1)
        self.assertEqual(art["datePublished"], "2026-12-23")
        self.assertEqual(art["dateModified"], site.guide_modified(site.build_adhd_guide))
        self.assertEqual(art["url"], "https://stationerydropwatch.com/adhd-neurodivergent-journals/")
        crumbs = types["BreadcrumbList"]["itemListElement"]
        self.assertEqual([c["name"] for c in crumbs], ["Home", "Guides", "ADHD and neurodivergent journals"])
        questions = [(q["name"], q["acceptedAnswer"]["text"]) for q in types["FAQPage"]["mainEntity"]]
        self.assertEqual(questions, FAQ)
        visible = html.unescape(self.doc.replace("&#x27;", "'"))
        for q, ans in FAQ:
            self.assertIn(q, visible)
            self.assertIn(ans, visible)

    def test_shop_page_title_changed_and_h1_stayed(self):
        book = next(b for b in site.BOOK_PAGES if b["path"] == "shop/dump-first-sort-later/")
        doc = site.build_book_page(book)[1]
        self.assertIn("<title>Dump First, Sort Later: ADHD Brain Dump Journal · Drop Watch</title>", doc)
        self.assertIn('<meta property="og:title" content="Dump First, Sort Later: ADHD Brain Dump Journal · Drop Watch">', doc)
        self.assertIn('<meta name="twitter:title" content="Dump First, Sort Later: ADHD Brain Dump Journal · Drop Watch">', doc)
        self.assertIn("<h1>Dump First, Sort Later</h1>", doc)


if __name__ == "__main__":
    unittest.main()
