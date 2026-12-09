"""Hobonichi's official notice (1101.com, updated Oct 20, 2026): the 2028 lineup goes on sale August 1, 2027,
not September 1. The 2027 calendar keeps its past Sept 1, 2026 launch lines and adds one planned 2028 entry."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAL = (ROOT / "site" / "hobonichi-2027" / "index.html").read_text()


class Hobonichi2028ReleaseDate(unittest.TestCase):
    def test_planned_aug1_entry_cites_official_notice(self):
        self.assertIn('<li><time>Aug 1, 2027</time><div><h3 class="tl">Planned launch: Hobonichi Techo 2028</h3>', CAL)
        self.assertIn("plans to move its sales date from September 1 to August 1", CAL)
        self.assertIn('href="#s-2028-date"', CAL)
        self.assertIn('<li id="s-2028-date"><a href="https://www.1101.com/store/techo/en/information/#JUw3PAxKW2"', CAL)

    def test_no_launch_time_invented(self):
        entry = CAL.split("Planned launch: Hobonichi Techo 2028", 1)[1].split("</li>", 1)[0]
        self.assertNotIn("Japan time", entry)
        self.assertNotIn(" ET", entry)

    def test_past_2027_launch_unchanged(self):
        self.assertIn("September 1, 2026 at 11:00 AM Japan time (August 31, 2026 at 10:00 PM ET / 9:00 PM CT)", CAL)


class JanuaryAprilGuideFaq(unittest.TestCase):
    DOC = (ROOT / "site" / "hobonichi-january-start-vs-april-start" / "index.html").read_text()

    def test_2028_faq_matches_official_notice(self):
        self.assertIn("When will the Hobonichi Techo 2028 go on sale?", self.DOC)
        self.assertIn("plans to move its sales date from September 1 to August 1", self.DOC)
        self.assertIn("The April-start Spring edition stays on February 1.", self.DOC)
        self.assertIn("https://www.1101.com/store/techo/en/information/#JUw3PAxKW2", self.DOC)

    def test_existing_spring_faq_untouched(self):
        self.assertIn("February 1, 2027 at 11:00 AM Japan time on the official Hobonichi Store", self.DOC)


if __name__ == "__main__":
    unittest.main()
