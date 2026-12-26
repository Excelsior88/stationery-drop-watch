"""Prominent per-tracker accents (owner, Dec 26, 2026): visible above the fold, AA fills."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "site/assets/style.css").read_text(encoding="utf-8")
HOME = (ROOT / "site/index.html").read_text(encoding="utf-8")
DOTGRID = (ROOT / "site/dot-grid-journal-restock-tracker/index.html").read_text(encoding="utf-8")
INKS = (ROOT / "site/limited-edition-fountain-pen-ink/index.html").read_text(encoding="utf-8")
CHILD = (ROOT / "site/dot-grid-journal-restock-tracker/leuchtturm1917-hardcover-a5-dotted/index.html").read_text(encoding="utf-8")


def _rel_lum(hex_color):
    hex_color = hex_color.lstrip("#")
    rgb = [int(hex_color[i:i + 2], 16) / 255 for i in (0, 2, 4)]

    def chan(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = map(chan, rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    lighter, darker = sorted((_rel_lum(a), _rel_lum(b)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


class TrackerAccentProminenceTests(unittest.TestCase):
    def test_exact_tracker_accent_tokens_unchanged(self):
        compact = CSS.replace(" ", "")
        for token, color in (
            ("--trk-hobonichi", "#a8452e"),
            ("--trk-dotgrid", "#5f8a6b"),
            ("--trk-inks", "#7a5c8a"),
            ("--trk-fieldnotes", "#8c6239"),
            ("--trk-everyday", "#4e6e8a"),
            ("--trk-tomoe", "#3f7d7a"),
        ):
            self.assertIn(f"{token}:{color}", compact)

    def test_strong_fills_meet_white_text_aa(self):
        compact = CSS.replace(" ", "")
        for token, color in (
            ("body.trk-hobonichi", "#a8452e"),
            ("body.trk-dotgrid", "#456b50"),
            ("body.trk-inks", "#674b77"),
            ("body.trk-fieldnotes", "#75502d"),
            ("body.trk-everyday", "#3e5a73"),
            ("body.trk-tomoe", "#2f6360"),
        ):
            self.assertIn(f"{token}{{--tracker-accent:", compact)
            self.assertIn(f"--tracker-accent-strong:{color}", compact)
            self.assertGreaterEqual(contrast(color, "#ffffff"), 4.5, color)

    def test_hero_bar_wash_and_eyebrow_pill(self):
        self.assertIn("border-top:5px solid var(--tracker-accent)", CSS)
        self.assertIn("color-mix(in srgb, var(--tracker-accent) 9%, var(--card))", CSS)
        self.assertIn("color-mix(in srgb, var(--tracker-accent) 32%, var(--line))", CSS)
        self.assertIn("background:var(--tracker-accent-strong);color:#fff", CSS)
        self.assertIn('body[class*="trk-"] .hero .eyebrow{display:inline-flex', CSS)
        self.assertIn("background:var(--tracker-accent-strong);color:#fff", CSS)
        self.assertIn('body[class*="trk-"] .nav-dropdown.is-current > summary', CSS)
        self.assertIn("border-color:var(--tracker-accent)", CSS)
        self.assertIn("border-radius:12px;padding:.4em .7em", CSS)

    def test_section_heads_and_accordions_use_full_accent(self):
        self.assertIn("border-bottom:3px solid var(--tracker-accent)", CSS)
        self.assertIn("border-left:3px solid var(--tracker-accent)", CSS)
        self.assertNotIn("#tracker > .section-head h2{border-bottom:2px solid color-mix(in srgb, var(--tracker-accent) 55%, var(--line))", CSS)

    def test_stock_badges_stay_on_shared_status_palette(self):
        self.assertIn(".badge.in_stock{color:var(--st-instock);background:var(--st-instock-bg);border-color:var(--st-instock-line)}", CSS)
        self.assertIn(".badge.preorder{color:var(--st-preorder);background:var(--st-preorder-bg);border-color:var(--st-preorder-line)}", CSS)
        self.assertIn(".badge.coming_soon{color:var(--st-coming);background:var(--st-coming-bg);border-color:var(--st-coming-line)}", CSS)
        self.assertIn(".badge.sold_out{color:var(--st-soldout);background:var(--st-soldout-bg);border-color:var(--st-soldout-line)}", CSS)
        self.assertNotIn('body[class*="trk-"] .badge', CSS)

    def test_homepage_and_tracker_body_classes(self):
        self.assertIn("<title>Hobonichi, dot grid and ink restock tracker · Drop Watch</title>", HOME)
        self.assertNotIn('body class="trk-', HOME)
        self.assertIn('<body class="trk-dotgrid">', DOTGRID)
        self.assertIn('<body class="trk-inks">', INKS)
        self.assertIn('<body class="trk-dotgrid">', CHILD)
        self.assertIn('alt="Stationery Drop Watch"', DOTGRID)


if __name__ == "__main__":
    unittest.main()
