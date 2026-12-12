# Field Notes tracker, 12 December 2026

Owner approved a standalone Field Notes tracker (t3038u) with 11 shops (t3041s13725): the 10 shops found on Field Notes' own retail locator (Atlas Stationers, Jenni Bick, Wonder Pens, Pen Boutique, M.Lovewell, Hunter Paper Co, The Paper Mouse, Zakka Joy, Greenstar Paperie, Take Note) plus Bosc Paper Supply Co. (partner shop, online-only, calls itself an "Official Retailer"). Dromgoole's, The Journal Shop and Present & Correct are **not** in v1 (not confirmed on the locator). fieldnotesbrand.com is not checked: it sits behind a Cloudflare challenge, and we don't get around bot protection. We have not contacted Field Notes yet; the owner wants the tracker finished first.

## What changed

- New section `fieldnotes` in `SECTIONS` (slug `field-notes-restock-tracker`, nav "Field Notes"). Same architecture as Everyday notebooks: rows in `stores.json` with `section: fieldnotes`, one GROUPS entry, everything else (nav dropdown, mobile menu, footer, "Also tracked", homepage card, FAQ, about, sitemap, `_redirects`, search index bucket `f`, llms.txt) comes from `LIVE`.
- 26 canonicals (`brand: field-notes`), each with a `fold`: `quarterly` (Quarterly & Limited Editions, newest first), `series` (National Parks, Explore America, 5E Gaming, Hometown Editions) or `core` (Original Kraft, Left-Handed, Pitch Black memo books and Note Books, Expedition, Heavy Duty, Steno, Front Page, 56-Week Planner). Rows name the pack, series or paper (`Paletas · Pack B`, `Original Kraft · Graph`).
- Category accordions (owner t3041u, "similar to the Hobonichi tracker"): `fold_blocks_html` renders a jump-link row and one `details.fam-block` per category, closed on load, with the in-stock count on the header and the jump link. Each product is a compare table inside its block. A group opts in with `folds=`; `build_group` itself is unchanged apart from two hook lines. `assets/app.js` (separate block at the end, `details[data-fold]`) keeps the counts in step with the page filter, opens blocks with matches while a filter is on, hides empty ones, and restores the reader's open/closed state on reset.
- Homepage: five tracker cards. 3 + 2 on wide screens, two across with the fifth full width on tablets, one column on phones (`.hub-grid.five`). New memo-book drawing in the existing palette.
- og-image.png: "Field Notes" chip added (`scripts/brand/make_og.py`).
- Partner order: Bosc already has `partner_priority`, so it lists first within each stock status on the Field Notes tables.
- No Kit tag for Field Notes yet. The page keeps the one-list signup label, and the alert-list sentence (LIST_LINE) does not promise Field Notes emails.
- **Alerts held:** `scripts/new_in_stock.py` holds `section: fieldnotes` changes back from the drop-alert webhook (`ALERT_HOLD_SECTIONS`). Box-side `alerts/sdwalerts/facts.py` files an unknown section under Hobonichi, so a Field Notes restock would have gone to the Hobonichi Kit list. Restocks still show on the tracker and in the homepage Recent restocks. Remove the hold once facts.py, send_email.py and a Kit tag know `fieldnotes`.

## How rows were found and checked

Source: `/workspace/field-notes-shop-scan-1212.json` (each shop's own Shopify catalog and search, Dec 12, 2026). Every listing URL is that scan's shop host + `/products/<handle>`. Each product's `.js` was then read with the checker's `Host` (same User-Agent, robots.txt and 2.5 s per-host delay) to get variants; multi-variant products are tracked per variant (`?variant=` + `variant_id`), like Bosc's other rows. All 242 new rows were checked with `check_shopify_store` (125 in stock, 117 sold out, 0 couldn't check) and passed `scripts/verify_new_listings.py --base-ref origin/main` (242 of 242 `ok`). New stock rows are first observations (`first_seen` = `status_since`); `data/changes.json` is unchanged. No prices are shown on the page.

Left out on purpose: pencils, pens, Tin-O-Darts, rubber bands, the 2027 work station calendar, the "A Drive Into The Gap" book, and M.Lovewell's second (sold-out) Original Kraft ruled listing, which duplicates its in-stock one.

### Rows by shop

| Shop | Rows |
| --- | --- |
| Atlas Stationers | 34 |
| Hunter Paper Co | 34 |
| Pen Boutique | 32 |
| Jenni Bick | 31 |
| Wonder Pens | 27 |
| M.Lovewell | 20 |
| Zakka Joy | 17 |
| The Paper Mouse | 16 |
| Bosc Paper Supply Co. | 12 |
| Take Note | 11 |
| Greenstar Paperie | 8 |
| **Total** | **242** (191 shop listings, 26 products) |

### Shops per product

| Product | Category | Shops | Rows |
| --- | --- | --- | --- |
| Daybook (Winter 2026) | Quarterly | 3 | 3 |
| Hunter's Moon (Fall 2026) | Quarterly | 5 | 5 |
| Paletas (Summer 2026), packs A to C | Quarterly | 6 | 18 |
| Lucky (Spring 2026) | Quarterly | 9 | 9 |
| 1943 (Winter 2025) | Quarterly | 3 | 3 |
| Fall Flowers (Fall 2025) | Quarterly | 5 | 5 |
| Is a River Alive? (Summer 2025) | Quarterly | 4 | 4 |
| The Chicago Look (Spring 2025) | Quarterly | 3 | 3 |
| Birds and Trees of North America (Fall 2024), packs A to C | Quarterly | 10 | 28 |
| Index (Summer 2024) | Quarterly | 1 | 2 |
| Flora (Spring 2024) | Quarterly | 1 | 1 |
| Heartland (Winter 2023) | Quarterly | 1 | 1 |
| Hatch (Fall 2022) | Quarterly | 2 | 2 |
| National Parks, series A to F | Special Series | 7 | 42 |
| Explore America, series A and B | Special Series | 6 | 12 |
| 5E Gaming Journals | Special Series | 5 | 14 |
| Hometown Editions (Chicago, Portland) | Special Series | 3 | 4 |
| Original Kraft (ruled, graph, plain, mixed) | Core | 9 | 29 |
| Original Kraft Left-Handed | Core | 4 | 4 |
| Pitch Black memo books (ruled, dot-graph) | Core | 9 | 13 |
| Pitch Black Note Books 4¾ × 7½ | Core | 7 | 10 |
| Expedition | Core | 8 | 8 |
| Heavy Duty | Core | 6 | 6 |
| Steno Book | Core | 6 | 6 |
| Front Page | Core | 3 | 3 |
| 56-Week Planner | Core | 7 | 7 |

Edition seasons come from the shops' own titles (for example Pen Boutique's "73rd Quarterly Winter 2026" Daybook). Mapping notes: Bosc's Birds and Trees listing doesn't name its pack, so its row says "pack not named"; Jenni Bick's 5.5E Character Journal is its own row; The Paper Mouse's "Heavy Duty Spiral Notepad" and Atlas's "Reporter's Notebooks" are the Heavy Duty and Front Page products (their descriptions match).

## Follow-ups for the owner
- Kit tag for Field Notes, then lift `ALERT_HOLD_SECTIONS` after the box-side alert code maps `fieldnotes` (facts.py section_of and SECTION_PAGE, send_email.py tag and topic).
- Ask Field Notes about the four shops not on the locator and about checking fieldnotesbrand.com directly.
