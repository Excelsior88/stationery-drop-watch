"""Signup now posts to Kit's form (10225471) with one tags[] checkbox per tracker."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402


class KitSignup(unittest.TestCase):
    def test_header_alert_scope_and_local_item_controls(self):
        for path in (ROOT / "site").rglob("index.html"):
            doc = path.read_text(encoding="utf-8")
            if 'class="site-nav site-nav-bar"' not in doc:
                continue
            with self.subTest(page=path.parent.name):
                if 'id="alerts"' not in doc:
                    self.assertEqual(doc.count('href="/#alerts">All alerts</a>'), 2)
                    continue
                href = "/#alerts" if path.parent == ROOT / "site" else "#alerts"
                self.assertEqual(doc.count(f'href="{href}">Alerts</a>'), 2)
                has_items = 'data-alert-item="' in doc
                self.assertEqual(site.ITEM_BAR_LINE in doc, has_items)
                self.assertEqual(site.ITEM_HINT in doc, has_items)
                self.assertEqual(site.TRACKER_BAR_LINE in doc, not has_items)
                self.assertEqual(site.TRACKER_HINT in doc, not has_items)
                for url in re.findall(r'class="item-tracker-link" href="(/[^"]+/)"', doc):
                    target = ROOT / "site" / url.strip("/") / "index.html"
                    self.assertIn('data-alert-item="', target.read_text(encoding="utf-8"))

    def test_action_and_tags(self):
        self.assertEqual(site.KIT_SIGNUP_ACTION, "/api/subscribe")
        self.assertEqual([(s, i) for s, i, _ in site.KIT_TAGS],
                         [("hobonichi", "26280763"), ("dot-grid", "26280764"), ("inks", "26280765"),
                          ("everyday-notebooks", "27283429"), ("field-notes", "27299974"),
                          ("tomoe-river-planners", "27864106")])  # everyday-notebooks and field-notes created Dec 12, 2026; tomoe-river-planners Dec 26, 2026

    def test_plain_form_post_no_buttondown(self):
        doc = site.signup()
        self.assertIn('method="post"', doc)
        self.assertIn('name="email_address"', doc)
        self.assertEqual(len(re.findall(r'name="tags\[\]"', doc)), 6)
        self.assertEqual(len(re.findall(r'type="checkbox"[^>]* checked>', doc)), 6)
        self.assertNotIn("buttondown", doc.lower())
        self.assertIn("Dot grid journals", doc)
        self.assertIn("Limited-edition inks", doc)
        self.assertIn("Pick whole trackers, or click Add to watchlist on up to 10 products to get instant alerts for just those items.", doc)
        self.assertIn("What would you like to watch?", doc)
        self.assertIn("How often should we email you?", doc)
        self.assertIn("Manage existing alerts", doc)
        self.assertIn('class="signup-disclosure"', doc)
        self.assertNotIn('data-step="', doc)
        self.assertNotIn("Step 1", doc)
        self.assertNotIn("bullet journal", doc.lower())

    def test_cadence_radios_default_to_instant(self):
        self.assertEqual(site.KIT_CADENCE_TAGS, (("instant-alerts", "27596425"), ("daily-roundup", "27596334")))
        doc = site.signup()
        self.assertIn('name="cadence" value="instant"', doc)
        self.assertIn('id="alerts-cadence-instant" checked>', doc)
        self.assertIn('name="cadence" value="daily" id="alerts-cadence-daily">', doc)
        self.assertIn("Instant alerts", doc)
        self.assertIn("Every restock, right away", doc)
        self.assertIn("Daily roundup", doc)
        self.assertIn("8:30 PM ET", doc)
        self.assertIn("One evening email on days your trackers have restocks", doc)
        self.assertEqual(len(re.findall(r'name="cadence"', doc)), 2)
        self.assertIn('class="strip-cadence-options"', doc)
        self.assertIn('class="strip-fine"', doc)
        css = (ROOT / "site/assets/style.css").read_text()
        self.assertIn(".signup-strip .strip-cadence-options{display:grid;grid-template-columns:repeat(2, minmax(0, 1fr))", css)
        self.assertIn("@media (max-width:420px){\n  .signup-strip .strip-cadence-options{grid-template-columns:1fr", css)
        self.assertNotIn(".signup-strip .strip-radio-desc{display:none}", css)
        js = (ROOT / "site/assets/app.js").read_text()
        self.assertIn('payload.set("cadence"', js)
        src = (ROOT / "site/functions/api/subscribe.js").read_text()
        self.assertIn('"27596425"', src)
        self.assertIn('"27596334"', src)

    def test_signup_precedes_tracker_intro_only_and_ids_stay_unique(self):
        doc = site.build_hobo_tracker()
        self.assertLess(doc.index(site.LISTINGS_JUMP), doc.index('id="alerts"'))
        self.assertLess(doc.index('id="alerts"'), doc.index('class="lede"'))
        self.assertLess(doc.index('id="alerts"'), doc.index('class="stats five"'))
        self.assertLess(doc.index('class="stats five"'), doc.index('id="tracker"'))
        self.assertIn('class="signup-strip signup-bar"', doc)
        self.assertEqual(doc.count('class="signup-form kit-signup-form"'), 1)
        self.assertNotIn('id="alerts-bottom"', doc)
        self.assertNotIn('id="email-bottom"', doc)
        ids = re.findall(r'\sid="([^"]+)"', doc)
        self.assertEqual(len(ids), len(set(ids)))
        design = site.build_design(next(d for d in site.DESIGNS if d["slug"] == "a5-slash-navy"))[1]
        self.assertLess(design.index('class="lede"'), design.index('id="alerts"'))
        self.assertLess(design.index('id="alerts"'), design.index('class="stats five"'))
        ids = re.findall(r'\sid="([^"]+)"', design)
        self.assertEqual(len(ids), len(set(ids)))

    def test_tracker_page_preselects_its_own(self):
        doc = site.signup_for(section="hobonichi")
        self.assertEqual(re.findall(r'value="(\d+)" id="[^"]*"( checked)?', doc),
                         [("26280763", " checked"), ("26280764", ""), ("26280765", ""), ("27283429", ""), ("27299974", ""), ("27864106", "")])

    def test_no_surface_says_inks_are_not_emailed(self):
        for name, doc in [("home", site.build_index()), ("about", site.build_about()),
                          ("privacy", site.build_privacy())]:
            low = doc.lower()
            self.assertNotIn("don't cover inks", low, name)
            self.assertNotIn("emails don't cover", low, name)
            if name == "privacy":
                # Dec 8, 2026: the move to Kit is finished and the old list is deleted, so no Buttondown text remains.
                self.assertNotIn("buttondown", low, name)


class InkPageSignupTests(unittest.TestCase):
    def test_ink_page_has_the_standard_box_with_inks_ticked(self):
        import re
        doc = (ROOT / "site/limited-edition-fountain-pen-ink/index.html").read_text()
        self.assertEqual(doc.count('id="alerts"'), 1)
        self.assertEqual(doc.count('id="alerts-bottom"'), 0)
        self.assertEqual(doc.count('class="signup-form kit-signup-form"'), 1)
        self.assertIn('action="/api/subscribe"', doc)
        ticked = re.findall(r'id="alerts-tag-([a-z-]+)"[^>]*? checked>', doc)
        self.assertEqual(ticked, ["inks"])

    def test_every_tracker_design_and_guide_page_has_a_box_or_alerts_link(self):
        import glob
        skip = ("contact/", "privacy/", "terms/", "transparency/", "for-shops/", "shop/teachers-pay-teachers/",
                "shop/raised-bed-garden-planner/", "shop/dump-first-sort-later/", "shop/5-minute-shutdown/",
                "shop/reading-journal/", "shop/habit-and-mood-tracker-journal/",
                "travelers-company-limited-edition/", "travelers-notebook-regular-vs-passport-vs-card-size/",
                "midori-md-limited-edition/",
                "lamy-special-edition-release-calendar/",
                "reports/")  # hub has no signup; Issue #1 links once to /follow/
        for f in glob.glob(str(ROOT / "site/**/index.html"), recursive=True):
            rel = f.split("/site/", 1)[1]
            if rel.startswith(skip):
                continue
            doc = open(f).read()
            if "http-equiv=\"refresh\"" in doc:
                continue
            self.assertTrue('id="alerts"' in doc or 'href="#alerts"' in doc or 'href="/#alerts"' in doc, rel)




class TurnstileSignupTests(unittest.TestCase):
    def test_box_has_turnstile_honeypot_and_status(self):
        doc = site.signup()
        self.assertIn('class="cf-turnstile"', doc)
        self.assertIn('data-size="flexible"', doc)
        self.assertIn(f'data-sitekey="{site.TURNSTILE_SITEKEY}"', doc)
        self.assertIn('name="website"', doc)  # honeypot
        self.assertIn('class="signup-status"', doc)
        self.assertNotIn("app.kit.com/forms", doc)

    def test_no_secret_in_source(self):
        src = (ROOT / "site/functions/api/subscribe.js").read_text()
        self.assertNotRegex(src, r"0x4[A-Za-z0-9_-]{20,}")
        self.assertIn("env.TURNSTILE_SECRET", src)
        self.assertIn("env.KIT_API_KEY", src)
        self.assertIn('verdict.hostname !== "stationerydropwatch.com"', src)

    def test_privacy_names_turnstile(self):
        doc = (ROOT / "site/privacy/index.html").read_text()
        self.assertIn("Cloudflare Turnstile", doc)
        self.assertIn("/api/subscribe", doc)
        self.assertIn("/api/email-prefs", doc)

    def test_function_behaviour_with_mocked_fetch(self):
        import shutil, subprocess
        if not shutil.which("node"):
            self.skipTest("node not installed")
        r = subprocess.run(["node", str(ROOT / "tests/subscribe_function_test.mjs")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run(["node", str(ROOT / "tests/email_prefs_function_test.mjs")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
