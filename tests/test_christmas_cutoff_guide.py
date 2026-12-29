"""Christmas 2026 last-order guide (built Nov 29, 2026; owner yes t2169u; go-live recheck Dec 1, 2026)."""
import datetime as dt
import html as htmllib
import json
import re
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site

# Frozen clocks so cutoff copy does not depend on the day the suite runs.
CUTOFF_STILL_AHEAD = dt.datetime(2026, 12, 24, 8, 0, tzinfo=site.DETROIT)
CUTOFF_ALL_PASSED = dt.datetime(2026, 12, 29, 12, 0, tzinfo=site.DETROIT)
EXPIRED_AHEAD = "The shop order-by dates we read have passed. The table still has each shop's wording."


@contextmanager
def frozen_christmas(when):
    """Pin archive and ahead-sentence clocks used by the Christmas guide build."""
    today = when.astimezone(site.DETROIT).date()
    archived = site.christmas_archived
    ahead = site.christmas_ahead_sentence
    notice = site.christmas_archive_notice

    def archived_at(today_arg=None):
        return archived(today if today_arg is None else today_arg)

    def ahead_at(now=None):
        return ahead(when if now is None else now)

    def notice_at(today_arg=None):
        return notice(today if today_arg is None else today_arg)

    with mock.patch.object(site, "christmas_archived", archived_at), \
            mock.patch.object(site, "christmas_ahead_sentence", ahead_at), \
            mock.patch.object(site, "christmas_archive_notice", notice_at):
        yield

SLUG = "last-day-to-order-for-christmas-delivery-2026"
BANNED = re.compile(r"designphil|midori|traveler|pen heaven|appelboom|oblation|pen chalet|amazon\.|amzn\.|[?&]tag=", re.I)
POSTED = (
    "The Goulet Pen Company",
    "Yoseka Stationery",
    "Laywine's",
    "M.Lovewell",
    "Lovenotebooks",
    "Baum-kuchen",
    "Blesket Canada",
    "Kinokuniya USA",
    "Minimaru",
    "The Paper Mouse",
    "Milligram",
    "Pen Boutique",
    "Jenni Bick",
)
SOURCES = (
    "https://www.gouletpens.com/policies/shipping-policy",
    "https://yosekastationery.com/blogs/news/2026-yoseka-holiday-schedule",
    "https://laywines.com/pages/holiday-2026-hours-and-shipping-deadlines",
    "https://www.mlovewell.com/policies/shipping-policy",
    "https://lovenotebooks.com/pages/holiday-shipping-calendar",
    "https://www.baum-kuchen.net/",
    "https://blesket.com/pages/stationery-store-near-toronto",
    "https://usa.kinokuniya.com/",
    "https://minimaru.com/pages/sending-gifts-for-christmas",
    "https://www.thepapermouse.com/policies/shipping-policy",
    "https://milligram.com/pages/shipping",
    "https://www.jennibick.com/",
    "https://www.penboutique.com/",
    "https://www.usps.com/holiday/holiday-shipping-dates.htm",
    "https://about.usps.com/newsroom/national-releases/2026/0922-usps-recommends-2026-holiday-mailing-shipping-dates.htm",
    "https://assets.ups.com/adobe/assets/urn:aaid:aem:e8548535-8096-4fa9-9cef-2b81aef7c26c/original/as/year-end-holiday-schedule-us-en.pdf",
    "https://www.fedex.com/content/dam/fedex/us-united-states/services/2026_Peak_Last_Day_to_ship.pdf",
    "https://www.fedex.com/en-us/holiday/last-days-to-ship.html",
)


def doc():
    fname, html = site.build_christmas_cutoffs()
    assert fname == SLUG + "/"
    return html


def visible(html):
    main = re.search(r"<main.*?</main>", html, re.S).group(0)
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>", "", main, flags=re.S)))


class ChristmasCutoffGuideTests(unittest.TestCase):
    def test_slug_and_listing_everywhere(self):
        self.assertIn((SLUG + "/", "Christmas delivery order dates (2026)"), site.GUIDES)
        self.assertEqual(len(site.GUIDES), 12)  # (Dec 26: +1 after-Christmas restock watch guide) (Dec 23: +1 ADHD and neurodivergent journals guide) (Dec 13: +1 Field Notes Quarterly Editions guide) (Dec 10: +1 Japanese-edition Hobonichi guide)
        self.assertIn(SLUG + "/", site.GUIDE_BLURBS)
        _, idx = site.build_guides_index()
        self.assertIn("12 guides", idx)
        self.assertIn(f'href="/{SLUG}/"', idx)
        start = idx.index('<ul class="guide-list">')
        self.assertEqual(idx[start:idx.index("</ul>", start)].count("<li>"), len(site.GUIDES))
        self.assertIn(f"/{SLUG}/", site.build_sitemap())
        items = site.search_index()["items"]
        self.assertTrue(any(i["id"] == "guide-" + SLUG and i["u"] == f"/{SLUG}/" for i in items))

    def test_meta_and_typography(self):
        html = doc()
        desc = re.search(r'<meta name="description" content="([^"]*)"', html).group(1)
        self.assertLessEqual(len(htmllib.unescape(desc)), 155)
        self.assertGreaterEqual(len(htmllib.unescape(desc)), 110)
        self.assertIn(f'<link rel="canonical" href="https://stationerydropwatch.com/{SLUG}/">', html)
        text = visible(html) + htmllib.unescape(desc)
        # Cadence descriptions on the signup box use the owner-approved em dash; the rest of the page still has none.
        self.assertNotIn("\u2014", re.sub(r'<fieldset class="strip-cadence">.*?</fieldset>', "", html, flags=re.S))
        self.assertNotIn("\u2013", text)  # nor en dashes in the visible text
        self.assertNotIn(" bullet journal", text.lower())
        self.assertNotRegex(html, BANNED)
        article = re.search(r"<article.*?</article>", html, re.S).group(0)
        self.assertNotIn("Stationery Drop Watch LLC", article)
        self.assertIn("Guides", html)
        self.assertIn('aria-current=page', re.search(r'<nav class="site-nav site-nav-bar" aria-label="Main">(.*?)</nav>', html).group(1))
        self.assertIn('href="/guides/"', html)

    def test_json_ld_parses(self):
        html = doc()
        blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]
        kinds = {b["@type"] for b in blocks}
        self.assertTrue({"Article", "FAQPage", "BreadcrumbList"} <= kinds)
        art = next(b for b in blocks if b["@type"] == "Article")
        self.assertEqual(art["datePublished"], "2026-12-01")
        self.assertGreaterEqual(art["dateModified"], art["datePublished"])
        self.assertEqual(art["headline"], "Last day to order stationery for Christmas delivery, shop by shop (2026)")

    def test_posted_shops_and_sources(self):
        with frozen_christmas(CUTOFF_ALL_PASSED):
            html = doc()
        text = visible(html)
        for name in POSTED:
            self.assertIn(name, text)
        for url in SOURCES:
            self.assertIn(url, html)
        self.assertNotIn("2026-holiday-reminders", html)  # that Yoseka URL is the 2025 post
        self.assertIn("When do USPS, UPS and FedEx say to ship? (Carrier dates, not shop dates)", text)
        self.assertIn("posted a 2026 cutoff yet", text.lower())
        self.assertNotIn("as the shop published it", text.lower())
        self.assertNotIn("the post does not name", text.lower())
        self.assertIn("Last day to order", html)
        # dates we actually read
        self.assertIn("December 15", text)  # Goulet Standard US
        self.assertIn("December 16", text)  # Yoseka / Lovenotebooks priority
        self.assertIn("December 14", text)  # M.Lovewell / Lovenotebooks standard / Laywine's
        self.assertIn("December 7", text)  # Baum / Goulet FedEx Economy
        self.assertIn("December 3", text)  # Kinokuniya
        self.assertIn("The online order-by date to receive an online order before Christmas, Friday, December 18, has passed.", text)  # Blesket moved from Dec 15 (Dec 1 recheck); passed Dec 19
        self.assertNotIn("Order by Friday, December 18 to receive an online order", text)
        self.assertNotIn("Order by Tuesday, December 15 to receive an online order", text)
        self.assertIn("The Parcel Post cutoff, Wednesday, December 2, has passed", text)  # Minimaru, New Zealand
        self.assertIn("the Parcel Post cutoff there, Wednesday, December 9, has passed", text)  # Minimaru, Northern Territory, passed Dec 10
        self.assertIn("the Parcel Post cutoff there, Friday, December 11, has passed", text)  # Minimaru, Western Australia, passed Dec 12
        self.assertIn("The FedEx Priority cutoff, Friday, December 11, has passed", text)  # Goulet intl, passed Dec 12
        self.assertIn("the Standard Shipping cutoff there, Friday, December 11, has passed", text)  # Milligram NT/WA, passed Dec 12
        self.assertNotIn("Still open:", text)
        self.assertIn(EXPIRED_AHEAD, text)
        self.assertEqual(site.christmas_ahead_sentence(CUTOFF_ALL_PASSED), EXPIRED_AHEAD)
        self.assertIn("The Monday, Dec 14 cutoffs have passed too", text)  # passed Dec 15
        self.assertIn("The Tuesday, Dec 15 cutoffs have passed too", text)  # passed Dec 16
        self.assertIn("The Standard cutoff, Tuesday, December 15, has passed.", text)  # Goulet US, passed Dec 16
        self.assertNotIn("Order by Tuesday, December 15", text)
        self.assertIn("The order-by date, Monday, December 14, has passed.", text)  # M.Lovewell, passed Dec 15
        self.assertIn("The Express Post cutoff to Victoria, Wednesday, December 16, has passed; the Parcel Post cutoff there, Tuesday, December 15, has passed", text)  # Minimaru, all passed Dec 17
        self.assertIn("The Wednesday, Dec 16 cutoffs have passed too", text)  # passed Dec 17
        self.assertIn("The order-by date, Wednesday, December 16, has passed.", text)  # Yoseka, passed Dec 17
        self.assertIn("The priority shipping cutoff, Wednesday, December 16, has passed", text)  # Lovenotebooks, passed Dec 17
        self.assertIn("The online ordering deadline for delivery by Christmas, Tuesday, December 15, has passed.", text)  # Greenstar Paperie, added Dec 17
        self.assertIn("https://greenstarpaperie.com/", html)
        self.assertIn("not a US cutoff", text)
        self.assertIn("Christmas delivery is not guaranteed", text)
        self.assertIn("November 30, 2026", text)  # Laywine's Standard to Canada territories
        self.assertIn("has passed", text.lower())  # Laywine's territories Nov 30, and Minimaru NZ Parcel Post Dec 2
        self.assertIn("Kinokuniya USA's last day to order for Christmas delivery, Thursday, Dec 3, has passed.", text)
        self.assertIn("The order-by date, Thursday, December 3, has passed.", text)  # Kinokuniya USA row, Dec 4 morning refresh
        self.assertIn("The Express Shipping cutoff to VIC, NSW, QLD and SA, Friday, December 18, has passed; the Standard Shipping cutoff there, Tuesday, December 15, has passed", text)  # Milligram, added Dec 4; Standard passed Dec 16; Express passed Dec 19
        self.assertIn("the Express Shipping cutoff to NT and WA, Friday, December 18, has passed too", text)  # Milligram, passed Dec 19
        self.assertIn("The Expedited cutoff, Monday, December 21, has passed. The Ground cutoff, Friday, December 18, has passed.", text)  # Pen Boutique, added Dec 9; Ground passed Dec 19; Expedited passed Dec 22
        self.assertIn("The Express Shipping cutoff, Monday, December 14, has passed", text)  # Milligram NZ/intl, passed Dec 15
        self.assertNotIn("copy-of-holiday-2025-shipping-deadlines", html)
        self.assertIn("https://laywines.com/pages/holiday-2026-hours-and-shipping-deadlines", html)
        self.assertIn("loaded again with the same dates on Dec 3", html)
        self.assertIn("The USPS Priority Mail Express cutoff, 4pm ET on Friday, December 18, has passed, and so have the USPS Priority Mail cutoff, 4pm ET on Thursday, December 17", text)  # The Paper Mouse, added Dec 3; Priority Mail passed Dec 18; Express passed Dec 19
        self.assertIn("The express shipping cutoff, Friday, December 18, has passed. The priority shipping cutoff, Wednesday, December 16, has passed", text)  # Lovenotebooks, express passed Dec 19
        self.assertIn("The Friday, Dec 18 cutoffs have passed too", text)  # passed Dec 19
        self.assertIn("and so has the Priority Mail date, Friday, Dec. 18.", text)  # USPS, passed Dec 19
        self.assertIn("and so has the 4-day date, Friday, Dec. 18.", text)  # FedEx Ground, passed Dec 19
        self.assertIn("and the Standard Shipping cutoff, 4pm ET on Wednesday, December 16.", text)  # The Paper Mouse, passed Dec 17
        self.assertIn("Order by 2 pm on Thursday, December 24", text)
        self.assertIn("The Next Day Air cutoff, Tuesday, December 22, has passed. The 2 Day Air cutoff, Monday, December 21, has passed. The Standard Shipping cutoff, Thursday, December 17, has passed.", text)  # Jenni Bick, added Dec 15; Next Day Air passed Dec 23
        self.assertIn("Choose in-store pickup until Thursday, December 24 at noon.", text)
        self.assertIn("https://cultpens.com/pages/delivery", html)
        self.assertIn("The Royal Mail Special Delivery cutoff, Sunday, December 20, has passed.", text)
        self.assertIn("The Tuesday, Dec 22 cutoffs have passed too", text)
        self.assertIn("The Wednesday, Dec 23 cutoff has passed too: Blesket's store pickup.", text)
        self.assertIn("The store pickup cutoff, Wednesday, December 23, has passed.", text)
        self.assertNotIn("Store pickup is available until Wednesday, December 23.", text)
        self.assertIn("The Next Day Air date, Wednesday, Dec. 23, has passed.", text)
        self.assertIn("The Express date, Wednesday, Dec. 23, has passed.", text)
        self.assertIn("The First Overnight, Priority Overnight and Standard Overnight Extra Hours date, Wednesday, Dec. 23, has passed.", text)
        self.assertIn("SameDay: Dec. 24.", text)
        self.assertIn("The 1-day date, Wednesday, Dec. 23, has passed.", text)
        self.assertIn("The 1Day Freight date, Wednesday, Dec. 23, has passed.", text)
        self.assertIn("The International Next Flight, First and Priority date, Wednesday, Dec. 23, has passed.", text)
        self.assertNotIn("Jenni Bick's in-store pickup", text)
        with frozen_christmas(CUTOFF_STILL_AHEAD):
            ahead_html = doc()
        ahead_text = visible(ahead_html)
        self.assertIn("Jenni Bick's in-store pickup", ahead_text)
        self.assertIn("Jenni Bick's in-store pickup", site.christmas_ahead_sentence(CUTOFF_STILL_AHEAD))
        self.assertIn("Goldspot Pens showed a holiday office-closure banner on December 24", text)
        self.assertIn("Zakka Joy's Holiday Shipping Guidelines page lists USPS carrier deadlines", text)
        self.assertIn("Our office/warehouse will be closed on December 24 &amp; 25.", html)
        self.assertIn("That's a wrap. Merry Christmas!", text)
        self.assertIn("30-byte application/blank on curl", html)
        self.assertIn("Automated fetches on Dec 24, 2026 returned a temporary error page", html)
        self.assertIn("The Standard cutoff to Toronto, the GTA, Montreal, Calgary and Vancouver, Thursday, December 17, 2026, has passed too.", text)  # Laywine's, passed Dec 18
        self.assertIn("The Thursday, Dec 17 cutoffs have passed too", text)  # passed Dec 18
        self.assertIn("The USPS Ground Advantage and First-Class Mail date, Thursday, Dec. 17, has passed", text)  # USPS, passed Dec 18
        self.assertIn("The Express Shipping cutoff, Monday, December 21, has passed.", text)  # Atlas Stationers, added Dec 18; passed Dec 22
        self.assertIn("https://www.atlasstationers.com/pages/shipping", html)

    def test_not_posted_lists_the_other_tracked_shops(self):
        html = doc()
        text = visible(html)
        posted_ids = set(site.XMAS_POSTED_IDS)
        names = site.tracked_shop_names()
        self.assertEqual(len(posted_ids), 17)  # Cult Pens added Dec 23, 2026 (JetPens Dec 21, Atlas Stationers Dec 18)
        self.assertEqual(len(names) - 17, 23)  # +4 indie Tomoe River planner brand stores, Dec 26, 2026
        for sid, name in names.items():
            if sid in posted_ids:
                continue
            self.assertIn(name, text)
        # do not treat a leftover older schedule, or a Cult Pens partner estimate, as a shop cutoff
        self.assertNotIn("JetPens", "".join(n for n in POSTED))
        self.assertIn("JetPens", text)

    def test_does_not_invent_cutoffs(self):
        html = doc()
        text = visible(html)
        # JetPens moved to the posted table on Dec 21, 2026, with the dated cutoff on its Shipping Information page
        not_posted = text[text.index("shops that haven't posted yet"):]
        not_posted_table = not_posted[:not_posted.index("When do USPS")]
        self.assertNotIn("JetPens", not_posted_table)
        self.assertIn("The FedEx Standard Overnight cutoff, Monday, December 21, has passed.", text)
        self.assertIn("https://www.jetpens.com/help/Shipping_Information", html)
        self.assertNotIn("order by about Dec", text.lower())
        self.assertNotIn("Designphil", text)
        self.assertNotIn("MIDORI", text)
        self.assertNotIn("Traveler's", text)
        self.assertNotIn("Travellers", text)

    def test_country_badges_match_stores_and_sit_under_shop_names(self):
        html = doc()
        names = site.tracked_shop_names()
        self.assertEqual(len(names), 40)  # +4 indie Tomoe River planner brand stores, Dec 26, 2026
        article = re.search(r"<article.*?</article>", html, re.S).group(0)
        for sid, name in names.items():
            self.assertIn(sid, site.REGION)
            self.assertIn(site.REGION[sid], site.REGION_NAME)
            tag = site.region_tag(sid)
            self.assertTrue(tag)
            # Same helper markup the trackers use, on the line under the shop name.
            self.assertIn(f"{site.E(name)}<br>{tag.lstrip()}", article)
            self.assertIn(f'data-store="{sid}"', article)
            self.assertIn(f'data-country="{site.REGION[sid]}"', article)
        # Display names already strip a trailing country (Leuchtturm1917 US); the badge carries it.
        self.assertIn("Leuchtturm1917 (official)<br>" + site.region_tag("leuchtturm-us").lstrip(), article)
        self.assertIn("Country tags show where each shop is based, not where it ships", article)
        # Both shop tables use the tracker table classes.
        self.assertGreaterEqual(article.count('<div class="table-wrap"><table class="stock">'), 2)
        # No guessed country codes: every badge in the article is from REGION.
        codes = set(re.findall(r'<span class="region"[^>]*>([A-Z]{2})</span>', article))
        self.assertTrue(codes <= set(site.REGION_NAME))
        self.assertTrue(codes <= {site.REGION[sid] for sid in names})

    def test_phone_table_wrap_is_scoped_to_this_guide(self):
        html = doc()
        article = re.search(r"<article[^>]*>", html).group(0)
        self.assertIn('class="prose guide xmas-cutoffs"', article)
        css = (ROOT / "site/assets/style.css").read_text()
        start = css.index("/* Christmas cutoff guide only")
        block = css[start:]
        self.assertIn("@media (max-width:640px)", block)
        self.assertIn("article.xmas-cutoffs", block)
        self.assertIn("overflow-wrap:break-word", block)
        self.assertIn("word-break:normal", block)
        self.assertIn("hyphens:none", block)
        # Site-wide tracker rules stay as they were.
        self.assertIn("table.stock{table-layout:fixed}", css)
        self.assertIn(".stock td,.stock th{overflow-wrap:anywhere}", css)
        # Other pages do not get the hook.
        self.assertNotIn("xmas-cutoffs", site.build_hobo_tracker())
        self.assertNotIn("xmas-cutoffs", site.build_gift_guide()[1])
        self.assertNotIn("xmas-cutoffs", site.build_guides_index()[1])

    def test_posted_shops_are_open_then_not_posted_fold_then_carriers(self):
        html = doc()
        # Posted dates are a normal open section, not a fold.
        self.assertIn("<h2>Which shops have posted a 2026 Christmas order date?</h2>", html)
        self.assertNotIn("Show 9 shops with posted dates", html)
        shops = re.search(r'<section class="card" id="shops">.*?</section>', html, re.S).group(0)
        self.assertNotIn("<details", shops)
        self.assertIn('<div class="table-wrap"><table class="stock">', shops)
        # Only the not-posted list is a native details/summary, loaded collapsed, no JS.
        folds = re.findall(r'<details class="guide-fold"(.*?)>', html)
        self.assertEqual(len(folds), 1)
        self.assertTrue(all("open" not in attrs for attrs in folds))
        self.assertIn(f"Show {len(site.tracked_shop_names()) - len(site.XMAS_POSTED_IDS)} shops that haven't posted yet", html)
        # After the quick answer: posted shops, then the not-posted fold, then carrier dates.
        self.assertLess(html.index('id="quick"'), html.index('id="shops"'))
        self.assertLess(html.index('id="shops"'), html.index('id="not-posted"'))
        self.assertLess(html.index('id="not-posted"'), html.index('id="carriers"'))

    def test_eyebrow_renders_the_checked_time_tag(self):
        html = doc()
        checked = site.fmt_et("2026-12-24T07:19:00-05:00")
        self.assertIn(
            '<p class="eyebrow">Guide · Christmas delivery 2026 · checked '
            f'<time class="time-instant" datetime="2026-12-24T07:19:00-05:00" title="{checked}">{checked}</time>'
            ', 17 shops have posted a cutoff</p>',
            html,
        )
        self.assertNotIn("&lt;time", html)
        lede = re.search(r'<p class="lede">(.*?)</p>', html, re.S).group(1)
        # Plain text (no time tag): local-time.js would otherwise rewrite a time tag and repeat the date.
        self.assertIn("around 7:19 AM ET", lede)
        self.assertNotIn("<time", lede)
        self.assertNotIn("at Dec 1", lede)

    def test_cutoff_rows_use_parallel_order_by_wording(self):
        html = doc()
        article = re.search(r"<article.*?</article>", html, re.S).group(0)
        # Lead with the date; same wording for missing method / international cutoff.
        for sid in site.XMAS_POSTED_IDS:
            cell = re.search(rf'data-store="{sid}"[^>]*>.*?<td>.*?</td><td>(.*?)</td>', article, re.S).group(1)
            # A shop whose only cutoff has passed (Kinokuniya USA from Dec 4) leads with the passed date instead.
            self.assertTrue(re.search(r"Order by |Order ASAP|, has passed\.", cell), sid)
            if sid == "kinousa":
                self.assertTrue(cell.startswith("The order-by date, Thursday, December 3, has passed."), cell)
            if sid in ("yoseka", "mlovewell", "lovenotebooks", "baum", "blesket", "kinousa"):
                if "Shipping method is not stated" not in cell and sid != "lovenotebooks":
                    # Lovenotebooks names standard/priority/express, so it should not use the missing-method line.
                    self.assertIn("Shipping method is not stated", cell, sid)
            if sid in ("yoseka", "mlovewell", "lovenotebooks", "baum"):
                self.assertIn("An international cutoff is not posted", cell, sid)
            if sid == "laywines":
                self.assertIn("The Standard cutoff to Canada territories, Monday, November 30, 2026, has passed, and so has the Monday, December 14, 2026 cutoff", cell)
                self.assertIn("has passed, and so has the Monday, December 14, 2026 cutoff with Standard to the rest of Canada", cell)


if __name__ == "__main__":
    unittest.main()
