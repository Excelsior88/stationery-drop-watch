"""Date-sensitive guides are checked against guide_dates.json and the calendar."""
import datetime as dt
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_guide_freshness", ROOT / "scripts" / "check_guide_freshness.py")
fresh = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fresh)


class GuideFreshnessTests(unittest.TestCase):
    def test_live_guides_are_current_on_the_recorded_review_days(self):
        findings = fresh.check(dt.date(2026, 12, 20))
        self.assertEqual(findings, [])

    def test_archived_christmas_guide_is_not_flagged_after_christmas(self):
        # From Dec 26, 2026 the guide carries the post-Christmas archive notice, so it is not stale.
        self.assertTrue(fresh.christmas_guide_archived())
        findings = fresh.check(dt.date(2026, 12, 26))
        self.assertFalse(any("Christmas" in line for line in findings), findings)

    def test_unarchived_christmas_guide_is_still_flagged_after_christmas(self):
        from unittest import mock
        with mock.patch.object(fresh, "christmas_guide_archived", lambda: False):
            findings = fresh.check(dt.date(2026, 12, 26))
            self.assertTrue(any("Christmas" in line for line in findings), findings)
            self.assertEqual(fresh.main(["--today", "2026-12-26", "--strict"]), 1)

    def test_script_stays_non_breaking_without_strict(self):
        self.assertEqual(fresh.main(["--today", "2026-12-26"]), 0)
        self.assertEqual(fresh.main(["--today", "2026-12-26", "--strict"]), 0)


if __name__ == "__main__":
    unittest.main()
