"""Hidden Kit mirror tags instant:<tracker> are applied by /api/subscribe for instant signups.

The public form still posts only the six tracker tag ids. Mirror names stay off the HTML.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

MIRROR_SLUGS = ("hobonichi", "dot-grid", "inks", "everyday-notebooks", "field-notes", "tomoe-river-planners")
PUBLIC_TAGS = (
    ("hobonichi", "26280763"),
    ("dot-grid", "26280764"),
    ("inks", "26280765"),
    ("everyday-notebooks", "27283429"),
    ("field-notes", "27299974"),
    ("tomoe-river-planners", "27864106"),
)


class InstantMirrorTagTests(unittest.TestCase):
    def test_public_kit_tags_are_unchanged(self):
        self.assertEqual([(s, i) for s, i, _ in site.KIT_TAGS], list(PUBLIC_TAGS))
        self.assertEqual(site.KIT_CADENCE_TAGS, (("instant-alerts", "27596425"), ("daily-roundup", "27596334")))

    def test_signup_form_does_not_offer_mirror_tags(self):
        doc = site.signup()
        self.assertEqual(len(re.findall(r'name="tags\[\]"', doc)), 6)
        for slug in MIRROR_SLUGS:
            self.assertNotIn(f"instant:{slug}", doc)
            self.assertNotIn(f'id="alerts-tag-instant:{slug}"', doc)
        home = (ROOT / "site/index.html").read_text()
        for slug in MIRROR_SLUGS:
            self.assertNotIn(f"instant:{slug}", home)

    def test_subscribe_allowlist_stays_the_six_public_tracker_ids(self):
        js = (ROOT / "site/functions/api/subscribe.js").read_text()
        allowed = dict(re.findall(r'"(\d+)": "([^"]+)"', re.search(r"const TAGS = \{(.*?)\};", js).group(1)))
        self.assertEqual(allowed, {tid: name for _, tid, name in site.KIT_TAGS})
        slugs = dict(re.findall(r'"(\d+)": "([^"]+)"', re.search(r"const TAG_SLUGS = \{(.*?)\};", js).group(1)))
        self.assertEqual(slugs, {tid: slug for slug, tid in PUBLIC_TAGS})
        prefs = (ROOT / "site/functions/api/email-prefs.js").read_text()
        shared = (ROOT / "site/functions/api/_sdw-tags.js").read_text()
        pref_slugs = dict(re.findall(r'"(\d+)": "([^"]+)"', re.search(r"export const TAG_SLUGS = \{(.*?)\};", shared, re.S).group(1)))
        self.assertEqual(pref_slugs, slugs)
        self.assertIn("listSubscriberTags", prefs)
        self.assertIn("reconcileManagedTags", prefs)
        self.assertIn("`instant:${slug}`", js)
        self.assertIn("`instant:${slug}`", shared)
        self.assertIn('kitRequest(env, "POST", "/tags", { name })', shared)
        # Daily roundup must not take the mirror-tag branch.
        self.assertIn('if (cadence === "instant")', js)
        for slug in MIRROR_SLUGS:
            self.assertNotIn(f'"{slug}": "instant:{slug}"', js)

    def test_injected_mirror_names_are_not_public_allowlist_keys(self):
        js = (ROOT / "site/functions/api/subscribe.js").read_text()
        tags_block = re.search(r"const TAGS = \{(.*?)\};", js).group(1)
        self.assertNotIn("instant:", tags_block)


if __name__ == "__main__":
    unittest.main()
