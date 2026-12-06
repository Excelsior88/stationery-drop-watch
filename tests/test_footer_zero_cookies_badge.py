"""Footer badges share a 150x63 box: SaaSHub, cookies, Hamtramck."""
import hashlib
import re
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BADGES = ROOT / "site" / "assets" / "badges"

SHA = {
    "saashub_v2_150x50.png": "a85efba2366e8cb6992eb934044c929f712f6bc7cff4eb2d919783aeb00a2d8f",
    "saashub_v2_300x100.png": "e5b17df4053540a62d614d185a794bc89b761895afc204545b72458e513c233b",
    # Zero cookies v2 (Dec 5, 2026): resized to SaaSHub's 150x50 / 300x100, owner-approved.
    "zero-cookies-badge_v2_150x50@1x.png": "ecdda1289fee680b606a9ddf1de6ef66a0f7f43dbee34dbe8e479921e3a78eb9",
    "zero-cookies-badge_v2_300x100@2x.png": "466c2b8d5d2dfe37fc5e0c3c103c3afbacbde97e6d66f7a3c6e6ab0126a147b2",
    # Andrew's own "Designed in Hamtramck, Michigan" FT-D pill, bold version (Dec 5, 2026), padded to SaaSHub's 3:1.
    "sdw-hamtramck_FT-D_compact-pill_150x50@1x_bold.png": "862cb14f97b838859db82a6fae783557eab2a10a41a91a885666f49923ff286f",
    "sdw-hamtramck_FT-D_compact-pill_300x100@2x_bold.png": "914375309b3c8be729f52e59e1759221bddc8a5b7343af9e018955d0b4edaf2e",
}
SIZE = {
    "saashub_v2_150x50.png": (150, 50),
    "saashub_v2_300x100.png": (300, 100),
    "zero-cookies-badge_v2_150x50@1x.png": (150, 50),
    "zero-cookies-badge_v2_300x100@2x.png": (300, 100),
    "sdw-hamtramck_FT-D_compact-pill_150x50@1x_bold.png": (150, 50),
    "sdw-hamtramck_FT-D_compact-pill_300x100@2x_bold.png": (300, 100),
}


def _png_size(path: Path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


class FooterMatchedBadgeTests(unittest.TestCase):
    def test_self_hosted_images_match_source_exports(self):
        for name, sha in SHA.items():
            path = BADGES / name
            self.assertTrue(path.is_file(), name)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), sha, name)
            self.assertEqual(_png_size(path), SIZE[name], name)
        # SaaSHub source is the authentic 300x100 original, never redrawn.
        self.assertEqual(
            hashlib.sha256((BADGES / "saashub_v2_300x100.png").read_bytes()).hexdigest(),
            hashlib.sha256((BADGES / "saashub-approved.png").read_bytes()).hexdigest(),
        )

    def test_footer_order_equal_boxes_links_and_srcset(self):
        src = (ROOT / "scripts" / "build_site.py").read_text()
        css = (ROOT / "site" / "assets" / "style.css").read_text()
        start = src.find('<p class="foot-badge">')
        self.assertGreater(start, 0)
        footer = src[start:src.find("</p>", start)]
        saas = footer.find("saashub_v2_150x50.png")
        zero = footer.find("zero-cookies-badge_v2_150x50@1x.png")
        ham = footer.find("sdw-hamtramck_FT-D_compact-pill_150x50@1x_bold.png")
        self.assertTrue(0 <= saas < zero < ham)

        self.assertIn(
            'href="https://www.saashub.com/stationery-drop-watch?utm_source=badge&utm_campaign=badge&utm_content=stationery-drop-watch&badge_variant=color&badge_kind=approved"',
            footer,
        )
        first_a = footer[footer.find("<a "):footer.find("<img")]
        self.assertIn('target="_blank"', first_a)
        self.assertIn('rel="noopener"', first_a)
        self.assertIn('alt="Stationery Drop Watch on SaaSHub"', footer)
        self.assertIn(
            'srcset="/assets/badges/saashub_v2_150x50.png 1x, /assets/badges/saashub_v2_300x100.png 2x"',
            footer,
        )
        # Never invent a SaaSHub file larger than the authentic 300x100.
        self.assertNotIn("saashub_v2_600", footer)
        self.assertNotIn("saashub_v2_900", footer)

        zero_img = footer.find("<img", footer.find("badge-zero-cookies"))
        zero_a = footer.rfind("<a ", 0, zero_img)
        self.assertIn('href="/privacy/"', footer[zero_a:zero_img])
        self.assertNotIn('target="_blank"', footer[zero_a:zero_img])
        self.assertIn('alt="Zero cookies: this site sets no cookies"', footer)
        self.assertIn(
            'srcset="/assets/badges/zero-cookies-badge_v2_150x50@1x.png 1x, /assets/badges/zero-cookies-badge_v2_300x100@2x.png 2x"',
            footer,
        )

        self.assertIn('alt="Designed in Hamtramck, Michigan"', footer)
        self.assertIn(
            'srcset="/assets/badges/sdw-hamtramck_FT-D_compact-pill_150x50@1x_bold.png 1x, /assets/badges/sdw-hamtramck_FT-D_compact-pill_300x100@2x_bold.png 2x"',
            footer,
        )
        # The old "Made in Hamtramck" badge is gone everywhere in the template.
        self.assertNotIn("made-in-hamtramck", src)
        self.assertNotIn("Made in Hamtramck", src)
        self.assertFalse(list(BADGES.glob("made-in-hamtramck*")))
        # Bold pill only (owner, Dec 5 6:58 PM ET); the non-bold v1 pill files are gone.
        self.assertNotIn("hamtramck-pill_v1", src)
        self.assertFalse(list(BADGES.glob("hamtramck-pill_v1*")))
        # The old 300x126 zero-cookies badge (and its WebP <picture>) is gone; all three badges are 3:1 files.
        self.assertNotIn("zero-cookies-badge_v1", src)
        self.assertFalse(list(BADGES.glob("zero-cookies-badge_v1*")))
        self.assertNotIn("<picture>", footer)
        ham_img = footer.find("<img", footer.find("badge-hamtramck"))
        self.assertNotIn("<a ", footer[footer.find("</a>", zero_img):ham_img])

        for tag in re.findall(r"<img[^>]+>", footer):
            self.assertIn('width="150"', tag)
            self.assertIn('loading="lazy"', tag)
            # HTML width/height match the CSS box (150x63). All three files are 150x50 (3:1);
            # object-fit:contain letterboxes them, and the matching height avoids a 13px lazy-load shift.
            self.assertEqual(int(re.search(r'height="(\d+)"', tag).group(1)), 63, tag)

        self.assertIn(
            ".foot-badge{margin:0;display:flex;flex-wrap:wrap;align-items:center;gap:12px}",
            css,
        )
        self.assertIn(".foot-badge a{display:inline-block;line-height:0;max-width:100%}", css)
        self.assertIn(
            ".foot-badge img{width:150px;height:63px;object-fit:contain;object-position:center;display:block;max-width:100%}",
            css,
        )
