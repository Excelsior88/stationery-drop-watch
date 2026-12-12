# Everyday notebooks tracker, 12 December 2026

Owner picked the "Everyday notebooks / More stationery" option (t3011u) and asked to start building it (t3018u). This PR adds the page and the Leuchtturm1917 rows only. Bosc Paper Supply Co. is **not** in this PR: it is staged on the stacked branch `feat/add-bosc-paper-supply-co` until the shop gives the OK.

## What changed

- New section `everyday` in `SECTIONS` (slug `everyday-notebooks`, nav "Everyday notebooks"). It is a home for ruled, squared and blank notebooks now, and other everyday staples from partner shops later. The page never says "miscellaneous".
- Three new canonicals, each one card on the page: `lt-hardcover-a5-ruled`, `lt-hardcover-a5-squared`, `lt-hardcover-a5-blank` (brand `leuchtturm1917`, `section: everyday`). Rows also carry `section: everyday`, so checker rows and change events name the section.
- Six new dotted colors on the existing `lt-hardcover-a5` canonical (dot grid page and the Leuchtturm1917 Hardcover Medium (A5) dotted design page): Powder, Rising Sun, Port Red, Forest Green, Stone Blue, Pacific Green.
- Nav, footer, homepage tracker card (new ruled-page drawing in the existing palette), "Also tracked", FAQ ("What do you track?", "Which shops do you check?"), search index (new `e` bucket), sitemap, `_redirects`, llms.txt, 404 copy and the homepage lede/description now include Everyday notebooks. All come from `LIVE`, so the page and links only exist while the section has listings.
- Cross-links: the dot grid tracker and the three Leuchtturm1917 dot grid design pages say "Looking for ruled, squared or blank? See Everyday notebooks." The Everyday page links back to the dot grid tracker and the Leuchtturm1917 dotted design page.
- Signup: there is no Kit tag for everyday notebooks yet, so the page keeps the one-list label ("Get an email when anything we track restocks") with every tracker ticked. A Kit tag and alert routing for `section: everyday` is an owner follow-up.

## How rows were found and checked

Each existing Leuchtturm1917 shop's own public catalog was read with the checker's `Host` (same User-Agent, robots.txt and 2.5 s per-host delay): the brand collection feed where it exists, otherwise `/products.json`. Blesket Canada is link-only and was not requested. A row was kept only when the product is the Medium (A5) hardcover (251 pages) and the color and ruling are named in the product or variant title. Then every new row was checked with `check_shopify_store` (179 of 179 classified: 109 in stock, 70 sold out, 0 couldn't check) and passed `scripts/verify_new_listings.py --base-ref origin/main` (179 of 179 `ok`). New stock rows are first observations (`first_seen` = `status_since`); `data/changes.json` is unchanged.

Left out on purpose: 411-page editions, Some Lines a Day / 5-year notebooks, softcover, 120G, other sizes, and Dromgoole's "Fox Red (Discontinued)" squared listing.

### Rows by shop

| Shop | New dotted | Ruled | Squared | Blank | Total |
| --- | --- | --- | --- | --- | --- |
| Leuchtturm1917 US (official) | 6 | 4 | 7 | 6 | 23 |
| The Paper Mouse | 4 | 2 | 0 | 0 | 6 |
| Atlas Stationers | 5 | 3 | 6 | 6 | 20 |
| Pen Boutique | 6 | 6 | 8 | 6 | 26 |
| Yoseka Stationery | 6 | 6 | 8 | 6 | 26 |
| The Goulet Pen Company | 4 | 2 | 0 | 0 | 6 |
| Lovenotebooks | 0 | 1 | 1 | 0 | 2 |
| The Journal Shop | 4 | 4 | 0 | 6 | 14 |
| Buchan's Kerrisdale Stationery | 2 | 1 | 4 | 2 | 9 |
| Dromgoole's | 6 | 3 | 6 | 6 | 21 |
| Cult Pens | 6 | 4 | 6 | 6 | 22 |
| Goldspot Pens | 4 | 0 | 0 | 0 | 4 |
| **Total** | 53 | 36 | 46 | 44 | 179 |

### Shops per ruling and color (every combo has at least two)

| Ruling · color | Shops |
| --- | --- |
| dotted · Powder | 8 |
| dotted · Rising Sun | 9 |
| dotted · Port Red | 8 |
| dotted · Forest Green | 10 |
| dotted · Stone Blue | 10 |
| dotted · Pacific Green | 8 |
| blank · Black | 8 |
| ruled · Black | 9 |
| squared · Black | 7 |
| ruled · Fox Red | 5 |
| squared · Fox Red | 3 |
| ruled · Lemon | 3 |
| squared · Lemon | 5 |
| ruled · Light Grey | 2 |
| squared · Light Grey | 4 |
| ruled · Lilac | 8 |
| squared · Lilac | 6 |
| squared · Mint Green | 7 |
| ruled · Navy | 9 |
| squared · Navy | 7 |
| squared · Olive | 7 |
| blank · Pacific Green | 7 |
| blank · Port Red | 8 |
| blank · Powder | 7 |
| blank · Rising Sun | 7 |
| blank · Sage | 7 |

## Archer and Olive

Bosc's five Archer and Olive items we don't track were checked on archerandolive.com (catalog plus `.js`): Bewitched has only the A5 white dot grid variant (no black paper), Berries & Vines has only the pocket listing (no A5), Antique Floral's A5 is blank only (no A5 dot grid), and Lunar Veil and the Flourish Self Care Box (2026) answer 404 on every handle tried. None of them is added here; they are live only at Bosc and are staged on the Bosc branch.


## Follow-up (Dec 12, 2026, owner t3019u)

### Kit alert tag
- New Kit tag `everyday-notebooks` (id 27283429), named like the others (`hobonichi`, `dot-grid`, `inks`).
- Site: `KIT_TAGS` and `SECTION_KIT_TAG` in `scripts/build_site.py`. Every signup box offers it, and /everyday-notebooks/ pre-ticks only it. The privacy and FAQ lists of trackers now name everyday notebooks.
- Signup endpoint: the `TAGS` allowlist in `site/functions/api/subscribe.js` (Cloudflare Pages Function). It ships with the normal Pages deploy on merge. No new env var or secret is needed (`KIT_API_KEY` and `TURNSTILE_SECRET` are unchanged).
- Alerts (box-local, not in this repo): `/workspace/drop-watch/alerts/send_email.py` maps section `everyday` to this tag. `sdwalerts/facts.py` keeps section `everyday` (it used to fall back to Hobonichi) and links /everyday-notebooks/.

### Partner shops first
- `stores.json` gets `"partner_priority": true` for shops that reached out to us directly. On this branch that's Laywine's.
- Within the same stock status, partner shops sort first. They never move ahead of a better status. This applies to:
  - the tracker list (app.js and the no-JS list)
  - shop tables on product and design pages, including link-only rows
  - where-to-buy and Inkvent shop tables
- The Transparency page has a new "How shops are ordered" section that names the partner shops and says we don't charge for it.
