"""Local raster images get a Cloudflare Images srcset; the original file stays the plain src (Nov 30, 2026)."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402

RASTER = re.compile(r'^/assets/[^"?]+\.(?:jpe?g|png|webp)(?:\?[^"]*)?$', re.I)


def attr(tag, name):
    m = re.search(r'\s' + name + r'="([^"]*)"', tag)
    return m.group(1) if m else None


def built_pages():
    return [p for p in (ROOT / "site").rglob("*.html")]


class CfImagesUnit(unittest.TestCase):
    def test_raster_gets_srcset_and_keeps_src(self):
        out = site.cf_images('<img src="/assets/books/B0HRTLMZ1M.jpg" alt="x" width="846" height="1200">')
        self.assertIn('src="/assets/books/B0HRTLMZ1M.jpg"', out)
        self.assertIn("/cdn-cgi/image/width=320,quality=75,format=auto,fit=scale-down,onerror=redirect/assets/books/B0HRTLMZ1M.jpg 320w", out)
        self.assertIn(" 846w", out)  # largest candidate is the file's own width, never upscaled
        self.assertNotIn(" 960w", out)
        self.assertIn('sizes="(max-width:846px) 100vw, 846px"', out)

    def test_existing_sizes_kept_and_old_srcset_replaced(self):
        out = site.cf_images('<img src="/assets/books/B0HRTLMZ1M.jpg" srcset="/assets/a-300.jpg 300w" sizes="150px" alt="">')
        self.assertIn('sizes="150px"', out)
        self.assertNotIn("a-300.jpg", out)
        self.assertEqual(out.count("srcset="), 1)

    def test_hand_made_breakpoints_kept_and_largest_file_is_source(self):
        out = site.cf_images('<img src="/assets/shop/soft-days-narrow-inserts-900.webp" srcset="/assets/shop/soft-days-narrow-inserts-900.webp 900w, '
                             '/assets/shop/soft-days-narrow-inserts-1800.webp 1800w" sizes="150px" alt="">')
        self.assertIn('src="/assets/shop/soft-days-narrow-inserts-900.webp"', out)
        self.assertIn("onerror=redirect/assets/shop/soft-days-narrow-inserts-1800.webp 900w", out)
        self.assertIn("onerror=redirect/assets/shop/soft-days-narrow-inserts-1800.webp 1800w", out)

    def test_left_alone(self):
        for tag in ('<img src="/assets/brand/logo.svg" alt="">',
                    '<img src="https://example.com/a.jpg" alt="">',
                    '<img src="/assets/badges/saashub_v2_150x50.png" srcset="/assets/badges/saashub_v2_150x50.png 1x, /assets/badges/saashub_v2_300x100.png 2x" alt="">',
                    '<img src="/assets/does-not-exist.jpg" alt="">'):
            self.assertEqual(site.cf_images(tag), tag)

    def test_meta_images_untouched(self):
        doc = '<meta property="og:image" content="https://stationerydropwatch.com/assets/brand/og-image.png">'
        self.assertEqual(site.cf_images(doc), doc)


class CfImagesBuilt(unittest.TestCase):
    def test_every_local_raster_img_has_cf_srcset(self):
        converted = 0
        for page in built_pages():
            for tag in re.findall(r"<img\b[^>]*>", page.read_text()):
                src = attr(tag, "src")
                self.assertNotIn("/cdn-cgi/", src or "", f"{page}: src must stay the original file")
                if not src or not RASTER.match(src):
                    self.assertNotIn("/cdn-cgi/", tag, f"{page}: {tag[:120]}")
                    continue
                srcset = attr(tag, "srcset") or ""
                if re.search(r"\s\d+x\s*(,|$)", srcset):
                    continue  # hand-made 1x/2x badge pairs
                self.assertIn("/cdn-cgi/image/width=", srcset, f"{page}: {tag[:160]}")
                self.assertTrue(attr(tag, "sizes"), f"{page}: {tag[:160]}")
                for url in re.findall(r"(\S+) \d+w", srcset):
                    self.assertTrue(url.startswith("/cdn-cgi/image/width="), f"{page}: {url}")
                    self.assertTrue(RASTER.match(re.sub(r"^/cdn-cgi/image/[^/]+", "", url)), f"{page}: {url}")
                converted += 1
        self.assertGreater(converted, 100)

    def test_social_preview_images_stay_raw(self):
        for page in built_pages():
            for m in re.finditer(r'<meta (?:property|name)="(?:og|twitter):image" content="([^"]*)"', page.read_text()):
                self.assertNotIn("/cdn-cgi/", m.group(1), str(page))


if __name__ == "__main__":
    unittest.main()
