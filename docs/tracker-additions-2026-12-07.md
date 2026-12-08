# Tracker additions, 7 December 2026

Owner asked "What else can we add to the trackers" (pt2752u) and approved items 1, 2 and 3 as a preview PR. Item 4 (Paper and Grace, ARCH) was not approved: no new shops are added. Nothing here is merged or deployed until the owner approves the preview.

New rows are first observations: `first_seen` equals `status_since`, and `data/changes.json` is unchanged. Existing rows are unchanged. Every new Shopify URL passed `scripts/verify_new_listings.py --base-ref origin/main` (419 of 419 `ok`), and a local check of every new row returned a real status (no "Couldn't check").

## 1. Hobonichi: 22 designs, English edition only

### Variant mapping (official store)

Each 1101.com detail page (`https://www.1101.com/store/techo/en/2027/pc/detail_cover/<key>/`) embeds its sale items. For every one of the 22 keys the page lists `d27_9_<key>_m` as `... [JPN / Jan Start]` and `d27_9_<key>_me` as `... [ENG / Jan Start]` (HON: "HON - English [ENG / Jan Start]"; Weeks Mega: "Weeks Mega [ENG / Jan Start]"). `items.json` uses the same `d27_9_` keys in `sales`, and the pages' spec tables and messages agree ("English edition will restock Early December" while `_me` is `soldout: 1`). So `_me` is the English edition and `_m` the Japanese.

`check_hobonichi` used to count an item in stock if any sale key was live. New rows carry `"sale_key_suffix": "_me"`, so the checker reads only the English sale key. If that key is missing the row is `unknown` with an error, never guessed. Rows without the field are read exactly as before.

### Designs (size and edition from each 1101.com page)

| Family | Designs | Size (mm) |
| --- | --- | --- |
| Weeks (14) | Leather: Noble Silver; Colors: Poppy Red; Leo Lionni: Frederick (Poet); MOTHER: Mr. Saturn Pattern; Natal Design: Lucky Swallow; ONE PIECE magazine: Very Very Merry!; Paper Series: Black Argyle; Smooth: Café au Lait; Smooth: Lavender Milk; PUPPET SUNSUN: Banana; Bow & Tie: Candy Dream; Yoshie Watanabe: Petit Bloom; White Line: Black; White Line: Ivory | 188 x 94 x 11 (Poppy Red, Black Argyle 10; White Line 186 x 95 x 11) |
| Weeks Mega (2) | Sneaker: Lime Green; Sneaker: Mandarin Orange | 182 x 88 x 13 |
| HON A5 (3) / A6 (3) | Yumi Kitagishi: White Cat and Rabbit’s Tea Room; Hiroko Kubota: String Telephone Until the Moon is Full; V&A Series: Vine | A5 214 x 152 x 20, A6 156 x 110 x 16 |

Left out: Weeks Hello Kitty (`wb27_kitty`, page says JAPAN ONLY, `domestic: 1`), Moomin Special Edition Weeks (`_se`, Japanese only), HON A6 ONE PIECE (Japanese edition only).

### Shop rows (English edition only)

Rows were matched in each covered shop's full catalog, then opened on `/products/<handle>.js`. A row is English when its JAN barcode (variant barcode or SKU) equals the English JAN for that design. English JANs come from labelled English listings: Minimaru handles carry the JAN with ENG/JPN, and the barcodes of ENG-labelled rows agree. Listings with no JAN were accepted only when the title says English. 277 shop rows were added; there are no rows at link-only or blocked shops.

Left out:
- Japanese listings (title or JAN): 43 rows.
- Label vs JAN conflicts: Pen Boutique HON A6 Kitagishi (title English, Japanese JAN); Jenni Bick HON A6 Kubota, Kitagishi and Vine.
- Hunter Paper HON A6 Kubota (the title names two designs).
- Paper Mouse HON A6 ONE PIECE (description says Japanese only).
- No language and no JAN: ColorSwatch Smooth Café au Lait, Weeks Mega Sneaker Lime Green and Weeks Poppy Red; Green Star Weeks Paper Series.
- PUPPET SUNSUN: Banana has no Weeks listing at any covered shop. It is tracked at the official store only.

## 2. Archer and Olive: 29 dot grid notebooks

Read from archerandolive.com's own catalog and `.js`, one row per dot grid size/paper variant, the same as the existing rows. That makes 120 rows. Lined, blank and watercolor variants are left out. M.Lovewell's two Archer and Olive products (Gingko) are not among these designs, so these notebooks stay on the maker's store only.

Left out because they aren't notebooks: the two dot grid stencils, the A5 Grayscale Notepad, the four Junk Journal Albums (no dot grid), and the Vintage Library in Lilac Reading Journal (no dot grid variant).

## 3. Jacques Herbin 1670 Anniversary inks (50ml)

New brand `herbin` at Goulet, Pen Boutique, Atlas, Goldspot and Dromgoole's. These five appear on Exaclair's J. Herbin retailer list; Exaclair is the exclusive US importer (https://exaclair.com/brands/jacques-herbin/).

**Caveat:** this is the same as the Rhodia decision (docs/decisions/brand-terms-rhodia-moleskine-2026-11-29.md). Exaclair's lists (`exaclair2.com/featured/shop_online.php`, `show_stores.php?id=592`) returned TLS errors or HTTP 500 on Dec 7, 2026, so the shop names were read from a search-index copy.

There is one ink, "Jacques Herbin 1670 Anniversary inks (50ml)", shown by color, with 47 listings. Only 50ml bottles are tracked: no 15ml, samples or gift sets. Each listing was opened on `.js` and its SKU or barcode matched to the 50ml item number (150xx). Goldspot's three two-size products use the 50ml `variant_id`.

| Color | Shops |
| --- | --- |
| Terre du Maroc, Violet Impérial, Turquoise de Perse, Opale Nocturne, Fuchsia de Magellan, Emerald of Chivor | all five |
| Rouge Hématite | all five (Pen Boutique: the "Rouge Hematite - 50ml" listing, SKU JH_15026JT) |
| Caroube de Chypre | Goulet, Atlas, Goldspot, Dromgoole's (Pen Boutique sells only 15ml) |
| Stormy Grey | Goulet, Pen Boutique, Goldspot, Dromgoole's |
| Bleu Océan | Goulet, Goldspot, Dromgoole's |
| Vert Atlantide | Atlas |

Left out:
- Pen Boutique "340th Anniversary Rouge Hematite" (a second listing of the same 50ml item; the current one is tracked).
- Pen Boutique "340th Anniversary Ocean Blue Collector's Edition": its description is about Rouge Hematite, so it conflicts.
- Pen Boutique "1670 Anniversary Ink - Shogun": Shogun is not a 1670 color, and Atlas sells it as "Jacques Herbin Shogun".
- Every 15ml bottle, sample and gift set.

## Copy

- HON intro now names the five tracked designs and says the official-store row reads the English edition only for the three new ones.
- "What do you track?" and the About page now name Jacques Herbin and say "limited-edition and anniversary" inks.
- The limited inks page labels the Herbin dealer list "Exaclair's Jacques Herbin retailer list".
- All listing, shop and status counts come from data, so they update themselves.

No new design pages were added. New rows show on the existing Weeks, Weeks Mega, HON, Archer and Olive, dot grid and limited inks pages.

## 4. English-only fix for the existing official-store rows (owner t2759s12308, Dec 7, 2026)

The 26 existing official-store Weeks, Weeks Mega and HON rows whose page sells both editions now carry `"sale_key_suffix": "_me"` (total 48 rows with the field). Each page lists `_me` as `[ENG / Jan Start]` and `_m` as `[JPN / Jan Start]`. Left unchanged: the two English-only rows (Moomin: At the Table, Snufkin, `_me` only), Books (`ob27_jan`, `ob27_jan_en`, `cb27_jan_en`, `pb27_jan`, `ob27_op`, `cb27_avec`) and every Cover row.

Local check against the live feed (Dec 7, 2026, ~11:58 PM ET): 16 rows move from in stock to sold out because only the Japanese edition was available (Midnight Blue, Pink Sapphire, V&A Leicester, Shirt Fabric Graph Plaid, Paper Series Frosty Jade, Miyakoshi, Kubota Meteor Shower, Canaria Yellow, Leather Forest Green, Mega Candy Dream, Mega Canaria Yellow, Mega Sea Glass, HON A5 and A6 Slash (Navy)). The rest keep their status.

## 5. Verify workflow

`verify_new_listings.py` now checks shops in parallel (one worker per shop, still 2.5 s between requests to the same shop), and the job limit is 30 minutes. The first run of this PR (419 URLs, one at a time) hit the old 15-minute limit.
