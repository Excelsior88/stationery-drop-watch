"""Visitor-local labels rewrite marked instants only. The stored ISO time and the Eastern Time fallback stay."""
import datetime as dt
import html
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402


def freeze_now(when):
    """Pin datetime.now so fmt_et() year handling can be checked on any calendar day."""
    class FrozenDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return when.replace(tzinfo=None)
            return when.astimezone(tz)
    return mock.patch.object(site.dt, "datetime", FrozenDateTime)


class TimeTagTests(unittest.TestCase):
    def test_fmt_et_omits_the_year_in_the_same_year_and_adds_it_later(self):
        iso = "2026-11-08T08:14:52+00:00"
        with freeze_now(dt.datetime(2026, 12, 29, 12, 0, tzinfo=site.ET)):
            self.assertEqual(site.fmt_et(iso), "Nov 8, 3:14 AM ET")
        with freeze_now(dt.datetime(2027, 1, 1, 0, 30, tzinfo=site.ET)):
            self.assertEqual(site.fmt_et(iso), "Nov 8, 2026, 3:14 AM ET")
        with freeze_now(dt.datetime(2027, 6, 15, 12, 0, tzinfo=site.ET)):
            self.assertEqual(site.fmt_et(iso), "Nov 8, 2026, 3:14 AM ET")
            self.assertEqual(site.fmt_et("2027-06-15T16:00:00+00:00"), "Jun 15, 12:00 PM ET")

    def test_fallback_is_eastern_and_keeps_the_stored_instant(self):
        iso = "2026-11-08T08:14:52+00:00"
        tag = site.time_tag(iso)
        self.assertIn('class="time-instant"', tag)
        self.assertIn(f'datetime="{iso}"', tag)
        self.assertIn("ET", html.unescape(tag))
        self.assertNotIn("your local", tag.lower())
        self.assertNotIn("GMT", tag)

    def test_homepage_marks_the_last_check_and_explains_the_fallback(self):
        doc = site.build_index()
        self.assertTrue('class="time-instant"' in doc or 'class="time-elapsed"' in doc)
        self.assertIn('src="/assets/local-time.js', doc)
        self.assertIn("Eastern Time", doc)
        self.assertIn("If it cannot, the Eastern Time label stays", doc)
        self.assertIn("Guide dates and the 2027 calendar dates stay as written", doc)

    def test_calendar_dates_are_not_instants(self):
        doc = site.build_hobonichi()
        self.assertIn("<time>Aug 25, 2026</time>", doc)
        self.assertIn("<time>Aug 31, 2026 · 10 PM ET</time>", doc)
        self.assertIn("<time>Sep 30 – Oct 1, 2026</time>", doc)
        self.assertNotIn('time class="time-instant">Aug 25', doc)
        # The launch line is an editorial fact, not a check timestamp.
        self.assertNotIn('datetime="2026-08-31', doc)

    def test_design_faq_html_can_localize_and_schema_stays_eastern(self):
        design = next(d for d in site.DESIGNS if d["slug"] == "midnight-blue" and d["parent"] == "hobonichi-weeks-2027")
        _fname, doc = site.build_design(design, {})
        self.assertIn('class="time-instant"', doc)
        self.assertIn("ET", html.unescape(doc))
        start = doc.find("FAQPage")
        schema = html.unescape(doc[start:start + 2500])
        self.assertRegex(schema, r"\d{1,2}:\d{2} (AM|PM) ET")
        self.assertNotIn("time-instant", schema)


class RestockNoteTests(unittest.TestCase):
    def test_restock_note_does_not_claim_the_visible_time_is_eastern_after_a_switch(self):
        doc = site.build_index()
        self.assertIn("Times are labeled Eastern Time.", doc)
        self.assertNotIn("It is Eastern Time here", doc)
        self.assertIn('class="time-zone-note"', doc)


class LocalTimeScriptTests(unittest.TestCase):
    def test_node_zones_dst_boundaries_and_bad_timestamps(self):
        script = ROOT / "tests" / "local-time.test.js"
        run = subprocess.run(["node", str(script)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
