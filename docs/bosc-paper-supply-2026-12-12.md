# Bosc Paper Supply Co. (added Dec 12, 2026)

Bosc Paper Supply Co. is an independent shop in Midland, Texas (boscpapersupplyco.com). It's an authorized Archer and Olive and Leuchtturm1917 retailer, and the owner approved adding it on Dec 12, 2026.

**Status:** approved. Diana Sanchez at Bosc Paper Supply Co. gave full written approval on Dec 12, 2026 (3:47 PM ET) with no changes requested, and the owner approved launch the same day (t3024u).

## What this adds
- The shop entry `bosc` (Shopify), checked per variant with the honest User-Agent. Bosc sits behind a Cloudflare challenge for python-requests, so the checker's existing curl fallback (same UA) handles it.
- 29 product pages, tracked as 47 variant rows. Each variant (black or white paper; pocket or A5; ruling) gets its own row.
  - Archer and Olive: 14 pages, 19 rows.
  - Leuchtturm1917 Medium (A5) hardcover: 15 pages, 28 rows (dotted, ruled, squared, blank).
- Two new canonicals: `ao-lunar-veil` and `ao-flourish-self-care-box-2026`.
- First check: 41 in stock, 6 sold out, 0 unknown. These are first observations, so `changes.json` is untouched.

## Archer and Olive items only Bosc carries
I checked archerandolive.com directly on Dec 12, 2026:
- **Lunar Veil:** no listing at A&O (every handle returns 404).
- **Flourish Self Care Box (2026):** no listing at A&O (every handle returns 404).
- **Bewitched:** A&O lists only the A5 white dot grid. Bosc also has black paper.
- **Berries & Vines:** A&O lists only the pocket size. Bosc has the A5.
- **Antique Floral:** A&O's A5 is blank only. Bosc has the A5 white dot grid.

## Copy and tests
- The shop total goes from 28 to 29. Pinned counts are updated with dated comments: Lamy calendar, link-only, Nov 23 Hobonichi shops, takedown, cutoff guide, audit tidy-ups.
- Leuchtturm1917 is now checked at 12 independent shops. Archer and Olive is checked at its official US store and 1 independent shop.
- Regenerated `og-image.png` (29 shops) with `scripts/brand/make_og.py`.
- New test: `tests/test_bosc_paper_supply_dec12.py`.

## Partner priority
Bosc reached out to us directly, so it has "partner_priority": true in stores.json (owner t3019u, Dec 12, 2026). Within the same stock status, its rows are listed before other shops. The Transparency page names it next to Laywine's.
