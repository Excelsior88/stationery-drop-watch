"""Local raster images get a Cloudflare Images srcset; the original file stays the plain src (Nov 30, 2026).
Follow-up the same day: measured `sizes` hints for /shop figures, tiles, Clip and Made-by-us thumbs, and resized 1x/2x badges."""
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

    def test_density_pair_resized_from_largest_file(self):
        out = site.cf_images('<img src="/assets/tpt/level-up-classroom-quest-kit-300.webp" '
                             'srcset="/assets/tpt/level-up-classroom-quest-kit-300.webp 1x, /assets/tpt/level-up-classroom-quest-kit-600.webp 2x" '
                             'alt="" width="150" height="63">')
        self.assertIn('src="/assets/tpt/level-up-classroom-quest-kit-300.webp"', out)
        self.assertIn("width=150,quality=75,format=auto,fit=scale-down,onerror=redirect/assets/tpt/level-up-classroom-quest-kit-600.webp 1x", out)
        self.assertIn("width=300,quality=75,format=auto,fit=scale-down,onerror=redirect/assets/tpt/level-up-classroom-quest-kit-600.webp 2x", out)
        self.assertIn("width=450,quality=75,format=auto,fit=scale-down,onerror=redirect/assets/tpt/level-up-classroom-quest-kit-600.webp 3x", out)
        self.assertNotIn("sizes=", out)
        saas = site.cf_images('<img src="/assets/badges/saashub_v2_150x50.png" srcset="/assets/badges/saashub_v2_150x50.png 1x, '
                              '/assets/badges/saashub_v2_300x100.png 2x" alt="" width="150" height="63">')
        self.assertNotIn(" 3x", saas)  # the 300px file has no pixels for 3x

    def test_picture_webp_sources_are_resized_too(self):
        out = site.cf_images('<picture><source type="image/webp" srcset="/assets/tpt/level-up-classroom-quest-kit-300.webp 300w, '
                             '/assets/tpt/level-up-classroom-quest-kit-600.webp 600w" sizes="150px">'
                             '<img src="/assets/tpt/level-up-classroom-quest-kit-300.webp" alt="" width="150" height="63"></picture>')
        src = re.search(r"<source\b[^>]*>", out).group(0)
        self.assertIn('type="image/webp"', src)
        self.assertIn('sizes="150px"', src)
        self.assertIn("width=160,quality=75,format=auto,fit=scale-down,onerror=redirect/assets/tpt/level-up-classroom-quest-kit-600.webp 160w", src)
        self.assertIn("level-up-classroom-quest-kit-600.webp 600w", src)
        logo = '<picture><source media="(max-width:340px)" srcset="/assets/brand/icon.svg"><img src="/assets/brand/logo.svg" alt=""></picture>'
        self.assertEqual(site.cf_images(logo), logo)

    def test_inside_spreads_get_hires_widths_quality_85_and_a_versioned_url(self):
        out = site.cf_images('<img src="/assets/shop/inside/B0HWCRKFQS-garden-week-spread-p40-41.jpg" alt="" width="2400" height="1715" sizes="361px">')
        self.assertIn('src="/assets/shop/inside/B0HWCRKFQS-garden-week-spread-p40-41.jpg"', out)
        for w in (480, 800, 1000, 1400, 1800, 2400):
            self.assertIn(f"/cdn-cgi/image/width={w},quality=85,format=auto,fit=scale-down,onerror=redirect/assets/shop/inside/", out)
            self.assertIn(f" {w}w", out)
        self.assertNotIn("quality=75", out)
        self.assertRegex(out, r"\.jpg\?v=[0-9a-f]{10} 2400w")
        plain = site.cf_images('<img src="/assets/books/B0HRTLMZ1M.jpg" alt="" width="846" height="1200">')
        self.assertIn("quality=75", plain)  # other images keep the shared quality

    def test_inside_zoom_links_to_the_versioned_full_size_file(self):
        out = site.inside_zoom("/assets/shop/inside/B0HWCRKFQS-garden-week-spread-p40-41.jpg", "<img>")
        self.assertRegex(out, r'^<a class="inside-zoom" href="/assets/shop/inside/B0HWCRKFQS-garden-week-spread-p40-41\.jpg\?v=[0-9a-f]{10}" target="_blank" rel="noopener"><img></a>$')

    def test_inside_figure_sizes_follow_the_grid(self):
        self.assertEqual(site.inside_sizes("inside-grid spreads", 1), site.INSIDE_FULL_SIZES)
        self.assertEqual(site.inside_sizes("inside-grid samples inserts", 2), site.INSIDE_FULL_SIZES)
        self.assertEqual(site.inside_sizes("inside-grid", 0), site.INSIDE_FULL_SIZES)
        self.assertEqual(site.inside_sizes("inside-grid", 1), site.INSIDE_HALF_SIZES)
        self.assertEqual(site.inside_sizes("inside-grid samples", 1), site.INSIDE_SAMPLE_REST_SIZES)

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
                if re.search(r"\s\d+x\s*(,|$)", srcset):  # 1x/2x footer badge pairs (Nov 30 follow-up)
                    self.assertIn(srcset.count("/cdn-cgi/image/width="), (2, 3), f"{page}: {tag[:160]}")
                    converted += 1
                    continue
                self.assertIn("/cdn-cgi/image/width=", srcset, f"{page}: {tag[:160]}")
                self.assertTrue(attr(tag, "sizes"), f"{page}: {tag[:160]}")
                for url in re.findall(r"(\S+) \d+w", srcset):
                    self.assertTrue(url.startswith("/cdn-cgi/image/width="), f"{page}: {url}")
                    self.assertTrue(RASTER.match(re.sub(r"^/cdn-cgi/image/[^/]+", "", url)), f"{page}: {url}")
                converted += 1
        self.assertGreater(converted, 100)

    def test_measured_sizes_hints_on_shop_home_and_thumbs(self):
        shop = (ROOT / "site/shop/index.html").read_text()
        inside = re.findall(r'<img src="/assets/shop/inside/[^>]*>', shop)
        self.assertGreater(len(inside), 10)
        for tag in inside:
            self.assertIn(attr(tag, "sizes"), (site.INSIDE_FULL_SIZES, site.INSIDE_HALF_SIZES, site.INSIDE_SAMPLE_REST_SIZES), tag[:120])
        tiles = re.findall(r'<div class="collection-grid">(.*?)</div>', shop, re.S)
        self.assertTrue(tiles)
        for tag in re.findall(r"<img\b[^>]*>", "".join(tiles)):
            self.assertEqual(attr(tag, "sizes"), site.COLLECTION_TILE_SIZES)
        home = (ROOT / "site/index.html").read_text()
        self.assertIn('sizes="(max-width:700px) 84px, 67px"', re.search(r'<img class="clip"[^>]*>', home).group(0))
        weeks = (ROOT / "site/hobonichi-weeks-2027/index.html").read_text()
        thumb = re.search(r'class="made-by-us-thumb[^>]*>\s*(<img[^>]*>)', weeks).group(1)
        self.assertEqual(attr(thumb, "sizes"), "(max-width:600px) 160px, 120px")

    def test_see_inside_spreads_are_sharp_and_tap_to_enlarge(self):
        pages = [ROOT / "site/shop/index.html"] + sorted((ROOT / "site/shop").glob("*/index.html"))
        seen = 0
        for page in pages:
            doc = page.read_text()
            for m in re.finditer(r'(<a class="inside-zoom"[^>]*>)?(<img src="(/assets/shop/inside/[^"?]+\.jpg)[^>]*>)', doc):
                link, img, path = m.groups()
                self.assertTrue(link, f"{page}: {path} is not wrapped in a link to the full-size file")
                self.assertRegex(link, r'href="' + re.escape(path) + r'\?v=[0-9a-f]{10}"', f"{page}: {path}")
                self.assertIn('target="_blank"', link)
                self.assertIn('rel="noopener"', link)
                self.assertGreaterEqual(int(attr(img, "width")), 1400, f"{page}: {path} is too small to read")
                self.assertIn("quality=85", attr(img, "srcset"), f"{page}: {path}")
                self.assertIn(" 1400w", attr(img, "srcset"), f"{page}: {path}")
                seen += 1
        self.assertGreater(seen, 20)

    def test_picture_sources_point_at_cloudflare(self):
        for page in built_pages():
            for tag in re.findall(r"<source\b[^>]*>", page.read_text()):
                for url in re.findall(r"(\S+)\s+\d+(?:\.\d+)?[wx]", attr(tag, "srcset") or ""):
                    if RASTER.match(url):
                        self.fail(f"{page}: raw raster source {url}")

    def test_social_preview_images_stay_raw(self):
        for page in built_pages():
            for m in re.finditer(r'<meta (?:property|name)="(?:og|twitter):image" content="([^"]*)"', page.read_text()):
                self.assertNotIn("/cdn-cgi/", m.group(1), str(page))


if __name__ == "__main__":
    unittest.main()
