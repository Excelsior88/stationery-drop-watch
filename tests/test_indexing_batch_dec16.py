"""SEO and AEO for the Dec 16, 2026 indexing batch.

Counts, shop names and check times come from the same stock and ink data the pages render.
Cover wording for Candy Dream is Hobonichi's own product text, not a shop blurb.
"""
import datetime as dt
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


def meta(doc):
    title = html.unescape(re.search(r"<title>(.*?)</title>", doc).group(1))
    desc = html.unescape(re.search(r'<meta name="description" content="(.*?)">', doc).group(1))
    return title, desc


def lede(doc):
    raw = re.search(r'<p class="lede">(.*?)</p>', doc, re.S).group(1)
    return html.unescape(re.sub(r"<[^>]+>", "", raw))


def blocks(doc):
    return [json.loads(x) for x in LD.findall(doc)]


class IndexingBatchTests(unittest.TestCase):
    def test_home_title_is_unchanged(self):
        title, _desc = meta(site.build_index())
        self.assertEqual(title, "Hobonichi, dot grid and ink restock tracker · Drop Watch")

    def test_christmas_title_description_and_open_cutoffs_first(self):
        doc = site.build_christmas_cutoffs()[1]
        title, desc = meta(doc)
        self.assertEqual(site.title_core(title), "Last day to order stationery for Christmas 2026")
        if site.christmas_archived():
            self.assertEqual(desc, site.XMAS_ARCHIVE_BLURB)
        else:
            self.assertIn(f"{len(site.XMAS_POSTED_IDS)} have", desc)
        self.assertLessEqual(len(desc), site.DESC_LIMIT)
        quick = html.unescape(doc.split('id="quick"', 1)[1].split("</ul>", 1)[0])
        self.assertNotIn("Still open:", quick)
        lead = site.christmas_ahead_sentence()
        self.assertIn(lead, quick)
        self.assertLess(quick.index(lead), quick.index("has passed"))
        # Dec 15 Australian cutoffs are not still ahead once Sydney's date is Dec 16.
        sydney = dt.datetime(2026, 12, 15, 20, 54, tzinfo=site.DETROIT)
        evening = site.christmas_ahead_sentence(sydney)
        self.assertIn("Goulet's Standard in the US", evening)
        self.assertNotIn("Minimaru", evening)
        self.assertNotIn("Milligram", evening)
        morning = site.christmas_ahead_sentence(dt.datetime(2026, 12, 16, 8, 0, tzinfo=site.DETROIT))
        self.assertIn("Dec 16", morning)
        self.assertNotIn("Dec 15", morning)

    def test_where_to_buy_names_every_format_and_leads_with_the_live_count(self):
        doc = site.build_where_to_buy()[1]
        title, desc = meta(doc)
        self.assertIn("Hobonichi", title)
        self.assertLessEqual(len(site.title_core(title)), site.TITLE_LIMIT)
        for name in ("Original A6", "Planner A6", "Cousin A5", "Weeks", "Weeks Mega", "HON", "Covers"):
            self.assertIn(name, desc)
        self.assertLessEqual(len(desc), site.DESC_LIMIT)
        text = lede(doc)
        hobo = site.hobo_products()
        n_shops = len({l["store_id"] for l in hobo})
        n_buy = len(site._buy_shops(hobo))
        self.assertTrue(text.startswith(f"Right now, {n_buy} of the {n_shops} shops"))
        self.assertIn("2027 Hobonichi item in stock or on preorder", text)
        art = next(b for b in blocks(doc) if b["@type"] == "Article")
        check = site.iso_date_detroit(site.stock["run_finished"])
        self.assertGreaterEqual(art["dateModified"], check)

    def test_inkvent_lede_is_the_live_answer_and_date_modified_follows_the_ink_check(self):
        doc = site.build_inkvent()[1]
        text = lede(doc)
        self.assertTrue(text.startswith("Right now, ") or text.startswith("Every status below"))
        # Cadence descriptions on the signup box use the owner-approved em dash; the rest of the page still has none.
        self.assertNotIn("\u2014", re.sub(r'<fieldset class="strip-cadence">.*?</fieldset>', "", doc, flags=re.S))
        art = next(b for b in blocks(doc) if b["@type"] == "Article")
        check = site.iso_date_detroit(site.INK_STOCK["run_finished"])
        self.assertGreaterEqual(art["dateModified"], check)

    def test_batch_designs_open_with_a_live_stock_sentence(self):
        slugs = (
            "moomin-a-day-in-the-life-of-snufkin",
            "candy-dream",
            "once-in-spring",
            "meteor-shower-in-the-light-blue-forest",
            "leather-forest-green",
        )
        for slug in slugs:
            d = next(x for x in site.DESIGNS if x["slug"] == slug)
            doc = site.build_design(d)[1]
            text = lede(doc)
            with self.subTest(page=slug):
                statuses = {r["status"] for r in site.design_listings(d)}
                if statuses.intersection(site.BUYABLE):
                    self.assertRegex(text, r"^(In stock|On preorder)")
                elif statuses == {"unknown"}:
                    self.assertTrue(text.startswith("We couldn't check the shops that list it"))
                elif "unknown" in statuses:
                    self.assertTrue(text.startswith("No checked listing was in stock or on preorder. "
                                                    "Other listings remain unverified"))
                else:
                    self.assertTrue(text.startswith("Not in stock or on preorder"))
                self.assertIn("Hobonichi", meta(doc)[0])
                self.assertLessEqual(len(site.title_core(meta(doc)[0])), site.TITLE_LIMIT)
                if slug != "meteor-shower-in-the-light-blue-forest":
                    self.assertIn("restock", meta(doc)[0].lower())

    def test_candy_dream_cover_text_is_hobonichis(self):
        d = next(x for x in site.DESIGNS if x["slug"] == "candy-dream")
        about = site.design_about(d)
        self.assertIn("deep navy backdrop", about)
        self.assertIn("Kintaro candy", about)
        self.assertIn("219 pages of grid paper in the English version", about)
        self.assertNotIn("180 g", about)
        self.assertNotIn("182 g", about)
        self.assertNotIn("15 mm", about)
        self.assertNotIn("16 mm", about)
        self.assertNotIn("¥", about)

    def test_once_in_spring_description_names_the_designer_and_covers_already_link_it(self):
        d = next(x for x in site.DESIGNS if x["slug"] == "once-in-spring")
        _title, desc = meta(site.build_design(d)[1])
        self.assertIn("Akiko Miyakoshi", desc)
        for slug in ("akiko-miyakoshi-airport-a5", "akiko-miyakoshi-airport-a6"):
            cover = next(x for x in site.DESIGNS if x["slug"] == slug)
            self.assertIn("once-in-spring/", site.build_design(cover)[1])

    def test_meteor_title_keeps_hobonichi(self):
        d = next(x for x in site.DESIGNS if x["slug"] == "meteor-shower-in-the-light-blue-forest")
        title, desc = meta(site.build_design(d)[1])
        self.assertEqual(site.title_core(title), "Hobonichi Weeks 2027 Meteor Shower restock")
        self.assertIn("Hobonichi", title)
        self.assertIn("Hiroko Kubota", desc)
        self.assertIn("Light Blue Forest", desc)

    def test_everyday_faq_uses_live_shop_counts(self):
        g = next(x for x in site.GROUPS if x["slug"] == site.EVERYDAY_SLUG)
        doc = site.build_group(g)[1]
        faq = next(b for b in blocks(doc) if b["@type"] == "FAQPage")
        names = [q["name"] for q in faq["mainEntity"]]
        self.assertIn("Is the Leuchtturm1917 Hardcover Medium (A5) ruled notebook in stock?", names)
        self.assertIn("Are Rhodia Classic Webnotebooks in stock?", names)
        ruled = next(q for q in faq["mainEntity"] if q["name"].startswith("Is the Leuchtturm1917"))
        self.assertRegex(ruled["acceptedAnswer"]["text"], r"at the last check")

    def test_shop_books_have_no_price(self):
        doc = site.build_shop()[1]
        il = next(b for b in blocks(doc) if b["@type"] == "ItemList")
        books = [el["item"] for el in il["itemListElement"] if el.get("item", {}).get("@type") == "Book"]
        self.assertEqual(len(books), len(site.SHOP_ORDER))
        raw = " ".join(LD.findall(doc))
        for banned in ('"Product"', '"Offer"', '"price"', "priceCurrency"):
            self.assertNotIn(banned, raw)
        for book in books:
            self.assertEqual(book["author"]["name"], "Stationery Drop Watch")
            self.assertIn(book["bookFormat"], ("https://schema.org/Paperback", "https://schema.org/Hardcover"))
            self.assertGreater(book["numberOfPages"], 0)
            self.assertTrue(book["url"].startswith("https://www.amazon.com/dp/"))
            self.assertNotIn("tag=", book["url"])

    def test_sold_out_title_names_the_sections_and_itemlist_links_restock_pages(self):
        doc = site.build_sold_out()[1]
        title, _desc = meta(doc)
        items, _skipped = site.sold_out_everywhere()
        self.assertIn(str(len(items)), title)
        self.assertLessEqual(len(site.title_core(title)), site.TITLE_LIMIT)
        text = lede(doc)
        self.assertIn("Hobonichi", text)
        self.assertIn(str(len(items)), text)
        self.assertIn("sold out at every shop we track", text)
        il = next(b for b in blocks(doc) if b["@type"] == "ItemList")
        self.assertEqual(il["numberOfItems"], len(items))
        self.assertEqual(il["itemListElement"][0]["name"], items[0]["name"])
        self.assertTrue(il["itemListElement"][0]["url"].startswith("https://stationerydropwatch.com/"))

    def test_llms_lists_hubs_batch_pages_and_sold_out(self):
        txt = site.build_llms_txt("2026-12-16")
        for path in (
            "hobonichi-weeks-2027/",
            "hobonichi-weeks-mega-2027/",
            "hobonichi-techo-2027-original-a6/",
            "hobonichi-techo-2027-cousin-a5/",
            "hobonichi-techo-2027-covers/",
            "hobonichi-weeks-2027/moomin-a-day-in-the-life-of-snufkin/",
            "hobonichi-weeks-mega-2027/candy-dream/",
            "hobonichi-weeks-2027/once-in-spring/",
            "hobonichi-weeks-2027/meteor-shower-in-the-light-blue-forest/",
            "hobonichi-weeks-2027/leather-forest-green/",
            "sold-out-everywhere/",
        ):
            self.assertIn(site.url_for(path), txt)
        self.assertIsNone(re.search(r"\$\s?\d", txt))

    def test_christmas_link_runs_through_dec_24(self):
        self.assertIn("last-day-to-order-for-christmas-delivery-2026/", site.christmas_order_line(dt.date(2026, 12, 16)))
        self.assertIn("last-day-to-order-for-christmas-delivery-2026/", site.christmas_order_line(dt.date(2026, 12, 24)))
        self.assertEqual(site.christmas_order_line(dt.date(2026, 12, 25)), "")
        tracker = site.build_hobo_tracker()
        weeks = site.build_group(next(g for g in site.GROUPS if g["slug"] == "hobonichi-weeks-2027"))[1]
        mega = site.build_group(next(g for g in site.GROUPS if g["slug"] == "hobonichi-weeks-mega-2027"))[1]
        show = dt.datetime.now(site.DETROIT).date() <= site.XMAS_LINK_THROUGH
        for doc in (tracker, weeks, mega):
            self.assertEqual("last-day-to-order-for-christmas-delivery-2026/" in doc, show)


if __name__ == "__main__":
    unittest.main()
