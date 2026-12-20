# Shop See inside, sharper spreads, 2026-12-16

The owner asked whether the blurry See inside pages were on purpose. They were not: the spreads were 1000px-wide screenshots served at quality 75, so small print was unreadable.

## What changed

- Every JPG under `site/assets/shop/inside/` (the 21 Amazon book spreads and the six Etsy planner previews) is re-rendered from the print PDFs with poppler: two-page spreads 2400px wide, single pages 1400px wide, JPEG quality 88, same file names. The gray mat and shadow of the old screenshots is gone; a soft gutter shade is kept. The Raised-Bed Garden Planner keeps its cream paper tint. The KDP 8.5x11 planner files were cropped from their bleed to trim.
- Reading Journal: the PDF index is the printed page number plus one, so "pages 12-13" is PDF pages 13-14 and "pages 24-25" is 25-26. Every other book matches page for page.
- The WebP previews in the same folder (Level Up, Soft Days, holiday, happy mail and the others) are not from these PDFs and are unchanged.
- Every See inside image is now a link (`a.inside-zoom`, new tab) to the full-size file, on /shop and on each book page. `inside_zoom()` in `build_site.py` is the one place that does it, so a new book page gets it for free.
- Images under `/assets/shop/inside/` get a Cloudflare srcset of 480, 800, 1000, 1400, 1800 and 2400 wide (never wider than the file) at quality 85. Other images keep `CF_IMG_WIDTHS` and quality 75.
- Those srcset URLs and the zoom link carry `?v=<first 10 hex of the file's sha256>`. The file names do not change and assets are cached for a day, so the hash makes a re-render show up at once. `src` stays the plain file path.

## Re-rendering later

Render each page at 1200px wide (single pages 1400), join the two pages with no gap, apply the gutter shade, save at quality 88. Keep the file name.

