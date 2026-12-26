"""Detail pages for the undated printed books (owner-approved text, Dec 16-17, 2026).

The Raised-Bed Garden Planner, Dump First, Sort Later and 5-Minute Shutdown each get
/shop/<slug>/ in the same shell as /shop/teachers-pay-teachers/. No prices, and the
Amazon links use https://www.amazon.com/dp/<ASIN>?tag=sdwbooks-20.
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

LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def ld_blocks(doc):
    return [json.loads(x) for x in LD.findall(doc)]


def plain(fragment):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def card_for(doc, title):
    i = doc.find(f"<h3>{title}</h3>")
    start = doc.rfind('<li class="shop-card"', 0, i)
    end = doc.find("</div></li>", i)
    return doc[start:end + len("</div></li>")]


class BookPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {b["asin"]: (b, site.build_book_page(b)[1]) for b in site.BOOK_PAGES}
        cls.shop = site.build_shop()[1]
        cls.home = site.build_index()

    def test_home_title_is_unchanged_and_the_pages_stay_off_home(self):
        title = html.unescape(re.search(r"<title>(.*?)</title>", self.home).group(1))
        self.assertEqual(title, "Hobonichi, dot grid and ink restock tracker · Drop Watch")
        for book, _doc in self.pages.values():
            self.assertNotIn(book["path"], self.home)

    def test_titles_descriptions_canonical_and_open_graph(self):
        expected = {
            "B0HWCRKFQS": (
                "Raised-Bed Garden Planner Journal · Drop Watch",
                "An undated 7 x 10 in garden planner for three seasons of raised beds: bed maps, seed-starting logs, weekly pages and free printable tip-in pages.",
            ),
            "B0HV12KYY5": (
                "Dump First, Sort Later: ADHD Brain Dump Journal · Drop Watch",
                "An undated, neurodivergent-friendly A5 brain dump and task journal: 64 dump-and-triage spreads, task slicers and free printable add-on pages.",
            ),
            "B0HW2G7T4F": (
                "5-Minute Shutdown Evening Journal · Drop Watch",
                "An undated A5 evening journal: 120 one-page nights with three short prompts to close the day in five minutes, plus free printable refill pages.",
            ),
            "B0HQ5X3C7D": (
                "Undated Reading Journal for 100 Books · Drop Watch",
                "An undated 7 x 10 in reading journal: 100 one-page book reviews, a monthly reading log, a genre tracker, TBR lists and a 100-book shelf to color in.",
            ),
            "B0HSTYDQ8K": (
                "Undated Habit & Mood Tracker Journal · Drop Watch",
                "An undated 12-month habit and mood tracker journal in A5 or 6 x 9: a 10-habit tracker, 31-day mood log, monthly review and 52 weekly check-ins.",
            ),
        }
        for asin, (title, desc) in expected.items():
            book, doc = self.pages[asin]
            got_title = html.unescape(re.search(r"<title>(.*?)</title>", doc).group(1))
            got_desc = html.unescape(re.search(r'<meta name="description" content="(.*?)">', doc).group(1))
            self.assertEqual(got_title, title)
            self.assertEqual(got_desc, desc)
            self.assertLessEqual(len(site.title_core(got_title)), site.TITLE_LIMIT)
            self.assertLessEqual(len(got_desc), site.DESC_LIMIT)
            url = site.url_for(book["path"])
            self.assertIn(f'<link rel="canonical" href="{url}">', doc)
            self.assertIn(f'<meta property="og:title" content="{html.escape(title)}">', doc)
            self.assertIn(f'<meta property="og:url" content="{url}">', doc)
            self.assertIn('<meta property="og:type" content="website">', doc)
            self.assertIn('href="/assets/style.css', doc)
            self.assertIn('<header class="masthead">', doc)
            self.assertIn('<footer class="foot">', doc)

    def test_breadcrumb_and_approved_body_text(self):
        for book, doc in self.pages.values():
            main = doc.split("<main", 1)[1].split("</main>", 1)[0]
            text = plain(main)
            self.assertIn(f"Home › Shop › {book['crumb']}", text)
            self.assertIn(f"<h1>{html.escape(book['h1'])}</h1>", main)
            self.assertIn(book["lede"], text)
            for block in book["blocks"]:
                kind = block[0]
                if kind in ("h2", "h3", "p", "em"):
                    self.assertIn(block[1], text, book["path"])
                elif kind == "ul":
                    for item in block[1]:
                        if isinstance(item, list):
                            self.assertIn("".join(p[1] if isinstance(p, tuple) else p for p in item), text, book["path"])
                        elif isinstance(item, tuple):
                            self.assertIn(item[0], text, book["path"])
                            self.assertIn(item[1], text, book["path"])
                        else:
                            self.assertIn(item, text, book["path"])
                elif kind == "amazon":
                    self.assertIn(block[1], text, book["path"])
                elif kind == "amazons":
                    for label, _asin in block[1]:
                        self.assertIn(label, text, book["path"])
                elif kind == "tip":
                    self.assertIn(block[1], text, book["path"])
                elif kind == "shopmore":
                    self.assertIn("shop page", text, book["path"])
                    self.assertIn(block[1], text, book["path"])
                    self.assertIn("The Print Drop is our free tool for making custom planner pages.", text, book["path"])
                elif kind == "table":
                    for row in block[2]:
                        for cell in row:
                            if cell:
                                self.assertIn(cell, text, book["path"])
            end = book["amazon_end"]
            if isinstance(end, list):
                for label, _asin in end:
                    self.assertIn(label, text, book["path"])
            else:
                self.assertIn(end, text)

    def test_see_inside_images_and_plain_amazon_links(self):
        for book, doc in self.pages.values():
            url = f"https://www.amazon.com/dp/{book['asin']}?tag=sdwbooks-20"
            self.assertEqual(doc.count(f'href="{url}"'), 2, book["path"])
            self.assertIn(site.AMAZON_ASSOCIATE_DISCLOSURE, doc)
            self.assertIsNone(re.search(r"\$\s?\d", doc))
            self.assertNotIn('"Offer"', doc)
            self.assertNotIn('"price"', doc.lower())
            ver = f"?v={book['img_v']}" if book.get("img_v") else ""
            for stem, caption, alt in book["shots"]:
                src = f"/assets/shop/inside/{book['asin']}-{stem}.jpg{ver}"
                self.assertIn(f'src="{src}"', doc, book["path"])
                self.assertIn(f'alt="{html.escape(alt)}"', doc)
                self.assertIn(f"<figcaption>{html.escape(caption)}</figcaption>", doc)
                self.assertTrue((ROOT / "site/assets/shop/inside" / f"{book['asin']}-{stem}.jpg").is_file())
            if book.get("tip_url"):
                self.assertIn(f'href="{book["tip_url"]}"', doc)
            else:
                self.assertIn(f'href="{site.PRINT_DROP_URL}"', doc)
                self.assertNotIn("theprintdrop.com/tip-ins/", doc)
            self.assertNotIn("nofollow", doc)
            for edition in book.get("editions") or []:
                self.assertEqual(doc.count(f'href="https://www.amazon.com/dp/{edition["asin"]}?tag=sdwbooks-20"'), 2, book["path"])

    def test_book_and_faq_jsonld_match_the_approved_draft(self):
        for book, doc in self.pages.values():
            blocks = ld_blocks(doc)
            self.assertEqual([b["@type"] for b in blocks], ["BreadcrumbList", "Book", "FAQPage"])
            data = blocks[1]
            self.assertEqual(data["name"], book["schema_name"])
            self.assertEqual(data["author"], {"@type": "Organization", "name": "Stationery Drop Watch"})
            self.assertEqual(data["publisher"], {"@type": "Organization", "name": "Stationery Drop Watch LLC"})
            self.assertEqual(data["inLanguage"], "en")
            self.assertEqual(data["description"], book["schema_desc"])
            self.assertEqual(data["image"], "https://stationerydropwatch.com/assets/shop/inside/" + book["schema_image"])
            self.assertEqual(data["url"], site.url_for(book["path"]))
            self.assertNotIn("offers", data)
            self.assertNotIn("price", json.dumps(data).lower())
            if book.get("editions"):
                self.assertNotIn("bookFormat", data)
                self.assertNotIn("numberOfPages", data)
                self.assertNotIn("datePublished", data)
                self.assertNotIn("sameAs", data)
                self.assertEqual(
                    [(e["name"], e["bookFormat"], e["numberOfPages"], e["datePublished"], e["sameAs"])
                     for e in data["workExample"]],
                    [(e["name"], "https://schema.org/Paperback", e["pages"], e["published"],
                      f"https://www.amazon.com/dp/{e['asin']}") for e in book["editions"]])
            else:
                self.assertEqual(data["bookFormat"], "https://schema.org/Paperback")
                self.assertEqual(data["numberOfPages"], book["pages"])
                self.assertEqual(data["datePublished"], book["published"])
                self.assertEqual(data["sameAs"], f"https://www.amazon.com/dp/{book['asin']}")
            faq = blocks[2]["mainEntity"]
            self.assertEqual([(q, a) for q, a in book["faq"]],
                             [(m["name"], m["acceptedAnswer"]["text"]) for m in faq])
            section = re.search(r'<section class="card faq" id="book-faq">(.*?)</section>', doc, re.S).group(1)
            visible = re.findall(r"<summary>(.*?)</summary><p>(.*?)</p>", section, re.S)
            self.assertEqual([(html.unescape(q), html.unescape(a)) for q, a in visible], book["faq"])

    def test_shop_cards_keep_amazon_and_companion_links_and_add_details(self):
        for book, _doc in self.pages.values():
            label = book.get("card", book["h1"])
            card = card_for(self.shop, html.escape(label))
            url = f"https://www.amazon.com/dp/{book['asin']}?tag=sdwbooks-20"
            self.assertEqual(card.count(url), 2, label)
            self.assertIn(f'href="{url}" data-own-product', card)
            self.assertIn("View on Amazon", card)
            self.assertIn(f'<a class="btn-ghost" href="/{book["path"]}">About this journal</a>', card)
            self.assertIn("<summary>Details</summary>", card)
            self.assertNotIn(">Details</a>", card)
            if book.get("tip_url"):
                self.assertIn("shop-companion", card)
                self.assertIn(book["tip_url"], card)
            else:
                self.assertNotIn("shop-companion", card)
        self.assertEqual(self.shop.count('class="btn-ghost" href="/shop/'), 5)
        habit = card_for(self.shop, "Habit &amp; Mood Tracker Journal")
        self.assertIn('href="https://www.amazon.com/dp/B0HQ5TLDK3?tag=sdwbooks-20" data-own-product', habit)
        self.assertEqual(habit.count('href="/shop/habit-and-mood-tracker-journal/">About this journal</a>'), 1)

    def test_sitemap_and_llms_list_the_pages(self):
        sm = site.build_sitemap()
        llms = site.build_llms_txt()
        for book, _doc in self.pages.values():
            url = site.url_for(book["path"])
            self.assertIn(f"<loc>{url}</loc><lastmod>{site.BOOK_PAGE_DATE}T00:00:00+00:00</lastmod>", sm)
            self.assertIn(f"- [{book['h1']}]({url}): {book['desc']}", llms)
        self.assertIsNone(re.search(r"\$\s?\d", llms))
