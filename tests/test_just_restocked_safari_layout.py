"""Safari/WebKit Just restocked cards must stay a single nowrap column.

Homepage cards reuse .feed-item / .feed-body, which are row flex containers with
flex-wrap:wrap and children whose flex-basis is 100%. Switching those stacks to
flex-direction:column without resetting wrap and flex-basis makes WebKit lay the
title, store, times, Visit shop, and Earlier restocks out sideways.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = re.sub(
    r"/\*.*?\*/",
    "",
    (ROOT / "site/assets/style.css").read_text(encoding="utf-8"),
    flags=re.S,
)

JUST_CHILD_SELECTORS = (
    ".just-item .feed-body",
    ".just-item .feed-body>a:not(.hub-tag)",
    ".just-item .feed-when",
    ".just-item .feed-checked",
    ".just-item .feed-history",
    ".just-item .just-cat",
    ".just-item .feed-now",
    ".just-item .just-actions",
)


def _rule_bodies(css, selector):
    """Return declaration blocks whose selector list includes `selector`."""
    bodies = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        selectors = [part.strip() for part in match.group(1).split(",")]
        if selector in selectors:
            bodies.append(match.group(2))
    return bodies


def _decls(bodies):
    joined = ";".join(bodies)
    decls = {}
    for part in joined.split(";"):
        if ":" not in part:
            continue
        prop, value = part.split(":", 1)
        decls[prop.strip()] = value.strip()
    return decls


class JustRestockedSafariLayoutTests(unittest.TestCase):
    def test_just_item_stacks_are_nowrap_columns(self):
        item = _decls(_rule_bodies(CSS, ".just-item"))
        body = _decls(_rule_bodies(CSS, ".just-item .feed-body"))
        self.assertEqual(item.get("display"), "flex")
        self.assertEqual(item.get("flex-direction"), "column")
        self.assertEqual(item.get("flex-wrap"), "nowrap")
        self.assertEqual(body.get("display"), "flex")
        self.assertEqual(body.get("flex-direction"), "column")
        self.assertEqual(body.get("flex-wrap"), "nowrap")

    def test_column_children_reset_row_flex_basis(self):
        for selector in JUST_CHILD_SELECTORS:
            decls = _decls(_rule_bodies(CSS, selector))
            self.assertEqual(
                decls.get("flex"),
                "0 0 auto",
                f"{selector} must reset flex so column layout does not treat 100% as height",
            )
            self.assertEqual(decls.get("width"), "100%", selector)
            self.assertEqual(decls.get("max-width"), "100%", selector)
            self.assertEqual(decls.get("min-width"), "0", selector)
            flex_basis = decls.get("flex-basis")
            if flex_basis is not None:
                self.assertNotEqual(flex_basis, "100%", selector)
            self.assertNotIn("1 1 100%", decls.get("flex", ""), selector)

    def test_tracker_row_feed_keeps_wrapping_row_layout(self):
        item = _decls(_rule_bodies(CSS, ".feed-item")[:1])
        body = _decls(_rule_bodies(CSS, ".feed-body")[:1])
        title = _decls(_rule_bodies(CSS, ".feed-body>a:not(.hub-tag)")[:1])
        when = _decls(_rule_bodies(CSS, ".feed-when")[:1])
        history = _decls(_rule_bodies(CSS, ".feed-history")[:1])
        self.assertEqual(item.get("display"), "flex")
        self.assertEqual(item.get("flex-wrap"), "wrap")
        self.assertNotEqual(item.get("flex-direction"), "column")
        self.assertEqual(body.get("flex"), "1 1 200px")
        self.assertEqual(body.get("flex-wrap"), "wrap")
        self.assertNotEqual(body.get("flex-direction"), "column")
        self.assertEqual(title.get("flex"), "1 1 100%")
        self.assertEqual(when.get("flex"), "1 1 100%")
        self.assertEqual(history.get("flex"), "1 1 100%")


if __name__ == "__main__":
    unittest.main()
