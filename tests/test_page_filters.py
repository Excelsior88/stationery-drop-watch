"""Shop lists share one search, store, and status filter. The Hobonichi tracker keeps its own.

The table is in the HTML, so the listings are there with no JavaScript. The browser test
drives the real app.js with synthetic rows, not shop data.
"""
import html
import json
import os
import re
import urllib.request
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

import scripts.build_site as site

ROOT = Path(__file__).resolve().parents[1]
PAGE_FILTER_BROWSER_REQUIRED = "SDW_REQUIRE_PAGE_FILTER_BROWSER"
PAGE_FILTER_BROWSER_MISSING = "Chrome or puppeteer-core is not available"
PAGE_FILTER_CHROME_CANDIDATES = (
    "/usr/local/bin/google-chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)


def page_filter_browser_chrome():
    configured = os.environ.get("CHROME")
    if configured:
        return configured
    for candidate in PAGE_FILTER_CHROME_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return PAGE_FILTER_CHROME_CANDIDATES[0]


def page_filter_browser_modules():
    return os.environ.get("NODE_PATH", "/tmp/qa-browser/node_modules")


def page_filter_browser_ready(chrome=None, modules=None):
    chrome = page_filter_browser_chrome() if chrome is None else chrome
    modules = page_filter_browser_modules() if modules is None else modules
    chrome_ok = Path(chrome).exists()
    puppeteer_ok = any((Path(part) / "puppeteer-core").exists() for part in modules.split(os.pathsep) if part)
    return chrome_ok and puppeteer_ok


def page_filter_browser_required():
    return os.environ.get(PAGE_FILTER_BROWSER_REQUIRED) == "1"


class PageFilterMarkupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        oe = None
        cls.docs = []
        cls.docs.append(("hobonichi-restock-tracker/", site.build_hobo_tracker()))
        for g in site.GROUPS:
            cls.docs.append(site.build_group(g, oe))
        for d in site.DESIGNS:
            cls.docs.append(site.build_design(d, oe))

    def test_every_multi_shop_list_has_the_same_filter(self):
        for name, doc in self.docs:
            if name == "hobonichi-restock-tracker/":
                for needle in ('id="f-product"', 'id="f-type"', 'id="f-store"', 'id="f-status"', 'id="f-q"', 'id="f-reset"', 'id="f-country"', 'id="f-instock"', 'id="f-sort"', 'aria-label="Filters"', "Based in", "All countries", "data-group-toggle", "Clear all", "Recently restocked"):
                    self.assertIn(needle, doc, name)
                self.assertIn("<noscript>", doc, name)
                continue
            rows = doc.count('data-store="')
            if rows < 2:
                continue
            self.assertIn('class="filters page-filter card-filter"', doc, name)
            self.assertIn('aria-label="Filters"', doc, name)
            self.assertIn('data-filter="store"', doc, name)
            self.assertIn('data-filter="status"', doc, name)
            self.assertIn('data-filter="q"', doc, name)
            self.assertIn('data-filter="reset"', doc, name)
            self.assertIn('data-filter="instock"', doc, name)
            products = len(re.findall(r'<section class="[^"]*\bgroup-sec\b', doc))
            self.assertEqual('data-filter="sort"' in doc, products > 1, name)
            if products > 1:
                self.assertIn("Sort products", doc, name)
            self.assertIn('<option value="in_stock">', doc, name)
            self.assertIn("Clear all", doc, name)
            self.assertIn("Nothing on this page matches those filters.", doc, name)
            self.assertGreaterEqual(rows, 2, name)
            if "data-country=" in doc:
                self.assertGreaterEqual(doc.count("data-country="), 2, name)

    def test_folded_tables_have_headers_and_never_render_empty(self):
        sold = dict(store_id="atlas", store="Atlas", status="sold_out", label="Sage",
                    type="Book", url="https://example.test/sage")
        link = dict(sold, store_id="paper", store="Paper", status="link_only")
        doc = site.collapsed_status_table([sold], [link])
        self.assertEqual(doc.count("<table "), 2)
        self.assertEqual(doc.count('<th scope="col">'), 6)
        self.assertNotIn("<tbody></tbody>", doc)
        self.assertIn("Show 1 sold-out listing</summary>", doc)
        self.assertIn("Show 1 shop you can check directly</summary>", doc)
        self.assertIn('<option value="in_stock">', site.list_filter([sold, link], "Shop", sort_products=False))
        for name, doc in self.docs:
            for table in re.findall(r'data-shop-table>(.*?)</table>', doc, re.S):
                self.assertIn('<caption class="sr-only">', table, name)
                self.assertEqual(table.count('<th scope="col">'), 3, name)
                self.assertIn("<tbody><tr", table, name)

    def _countries_for(self, name):
        if name == "hobonichi-restock-tracker/":
            return site.countries_present(p["store_id"] for p in site.hobo_products() + [r for r in site.LINK_ROWS if site.section_of(r) == "hobonichi"])
        for g in site.GROUPS:
            if name == g["slug"] + "/":
                return site.countries_present(l["store_id"] for l in site.group_listings(g) + site.link_listings(g["match"]))
        for d in site.DESIGNS:
            if name == site.design_fname(d):
                return site.countries_present(l["store_id"] for l in site.design_listings(d) + site.link_listings(d["match"]))
        return []

    def test_country_filter_uses_only_present_countries(self):
        """The Based-in filter lists the page's shop countries, from stores.json, and never invents one."""
        known = set(site.REGION_NAME)
        for name, doc in self.docs:
            countries = self._countries_for(name)
            if len(countries) < 2:
                self.assertNotIn('id="f-country"', doc, name)
                self.assertNotIn('data-filter="country"', doc, name)
                continue
            if name == "hobonichi-restock-tracker/":
                self.assertIn('id="f-country"', doc, name)
            else:
                self.assertIn('data-filter="country"', doc, name)
            self.assertIn("Based in", doc, name)
            self.assertIn("All countries", doc, name)
            for code in countries:
                self.assertIn(f'<option value="{code}">{site.REGION_NAME[code]}</option>', doc, name)
            # No country outside this page's data, and none outside the known map.
            listed = re.findall(r'<option value="([A-Z]{2})">', doc.split("Based in", 1)[1].split("</select>", 1)[0])
            self.assertEqual(listed, countries, name)
            self.assertTrue(set(listed) <= known, name)
        # The five codes in REGION_NAME are exactly the ones stores.json (plus the US site fixes) uses.
        self.assertEqual(set(site.REGION.values()) <= known, True)
        self.assertEqual(set(site.REGION.values()), set(site.countries_present(s["id"] for s in site.stores["stores"])))

    def test_group_trackers_have_a_hidden_expand_control(self):
        for name, doc in self.docs:
            is_group = name == "hobonichi-restock-tracker/" or any(name == g["slug"] + "/" for g in site.GROUPS)
            if is_group:
                self.assertIn('data-group-toggle', doc, name)
                self.assertIn("Expand all", doc, name)
                self.assertIn("hidden>Expand all</button>", doc, name)
            elif "data-group-toggle" in doc:
                # Design pages share list_filter; the control stays hidden because there are no groups.
                self.assertIn("hidden>Expand all</button>", doc, name)
                self.assertNotIn("group-fold", doc, name)
                self.assertNotIn("fam-block", doc, name)

    def test_jump_row_is_gone_and_design_pages_fold(self):

        for name, doc in self.docs:
            self.assertNotIn("Jump to", doc, name)
            self.assertNotIn('aria-label="Products on this page"', doc, name)
        for g in site.GROUPS:
            name = g["slug"] + "/"
            doc = next(doc for n, doc in self.docs if n == name)
            ds = site.designs_of(g["slug"])
            if not ds:
                self.assertNotIn("design-fold", doc, name)
                continue
            self.assertIn(f"<summary>Design pages ({len(ds)})</summary>", doc, name)
            self.assertNotIn('class="design-fold" open', doc, name)
            self.assertNotIn(">Design pages:</span>", doc, name)
            for d in ds:
                self.assertIn(f'href="/{site.design_fname(d)}"', doc, name)
            # The old jump targets stay on the groups, so a #link still has somewhere to land.
            for cid in re.findall(r'<section class="(?:compare )?group-sec" id="([^"]+)"', doc):
                self.assertTrue(cid, name)
            self.assertNotIn('class="shop-head"', doc, name)
            if g["slug"] == "dot-grid-journal-restock-tracker":
                self.assertIn("Leuchtturm1917 · Hardcover Medium (A5) dotted notebook", doc)
                self.assertIn("Leuchtturm1917 · Bullet Journal Edition 2", doc)
                self.assertIn("Leuchtturm1917 · Medium (A5) 120G dotted notebook", doc)
                # Dec 12, 2026: products sit inside one collapsible brand block each (brand accordions), as compare-head h3s.
                names = re.findall(r'<header class="compare-head"><h3>(.*?)</h3>', doc)
                brands = []
                for n in names:
                    if n.startswith("Archer and Olive"):
                        brands.append("ao")
                    elif n.startswith("Leuchtturm1917"):
                        brands.append("lt")
                    elif n.startswith("Scribbles That Matter"):
                        brands.append("stm")
                    elif n.startswith("Rhodia"):
                        brands.append("rh")
                    elif n.startswith("Notebook Therapy"):
                        brands.append("nt")
                    else:
                        self.fail("unexpected product group: " + n)
                self.assertEqual(brands, sorted(brands, key=lambda b: ("ao", "lt", "stm", "rh", "nt").index(b)))
                # Everyday lined and blank notebooks share the brand but live on /everyday-notebooks/, not this page.
                ao_ids = [c["id"] for c in site.stores["canonical"] if c.get("brand") == "archerandolive" and c.get("section") != "everyday"]
                self.assertEqual(brands.count("ao"), len(ao_ids))
                self.assertIn("Archer and Olive · Ice Castle dot grid notebook", names)
                self.assertIn("Archer and Olive · A5 Soft Cover Refill Notebook", names)
                self.assertIn("Archer and Olive · A5 Notepad Refill", names)
                self.assertLess(names.index("Archer and Olive · A5 Notepad Refill"), names.index("Leuchtturm1917 · Hardcover Medium (A5) dotted notebook"))
                self.assertIn("A5 Soft Cover Refill Notebook · Kraft Dot Grid", doc)
                self.assertNotIn("A5 Soft Cover Refill Notebook · White Dot Grid", doc)  # variant gone from the store, Nov 22, 2026
                self.assertIn("A5 Notepad Refill | Dot Grid · White: Dot Grid", doc)

    def expected_signup_label(self, name):
        if name == "hobonichi-restock-tracker/" or name.startswith("hobonichi-"):
            return site.SIGNUP_LABELS["hobonichi"]
        if name == site.AO_SLUG + "/":
            return site.SIGNUP_LABELS["dotgrid"]
        for sec, meta in site.SECTIONS.items():
            slug = meta["slug"]
            if name == slug + "/" or name.startswith(slug + "/"):
                return site.SIGNUP_LABELS.get(sec, site.ONE_LIST_LABEL)  # every live section has its own Kit tag and label
        self.fail("no brand signup label for " + name)

    def test_signup_is_one_list_and_shop_counts_agree(self):
        hobo = site.build_hobo_tracker()
        self.assertIn("<h1>Hobonichi 2027 restock tracker</h1>", hobo)
        self.assertNotIn("Know the moment your planner is back", hobo)
        self.assertIn("Hobonichi 2027 restock tracker", hobo)
        action = site.SIGNUP_ACTION
        for name, doc in self.docs:
            if "signup-strip" not in doc:
                continue
            expected = self.expected_signup_label(name)
            labels = [html.unescape(x) for x in re.findall(r'class="strip-label"[^>]*>(.*?)</label>', doc)]
            self.assertEqual(labels, [expected], name)
            for label in labels:
                self.assertNotIn("next time", label)
                self.assertNotRegex(label, r"\bis back\b")
            kickers = re.findall(r'class="strip-kicker">(.*?)</p>', doc)
            self.assertEqual(kickers, [site.TAGLINE], name)
            notes = re.findall(r'class="strip-note">(.*?)</p>', doc)
            self.assertEqual(len(notes), 1, name)
            for note in notes:
                self.assertIn(site.LIST_LINE, html.unescape(note), name)
                self.assertIn("Emails are sent via", note, name)
                self.assertIn("Kit", note, name)
                self.assertNotIn("Buttondown", note, name)
                self.assertNotIn("Privacy", note, name)
                self.assertNotIn("multiple emails a day", note, name)
                self.assertNotRegex(note, r"\d+ emails a day")
            agrees = re.findall(r'class="strip-agree">(.*?)</p>', doc)
            self.assertEqual(len(agrees), len(notes), name)
            for agree in agrees:
                self.assertIn("By signing up, you agree to our", agree)
                self.assertIn('href="/terms/"', agree)
                self.assertIn('href="/privacy/"', agree)
                self.assertIn("Privacy notice", agree)
            forms = re.findall(
                r'<form class="signup-form kit-signup-form" action="([^"]+)" method="post" data-turnstile="1">(.*?)</form>',
                doc, flags=re.S)
            self.assertEqual(len(forms), 1, name)
            for href, body in forms:
                self.assertEqual(href, action, name)
                self.assertIn('type="email" name="email_address"', body, name)
                self.assertEqual(sorted(re.findall(r'name="tags\[\]" value="(\d+)"', body)),
                                 sorted(t[1] for t in site.KIT_TAGS), name)
                self.assertNotIn('name="embed"', body, name)
            self.assertIn('id="alerts"', doc, name)
            self.assertNotIn('id="alerts-bottom"', doc, name)
            self.assertIn('id="email-top"', doc, name)
            self.assertNotIn('id="email-bottom"', doc, name)
        for g in site.GROUPS:
            ls = site.group_listings(g)
            tracked, checked, _ = site.shop_sets(ls)
            name, doc = site.build_group(g)
            self.assertIn(f"{site.nshops(len(tracked))} ·", doc.split("<h1>")[0], name)
            self.assertIn(site.shops_checked_phrase(tracked, checked), doc, name)
            gone = sum(bool(l.get("gone_confirmed")) for l in ls)
            if gone:
                self.assertIn(site.unavailable_count(gone), doc)
            unk = sum(1 for l in ls if l["status"] == "unknown" and not l.get("gone_confirmed"))
            self.assertIn(f'<div class="unk"><b>{unk}</b><span>couldn\'t check this run</span></div>', doc, name)
        for d in site.DESIGNS:
            ls = site.design_listings(d)
            if not ls:
                continue
            tracked, checked, _ = site.shop_sets(ls)
            doc = next(doc for n, doc in self.docs if n == site.design_fname(d))
            self.assertIn(f"{site.nshops(len(tracked))} ·", doc.split("<h1>")[0], d["slug"])
            self.assertIn(site.shops_checked_phrase(tracked, checked), doc, d["slug"])
            gone = sum(bool(l.get("gone_confirmed")) for l in ls)
            if gone:
                self.assertIn(site.unavailable_count(gone), doc)
            unk = sum(1 for l in ls if l["status"] == "unknown" and not l.get("gone_confirmed"))
            self.assertIn(f'<div class="unk"><b>{unk}</b><span>couldn\'t check this run</span></div>', doc, d["slug"])

    def test_every_tracker_uses_the_same_section_order(self):
        markers = [
            ("hero", r'<section class="hero'),
            ("signup", r'class="signup-strip'),
            ("stats", r'class="stats five"'),
            ("recent", r"<h2>Recent restocks</h2>"),
            ("list", r'id="tracker"'),
            ("good", r"<h2>Good to know</h2>"),
            ("more", r'<p class="eyebrow">More restock pages</p>'),
        ]
        expected = [key for key, _pat in markers]
        pages = [("hobonichi-restock-tracker/", site.build_hobo_tracker())]
        oe = None
        for g in site.GROUPS:
            pages.append(site.build_group(g, oe))
        sequences = {}
        for name, doc in pages:
            body = doc.split("<footer", 1)[0]
            found = []
            for key, pat in markers:
                match = re.search(pat, body)
                self.assertIsNotNone(match, name + " missing " + key)
                found.append((match.start(), key))
            found.sort()
            sequences[name] = [key for _pos, key in found]
            self.assertEqual(sequences[name], expected, name)
            self.assertNotIn("m-lead", body, name)
            self.assertEqual(body.count('class="stats five"'), 1, name)
            self.assertIn(">in stock<", body, name)
            self.assertIn(">preorder<", body, name)
            self.assertIn(">sold out<", body, name)
            self.assertIn(">not yet on sale<", body, name)
            self.assertIn(">couldn't check this run<", body, name)
            if "design-fold" in body:
                self.assertLess(body.index("<h2>Recent restocks</h2>"), body.index("design-fold"), name)
                self.assertLess(body.index('class="filters'), body.index("design-fold"), name)  # design links sit below the filter bar
                self.assertNotIn('class="design-fold" open', body, name)
        self.assertEqual(len(sequences), 1 + len(site.GROUPS))

    def test_sold_out_note_is_inside_the_product_group(self):
        # Fixtures check exact ownership. Live snapshots can legitimately have no sold-out products.
        note_re = re.compile(
            r"Sold out at every shop we track \(\d+ shops\)\.|Sold out at the only shop we track\.")

        class NoteContainmentParser(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.stack = []
                self.groups = []
                self.note_groups = []

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                classes = (attrs.get("class") or "").split()
                group = None
                if tag in ("section", "article") and ("group-sec" in classes or "compare" in classes):
                    group = attrs.get("id") or ""
                    self.groups.append(group)
                self.stack.append((tag, group))

            def handle_endtag(self, tag):
                for index in range(len(self.stack) - 1, -1, -1):
                    if self.stack[index][0] == tag:
                        del self.stack[index:]
                        break

            def handle_data(self, data):
                for _ in note_re.finditer(data):
                    group = next((gid for _, gid in reversed(self.stack) if gid is not None), None)
                    self.note_groups.append(group)

        def notes_sit_in_product_groups(doc, slug):
            parser = NoteContainmentParser()
            parser.feed(doc)
            parser.close()
            self.assertNotIn(None, parser.note_groups, slug)
            return parser

        # Exercise both page builders with the same two products. Only the
        # English book is sold out, regardless of the current stock snapshot.
        def book(language, status):
            cid = "original-a6-" + language
            return {"canonical": cid, "label": cid, "status": status, "type": "Book",
                    "store_id": "fixture", "store": "Fixture", "section": "hobonichi",
                    "url": "https://example.test/" + cid, "checked_at": "2026-12-01T12:00:00+00:00"}

        books = [book("en", "sold_out"), book("jp", "in_stock")]
        group = next(g for g in site.GROUPS if g["slug"] == "hobonichi-techo-2027-original-a6")
        with mock.patch.dict(site.stock, products=books), mock.patch.object(site, "LINK_ROWS", []):
            _, group_page = site.build_group(group)
            tracker_page = site.build_hobo_tracker()
        for name, page in (("group", group_page), ("tracker", tracker_page)):
            with self.subTest(page=name):
                parsed = notes_sit_in_product_groups(page, name)
                self.assertIn("original-a6-en", parsed.groups)
                self.assertIn("original-a6-jp", parsed.groups)
                self.assertEqual(parsed.note_groups, ["original-a6-en"])

        with self.assertRaises(AssertionError):
            notes_sit_in_product_groups(
                group_page + '<p>Sold out at the only shop we track.</p>', "note-outside")

        for g in site.GROUPS:
            _name, built = site.build_group(g, None)
            notes_sit_in_product_groups(built, g["slug"])

        hobo = site.build_hobo_tracker()
        notes_sit_in_product_groups(hobo, "hobonichi-restock-tracker/")
        self.assertEqual(
            site.sold_everywhere_html([
                {"status": "sold_out", "store_id": "a"},
                {"status": "sold_out", "store_id": "b"},
            ]),
            '<p class="muted small">Sold out at every shop we track (2 shops).</p>')
        self.assertEqual(
            site.sold_everywhere_html([{"status": "sold_out", "store_id": "a"}]),
            '<p class="muted small">Sold out at the only shop we track.</p>')
        self.assertEqual(site.sold_everywhere_html([
            {"status": "sold_out", "store_id": "a"},
            {"status": "unknown", "store_id": "b"},
        ]), "")
        self.assertEqual(site.sold_everywhere_html([{"status": "coming_soon", "store_id": "a"}]), "")
        card = site.compare_product([
            {"st": "sold_out", "sid": "a", "s": "Alpha", "gn": "Camel", "g": "tn-regular-camel",
             "p": "Camel", "t": "Notebook", "u": "https://example.test/a", "rg": "", "title": ""},
            {"st": "sold_out", "sid": "b", "s": "Beta", "gn": "Camel", "g": "tn-regular-camel",
             "p": "Camel", "t": "Notebook", "u": "https://example.test/b", "rg": "", "title": ""},
        ])
        self.assertIn("Sold out at every shop we track (2 shops).", card)
        self.assertNotIn("amazon.com", card)
        self.assertNotIn("View on Amazon", card)
        self.assertEqual(card.count("Sold out at every shop we track (2 shops)."), 1)
        one = site.compare_product([{
            "st": "sold_out", "sid": "a", "s": "Alpha", "gn": "Camel", "g": "tn-regular-camel",
            "p": "Camel", "t": "Notebook", "u": "https://example.test/a", "rg": "", "title": "",
        }])
        self.assertIn("Sold out at the only shop we track.", one)
        mixed = site.compare_product([
            {"st": "in_stock", "sid": "a", "s": "Alpha", "gn": "Camel", "g": "tn-regular-camel",
             "p": "Camel", "t": "Notebook", "u": "https://example.test/a", "rg": "", "title": ""},
            {"st": "sold_out", "sid": "b", "s": "Beta", "gn": "Camel", "g": "tn-regular-camel",
             "p": "Camel", "t": "Notebook", "u": "https://example.test/b", "rg": "", "title": ""},
        ])
        self.assertNotIn("Sold out at every shop we track", mixed)
        self.assertNotIn("Sold out at the only shop we track", mixed)
        self.assertNotIn('id="sold-out-everywhere"', hobo)
        self.assertNotIn("Restock pages by product", hobo)
        self.assertNotIn("<h2>Sold out at every shop we track</h2>", hobo)
        fold_at = hobo.index('id="by-product"')
        fold = hobo[fold_at:hobo.index("</details>", fold_at)]
        self.assertIn("<summary>Design pages (", fold)
        self.assertNotIn(" open", fold[:fold.index(">")])
        more_at = hobo.index("More restock pages")
        self.assertLess(hobo.index("<h2>Good to know</h2>"), more_at)
        for g in site.GROUPS:
            if site.g_sec(g) != "hobonichi":
                continue
            self.assertIn(f'href="/{g["slug"]}/"', hobo[more_at:])
            for d in site.designs_of(g["slug"]):
                self.assertIn(f'href="/{site.design_fname(d)}"', fold)
        self.assertNotIn("excelsior88-20", hobo)
        self.assertNotIn("View on Amazon", hobo)
        self.assertNotIn("affiliate link", hobo.lower())
        self.assertIn('href="/sold-out-everywhere/"', site.build_index())
        js = (ROOT / "site/assets/app.js").read_text()
        self.assertIn('location.hash === "#sold-out-everywhere"', js)
        self.assertIn('location.replace("/sold-out-everywhere/"', js)
        self.assertIn("Sold out at every shop we track (${n} shops).", js)
        self.assertIn("Sold out at the only shop we track.", js)

    def test_good_to_know_is_the_same_three_questions_plus_one_note(self):
        shared = [q for q, _a in site.TRACKER_FAQ]
        removed = (
            "How often do you check the shops?",
            "Which shops do you check?",
            "What do you track?",
            "Do you sell planners?",
            "How do restock alerts work?",
        )
        pages = [("hobonichi-restock-tracker/", site.build_hobo_tracker())]
        oe = None
        for g in site.GROUPS:
            pages.append(site.build_group(g, oe))
        extra_everyday = [q for q, _html, _plain in site.everyday_stock_faq()]
        for name, doc in pages:
            questions = re.findall(r'<details class="faq-item"><summary>(.*?)</summary>', doc)
            if name.startswith("everyday-notebooks"):
                # Dec 16 AEO: live stock questions sit first, then the shared three, then the tracker note.
                self.assertEqual(questions[:len(extra_everyday)], [site.E(q) for q in extra_everyday], name)
                self.assertEqual(
                    questions[len(extra_everyday):len(extra_everyday) + 3],
                    [site.E(q) for q in shared],
                    name,
                )
                self.assertEqual(len(questions), 4 + len(extra_everyday), name)
            else:
                self.assertEqual(questions[:3], [site.E(q) for q in shared], name)
                self.assertEqual(len(questions), 4, name)
            self.assertNotIn('faq-item" open', doc, name)
            self.assertNotIn("<ul>\n        <li>Statuses are exactly", doc, name)
            for q in removed:
                self.assertNotIn(q, doc, name)
            start = doc.rfind("<script", 0, doc.index('"@type": "FAQPage"'))
            end = doc.index("</script>", start)
            schema = json.loads(html.unescape(doc[start:end].split(">", 1)[1].replace("<\\/", "</")))
            self.assertEqual([q["name"] for q in schema["mainEntity"]], [html.unescape(x) for x in questions], name)
        hobo = site.build_hobo_tracker()
        self.assertIn("Hobonichi 2027 launch", hobo)
        dot = next(doc for n, doc in pages if n.startswith("dot-grid-journal-restock-tracker"))
        self.assertIn("best dot grid journals compared", dot)
        self.assertIn("sells out on its own", dot)
        self.assertFalse(any("travelers-company" in n or "midori-md" in n for n, _doc in pages))
        home = site.build_index()
        home_q = re.findall(r'<section class="card faq" id="good-to-know">.*?</section>', home, re.S)[0]
        home_names = re.findall(r"<summary>(.*?)</summary>", home_q)
        self.assertEqual([html.unescape(q) for q in home_names], list(site.HUB_FAQ))
        self.assertEqual(len(home_names), 7)  # Nov 23: + "Can I use alerts for reselling?"
        self.assertNotIn('What does "Couldn&#x27;t check" mean?', home_q)
        self.assertNotIn('What does "Not yet on sale" mean?', home_q)
        status_q = site.TRACKER_FAQ[1][0]
        home_answer = re.search(
            rf"<summary>{re.escape(site.E(status_q))}</summary><p>(.*?)</p>", home).group(1)
        self.assertIn("That's different from sold out.", html.unescape(home_answer))
        self.assertIn("shop's site didn't respond", html.unescape(home_answer))
        self.assertIn("instead of guessing", html.unescape(home_answer))
        self.assertIn(site.TRACKER_FAQ[1][1].split(".")[0], html.unescape(home_answer))
        home_start = home.rfind("<script", 0, home.index('"@type": "FAQPage"'))
        home_end = home.index("</script>", home_start)
        home_schema = json.loads(html.unescape(home[home_start:home_end].split(">", 1)[1].replace("<\\/", "</")))
        self.assertEqual([q["name"] for q in home_schema["mainEntity"]], list(site.HUB_FAQ))
        self.assertEqual(home_schema["mainEntity"][2]["acceptedAnswer"]["text"], html.unescape(home_answer))
        self.assertNotIn('faq-item" open', home_q)
        self.assertIn('href="/#good-to-know">FAQ</a>', home)
        faq_page = site.redirect_page("#good-to-know")
        self.assertIn("https://stationerydropwatch.com/#good-to-know", faq_page)
        js = (ROOT / "site/assets/app.js").read_text()
        self.assertIn('location.replace("/#good-to-know"', js)
        self.assertNotIn('faq: "faq"', js)

    def test_product_groups_start_collapsed(self):
        for name, doc in self.docs:
            if name == "hobonichi-restock-tracker/":
                blocks = re.findall(r"<details class=\"fam-block\"[^>]*>", doc)
                self.assertGreaterEqual(len(blocks), 2, name)
                self.assertTrue(all(" open" not in tag for tag in blocks), blocks[:2])
                self.assertIn('class="fam-name"', doc)
                self.assertIn("listings in stock", doc)
                continue
            sections = re.findall(r'<section class="group-sec"', doc)
            folds = re.findall(r'<details class="card group-fold">', doc)
            if sections:
                self.assertEqual(len(folds), len(sections), name)
                self.assertNotIn('group-fold" open', doc, name)
                self.assertNotIn('<section class="card group-sec"', doc, name)
            else:
                self.assertEqual(folds, [], name)

    def test_long_guide_lists_start_collapsed(self):
        _name, where = site.build_where_to_buy()
        slugs = [g["slug"] for g in site.GROUPS if site.g_sec(g) == "hobonichi" and site.group_listings(g)]
        folds = re.findall(r'<details class="card group-fold" id="([^"]+)">', where)
        self.assertEqual(folds, slugs)
        self.assertNotIn('group-fold" open', where)
        self.assertLess(where.index('id="quick"'), where.index("group-fold"))
        self.assertLess(where.index("<h1>"), where.index("group-fold"))
        src = where.index("<h2>Sources</h2>")
        self.assertNotIn("<details", where[src:where.index("</ol>", src)])
        self.assertIn('id="tips"', where)
        vs = site.build_vs()[1]
        article = vs[vs.index("<h2>How do the Original, Cousin and Weeks compare?</h2>"):vs.index("<h2>Sources</h2>")]
        self.assertNotIn("group-fold", article)
        self.assertNotIn("group-fold", vs)
        self.assertIn("<h2>Sources</h2>", vs)
        guides = site.build_guides_index()[1]
        self.assertNotIn("group-fold", guides)
        self.assertIn("<h3>Hobonichi</h3>", guides)
        dot = site.build_dotgrid_guide()[1]
        self.assertNotIn("group-fold", dot)
        cal = site.build_hobonichi()
        self.assertNotIn("group-fold", cal)

    def test_guide_drawings_match_the_page_copy(self):
        vs = site.build_vs()[1]
        self.assertNotIn("guide-figure", vs)
        self.assertNotIn("techo-cousin-weeks-format-guide", vs)
        self.assertEqual(vs.count('class="fmt-icon"'), 3)
        self.assertIn('aria-hidden="true"', vs)
        # Same scale as the source drawing: A5 is the largest page, Weeks is taller than it is wide.
        self.assertIn('viewBox="0 0 99 142"', vs)
        self.assertIn('viewBox="0 0 142 204"', vs)
        self.assertIn('viewBox="0 0 88 182"', vs)

    def test_angela_line_is_unchanged(self):
        thanks = "Thank you to our follower Angela for suggesting we track these restocks."
        hits = [name for name, doc in self.docs if thanks in doc]
        self.assertCountEqual(hits, [
            "hobonichi-techo-2027-covers/nothing-to-hide-green/",
            "hobonichi-techo-2027-covers/nothing-to-hide-pink/",
            "hobonichi-weeks-2027/nothing-to-hide-yellow/",
        ])

    def test_built_site_internal_links_resolve(self):
        missing = []
        site_dir = ROOT / "site"
        for path in site_dir.rglob("*.html"):
            text = path.read_text()
            for href in re.findall(r'\b(?:href|src)="(/[^"]*)"', text):
                bare = href.split("#", 1)[0].split("?", 1)[0]
                if not bare or bare.startswith("//") or bare.startswith("/api/"):
                    continue
                rel = bare.lstrip("/")
                if rel.endswith("/"):
                    target = site_dir / rel / "index.html"
                elif rel == "":
                    target = site_dir / "index.html"
                else:
                    target = site_dir / rel
                    if not target.exists() and not rel.endswith(".html"):
                        target = site_dir / (rel + ".html")
                if not target.exists():
                    missing.append(f"{path.relative_to(site_dir)} -> {href}")
        self.assertEqual(missing, [])


class PageFilterBrowserTests(unittest.TestCase):
    def setUp(self):
        chrome = page_filter_browser_chrome()
        modules = page_filter_browser_modules()
        if not page_filter_browser_ready(chrome, modules):
            if page_filter_browser_required():
                self.fail(PAGE_FILTER_BROWSER_MISSING + " (required for the shop filter browser test)")
            self.skipTest(PAGE_FILTER_BROWSER_MISSING)
        self.browser_env = dict(os.environ, CHROME=chrome, NODE_PATH=modules)

    def test_homepage_search_and_tracker_navigation(self):
        run = subprocess.run(["node", str(ROOT / "tests/search_navigation_browser.mjs")],
                             cwd=ROOT, env=self.browser_env, capture_output=True, text=True, timeout=90)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_chrome_filters_search_reset_and_back(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        (out / "assets").mkdir(parents=True)
        shutil.copy(ROOT / "site/assets/app.js", out / "assets/app.js")
        shutil.copy(ROOT / "site/assets/local-time.js", out / "assets/local-time.js")
        shutil.copy(ROOT / "site/assets/style.css", out / "assets/style.css")
        # Use the real template with a seventh available shop, two sold-out rows and one direct link.
        def listing(sid, status):
            return dict(store_id=sid, store=sid.title(), status=status, label="Notebook",
                        type="Book", url=f"https://example.test/{sid}")
        stock = [listing(f"shop{i}", "in_stock") for i in range(7)]
        stock.extend([listing("atlas", "sold_out"), listing("other", "sold_out")])
        links = [listing("paper", "link_only")]
        (out / "folds.html").write_text(f"""<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="/assets/style.css">
<section id="stock" class="card group-sec">
{site.list_filter(stock + links, "Shop", sort_products=False)}
{site.collapsed_status_table(stock, links)}
<p class="card-empty" hidden>Nothing on this page matches those filters.</p></section>
<script src="/assets/app.js"></script>""")
        (out / "list.html").write_text("""<!doctype html><html lang="en"><head><meta charset="utf-8"></head><body>
<main id="content"><section class="card group-sec" id="stock">
<form class="filters page-filter" role="search" onsubmit="return false">
<label>Store<select data-filter="store"><option value="">All stores</option><option value="atlas">Atlas</option><option value="yoseka">Yoseka</option></select></label>
<label>Based in<select data-filter="country"><option value="">All countries</option><option value="US">United States</option><option value="CA">Canada</option></select></label>
<label>Status<select data-filter="status"><option value="">Any status</option><option value="in_stock">In stock</option><option value="sold_out">Sold out</option></select></label>
<label class="grow">Search<input data-filter="q" type="search"></label>
<button type="button" data-filter="reset">Reset</button></form>
<button type="button" data-group-toggle hidden>Expand all</button>
<table><tbody>
<tr data-store="atlas" data-status="in_stock" data-country="US"><td>Atlas Sage dotted</td></tr>
<tr data-store="yoseka" data-status="sold_out" data-country="US"><td>Yoseka Black</td></tr>
<tr data-store="paper" data-status="in_stock" data-country="CA"><td>Paper Mouse Navy</td></tr>
</tbody></table>
<p class="card-empty" hidden>Nothing on this page matches those filters.</p>
</section></main>
<script src="/assets/local-time.js"></script><script src="/assets/app.js"></script>
</body></html>""")
        (out / "tracker.html").write_text("""<!doctype html><html lang="en"><head><meta charset="utf-8"></head><body>
<form onsubmit="return false">
<select id="f-product"><option value="">All products</option><option value="sage">Sage</option></select>
<select id="f-type"><option value="">All types</option><option value="Cover">Cover</option></select>
<select id="f-store"><option value="">All stores</option><option value="atlas">Atlas</option></select>
<select id="f-country"><option value="">All countries</option><option value="US">United States</option><option value="CA">Canada</option></select>
<select id="f-status"><option value="">Any status</option><option value="in_stock">In stock</option><option value="sold_out">Sold out</option></select>
<input id="f-instock" type="checkbox"><div id="filter-chips" hidden></div>
<input id="f-q" type="search"><button type="button" id="f-reset">Reset</button></form>
<p id="count"></p><table><tbody id="rows"></tbody></table><button id="more" hidden></button>
<script id="stock-data" type="application/json">[{"g":"sage","p":"Sage","gn":"Sage","c":"sage","t":"Cover","s":"Atlas","sid":"atlas","rg":"US","st":"in_stock","u":"https://example.test/sage","title":"Sage dotted","az":"","azl":""},{"g":"black","p":"Black","gn":"Black","c":"black","t":"Cover","s":"Yoseka","sid":"yoseka","rg":"CA","st":"sold_out","u":"https://example.test/black","title":"Black","az":"","azl":""}]</script>
<script src="/assets/local-time.js"></script><script src="/assets/app.js"></script>
</body></html>""")
        (out / "fam.html").write_text("""<!doctype html><html lang="en"><head><meta charset="utf-8"></head><body>
<form onsubmit="return false">
<select id="f-product"><option value="">All products</option></select>
<select id="f-type"><option value="">All types</option><option value="Book">Book</option></select>
<select id="f-store"><option value="">All stores</option></select>
<select id="f-country"><option value="">All countries</option><option value="US">United States</option><option value="CA">Canada</option></select>
<select id="f-status"><option value="">Any status</option><option value="in_stock">In stock</option></select>
<input id="f-q" type="search"><button type="button" id="f-reset">Reset</button></form>
<p id="count"></p><div class="group-toolbar"><button type="button" class="group-toggle" data-group-toggle hidden>Expand all</button></div><div id="rows"></div><button id="more" hidden></button>
<script id="stock-data" type="application/json">[{"g":"a6-en","p":"English","gn":"English book","c":"original-a6-en","t":"Book","s":"Atlas","sid":"atlas","rg":"US","st":"in_stock","u":"https://example.test/a","title":"","az":"","azl":"","fam":"original-a6","famn":"Original A6","fo":0},{"g":"weeks","p":"Weeks","gn":"Weeks book","c":"weeks-en","t":"Book","s":"Yoseka","sid":"yoseka","rg":"CA","st":"sold_out","u":"https://example.test/w","title":"","az":"","azl":"","fam":"weeks","famn":"Weeks","fo":1}]</script>
<script src="/assets/local-time.js"></script><script src="/assets/app.js"></script>
</body></html>""")
        env = self.browser_env.copy()
        env["FIXTURE_ORIGIN"] = "http://127.0.0.1:8794"
        server = subprocess.Popen([sys.executable, "-m", "http.server", "8794", "--bind", "127.0.0.1"],
                                  cwd=out, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(20):
            try:
                urllib.request.urlopen("http://127.0.0.1:8794/list.html", timeout=1).read()
                break
            except Exception:
                time.sleep(0.1)
        try:
            run = subprocess.run(["node", str(ROOT / "tests/page_filter_browser.mjs")],
                                 cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
        finally:
            server.kill()
            server.wait(timeout=5)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("browser page filters ok", run.stdout)
        sys.stdout.write(run.stdout)
        if run.stderr:
            sys.stdout.write(run.stderr)
        sys.stdout.flush()


class PageFilterBrowserDependencyTests(unittest.TestCase):
    missing_env = {
        "CHROME": "/no/such/sdw-page-filter-chrome",
        "NODE_PATH": "/no/such/sdw-page-filter-modules",
    }

    def _run_browser_test(self, extra_env):
        env = dict(self.missing_env)
        env.update(extra_env)
        with mock.patch.dict(os.environ, env, clear=False):
            if PAGE_FILTER_BROWSER_REQUIRED not in extra_env:
                os.environ.pop(PAGE_FILTER_BROWSER_REQUIRED, None)
            case = PageFilterBrowserTests("test_chrome_filters_search_reset_and_back")
            result = unittest.TestResult()
            case.run(result)
        return result

    def test_missing_browser_deps_skip_when_not_required(self):
        result = self._run_browser_test({})
        self.assertEqual(len(result.skipped), 1)
        self.assertEqual(result.failures, [])
        self.assertEqual(result.errors, [])
        self.assertIn(PAGE_FILTER_BROWSER_MISSING, result.skipped[0][1])

    def test_missing_browser_deps_fail_when_required(self):
        result = self._run_browser_test({PAGE_FILTER_BROWSER_REQUIRED: "1"})
        self.assertEqual(result.skipped, [])
        self.assertEqual(result.errors, [])
        self.assertEqual(len(result.failures), 1)
        self.assertIn(PAGE_FILTER_BROWSER_MISSING, result.failures[0][1])
        self.assertIn("required for the shop filter browser test", result.failures[0][1])

    def test_regression_workflow_requires_the_shop_filter_browser(self):
        tests = (ROOT / ".github/workflows/tests.yml").read_text()
        checker = (ROOT / ".github/workflows/check-and-deploy.yml").read_text()
        self.assertIn('SDW_REQUIRE_PAGE_FILTER_BROWSER: "1"', tests)
        self.assertIn("puppeteer-core@26.3.0", tests)
        self.assertIn("python -m pytest tests -q", tests)
        self.assertIn("Shop filter browser regression", tests)
        self.assertIn("--capture=no", tests)
        self.assertNotIn("SDW_REQUIRE_PAGE_FILTER_BROWSER", checker)
        self.assertNotIn("puppeteer-core", checker)
        self.assertNotIn("qa-browser", checker)
