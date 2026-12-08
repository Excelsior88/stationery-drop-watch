# Japanese-edition official rows, 8 December 2026

Owner (pt2772u, Dec 8, 2026 12:18 AM ET): "you can add the japanese editions, just have them as a seperate line".

PR #190 made 48 official-store (1101.com) Weeks, Weeks Mega and HON rows read the English edition only (`"sale_key_suffix": "_me"`). Each of those 48 pages also sells the Japanese edition, so each now has a second, separate row that reads only the Japanese sale key (`"sale_key_suffix": "_m"`).

## How the rows are set up

- English row: unchanged URL, canonical, type, source key and suffix, so its `first_seen`, `status_since` and changes history stay. Its label and source title now end in " (English edition)".
- Japanese row: same canonical, type and source key, label and source title ending in " (Japanese edition)", `"sale_key_suffix": "_m"`, URL = the same 1101.com page + `#japanese-edition`. The fragment is never sent to 1101.com (the link opens the same page, where the buyer picks [JPN / Jan Start]); it only gives the row its own history key, because the checker and site match rows by URL.
- The Japanese row is a first observation: `first_seen` equals `status_since` and no change event is written, so no restock alert fires for it on the first run.
- `check_hobonichi` already filters sale keys by suffix. `_me` keys do not end in `_m`, so the two rows never read each other's key. A missing `_m` key makes the row `unknown` with an error, never a guess.
- The where-to-buy shop table shows the canonical design name, so it now keeps the row's edition label (`_shop_item_name`). Tracker, family and design pages show the row's source title, so the two lines read "... (English edition)" and "... (Japanese edition)", and the language filter sees English/Japanese from the labels.

## Evidence (Dec 8, 2026, ~12:20 AM ET)

For every row below, the 1101.com detail page's embedded item list has `d27_1_<key>_m` and `d27_9_<key>_m` titled "... [JPN / Jan Start]" (HON: "HON [JPN / Jan Start]", next to "HON - English [ENG / Jan Start]"), `domestic: 0`, and `https://www.1101.com/store/techo/2027/items.json` has exactly one `_m` sale key for the item. Status is the local check against the live feed at that time.

| Row | Key | JPN sale keys on the page | English | Japanese |
| --- | --- | --- | --- | --- |
| Weeks · Colors: Midnight Blue | `wb27_colorsmblue` | d27_1_wb27_colorsmblue_m, d27_9_wb27_colorsmblue_m | sold out | in stock |
| Weeks · Yumi Kitagishi: White Cat Wallpaper | `wb27_kitagishi` | d27_1_wb27_kitagishi_m, d27_9_wb27_kitagishi_m | in stock | in stock |
| Weeks Mega · Bow & Tie: Candy Dream | `wb27_m_tiecandy` | d27_1_wb27_m_tiecandy_m, d27_9_wb27_m_tiecandy_m | sold out | in stock |
| Weeks · tanakadaisuke: Starlight | `wb27_tdaisuke` | d27_1_wb27_tdaisuke_m, d27_9_wb27_tdaisuke_m | sold out | sold out |
| Weeks · Colors: Pink Sapphire | `wb27_colorspsapphire` | d27_1_wb27_colorspsapphire_m, d27_9_wb27_colorspsapphire_m | sold out | in stock |
| Weeks · Colors: Sea Glass | `wb27_colorssglass` | d27_1_wb27_colorssglass_m, d27_9_wb27_colorssglass_m | sold out | in stock |
| Weeks · V&A: Welcome to the V&A | `wb27_vawelcome` | d27_1_wb27_vawelcome_m, d27_9_wb27_vawelcome_m | sold out | sold out |
| Weeks · V&A: Leicester | `wb27_valeicester` | d27_1_wb27_valeicester_m, d27_9_wb27_valeicester_m | sold out | in stock |
| Weeks Mega · Colors: Midnight Blue | `wb27_m_colorsmblue` | d27_1_wb27_m_colorsmblue_m, d27_9_wb27_m_colorsmblue_m | in stock | in stock |
| Weeks · Shirt Fabric: Graph Plaid | `wb27_shirtfplaid` | d27_1_wb27_shirtfplaid_m, d27_9_wb27_shirtfplaid_m | sold out | in stock |
| Weeks · Paper Series: Frosty Jade | `wb27_paperfjade` | d27_1_wb27_paperfjade_m, d27_9_wb27_paperfjade_m | sold out | in stock |
| Weeks · Liberty Fabrics: Floral Remedy | `wb27_libertyfloral` | d27_1_wb27_libertyfloral_m, d27_9_wb27_libertyfloral_m | sold out | sold out |
| Weeks · Akiko Miyakoshi: Once, in Spring | `wb27_miyakoshi` | d27_1_wb27_miyakoshi_m, d27_9_wb27_miyakoshi_m | sold out | in stock |
| Weeks · Hiroko Kubota: Meteor Shower in the Light Blue Forest | `wb27_kubota` | d27_1_wb27_kubota_m, d27_9_wb27_kubota_m | sold out | in stock |
| HON A5 · Slash (Navy) | `cb27_hon_slashnv` | d27_1_cb27_hon_slashnv_m, d27_9_cb27_hon_slashnv_m | sold out | in stock |
| HON A6 · Slash (Navy) | `ob27_hon_slashnv` | d27_1_ob27_hon_slashnv_m, d27_9_ob27_hon_slashnv_m | sold out | in stock |
| HON A5 · Bow & Tie: Sheep Sheep Sheep | `cb27_hon_tiesheep` | d27_1_cb27_hon_tiesheep_m, d27_9_cb27_hon_tiesheep_m | sold out | sold out |
| HON A6 · Bow & Tie: Sheep Sheep Sheep | `ob27_hon_tiesheep` | d27_1_ob27_hon_tiesheep_m, d27_9_ob27_hon_tiesheep_m | sold out | sold out |
| Weeks · Colors: Canaria Yellow | `wb27_colorscyellow` | d27_1_wb27_colorscyellow_m, d27_9_wb27_colorscyellow_m | sold out | in stock |
| Weeks · Bow & Tie: Sheep Sheep Sheep | `wb27_tiesheep` | d27_1_wb27_tiesheep_m, d27_9_wb27_tiesheep_m | sold out | sold out |
| Weeks · Leather: Forest Green | `wb27_classicfgreen` | d27_1_wb27_classicfgreen_m, d27_9_wb27_classicfgreen_m | sold out | in stock |
| Weeks Mega · Colors: Canaria Yellow | `wb27_m_colorscyellow` | d27_1_wb27_m_colorscyellow_m, d27_9_wb27_m_colorscyellow_m | sold out | in stock |
| Weeks Mega · Colors: Poppy Red | `wb27_m_colorspred` | d27_1_wb27_m_colorspred_m, d27_9_wb27_m_colorspred_m | sold out | sold out |
| Weeks Mega · Colors: Pink Sapphire | `wb27_m_colorspsapphire` | d27_1_wb27_m_colorspsapphire_m, d27_9_wb27_m_colorspsapphire_m | sold out | sold out |
| Weeks Mega · Colors: Sea Glass | `wb27_m_colorssglass` | d27_1_wb27_m_colorssglass_m, d27_9_wb27_m_colorssglass_m | sold out | in stock |
| Weeks Mega · Bow & Tie: Sheep Sheep Sheep | `wb27_m_tiesheep` | d27_1_wb27_m_tiesheep_m, d27_9_wb27_m_tiesheep_m | sold out | sold out |
| Weeks · Leather: Noble Silver | `wb27_classicsilver` | d27_1_wb27_classicsilver_m, d27_9_wb27_classicsilver_m | sold out | sold out |
| Weeks · Colors: Poppy Red | `wb27_colorspred` | d27_1_wb27_colorspred_m, d27_9_wb27_colorspred_m | sold out | in stock |
| Weeks · Leo Lionni: Frederick (Poet) | `wb27_lionni` | d27_1_wb27_lionni_m, d27_9_wb27_lionni_m | in stock | in stock |
| Weeks · MOTHER: Mr. Saturn Pattern | `wb27_mother` | d27_1_wb27_mother_m, d27_9_wb27_mother_m | in stock | in stock |
| Weeks · Natal Design: Lucky Swallow | `wb27_natal` | d27_1_wb27_natal_m, d27_9_wb27_natal_m | sold out | in stock |
| Weeks · ONE PIECE magazine: Very Very Merry! | `wb27_opmmerry` | d27_1_wb27_opmmerry_m, d27_9_wb27_opmmerry_m | sold out | in stock |
| Weeks · Paper Series: Black Argyle | `wb27_paperbargyle` | d27_1_wb27_paperbargyle_m, d27_9_wb27_paperbargyle_m | sold out | in stock |
| Weeks · Smooth: Café au Lait | `wb27_smoothcafe` | d27_1_wb27_smoothcafe_m, d27_9_wb27_smoothcafe_m | sold out | sold out |
| Weeks · Smooth: Lavender Milk | `wb27_smoothlavender` | d27_1_wb27_smoothlavender_m, d27_9_wb27_smoothlavender_m | sold out | in stock |
| Weeks · PUPPET SUNSUN: Banana | `wb27_sunsun` | d27_1_wb27_sunsun_m, d27_9_wb27_sunsun_m | in stock | in stock |
| Weeks · Bow & Tie: Candy Dream | `wb27_tiecandy` | d27_1_wb27_tiecandy_m, d27_9_wb27_tiecandy_m | in stock | in stock |
| Weeks · Yoshie Watanabe: Petit Bloom | `wb27_watanabe` | d27_1_wb27_watanabe_m, d27_9_wb27_watanabe_m | in stock | in stock |
| Weeks · White Line: Black | `wb27_whitelinebk` | d27_1_wb27_whitelinebk_m, d27_9_wb27_whitelinebk_m | sold out | in stock |
| Weeks · White Line: Ivory | `wb27_whitelineiv` | d27_1_wb27_whitelineiv_m, d27_9_wb27_whitelineiv_m | sold out | in stock |
| Weeks Mega · Sneaker: Lime Green | `wb27_m_sneakerlgreen` | d27_1_wb27_m_sneakerlgreen_m, d27_9_wb27_m_sneakerlgreen_m | in stock | in stock |
| Weeks Mega · Sneaker: Mandarin Orange | `wb27_m_sneakermorange` | d27_1_wb27_m_sneakermorange_m, d27_9_wb27_m_sneakermorange_m | in stock | in stock |
| HON A5 · Yumi Kitagishi: White Cat and Rabbit’s Tea Room | `cb27_hon_kitagishi` | d27_1_cb27_hon_kitagishi_m, d27_9_cb27_hon_kitagishi_m | sold out | in stock |
| HON A5 · Hiroko Kubota: String Telephone Until the Moon is Full | `cb27_hon_kubota` | d27_1_cb27_hon_kubota_m, d27_9_cb27_hon_kubota_m | sold out | in stock |
| HON A5 · V&A Series: Vine | `cb27_hon_vavine` | d27_1_cb27_hon_vavine_m, d27_9_cb27_hon_vavine_m | sold out | in stock |
| HON A6 · Yumi Kitagishi: White Cat and Rabbit’s Tea Room | `ob27_hon_kitagishi` | d27_1_ob27_hon_kitagishi_m, d27_9_ob27_hon_kitagishi_m | sold out | in stock |
| HON A6 · Hiroko Kubota: String Telephone Until the Moon is Full | `ob27_hon_kubota` | d27_1_ob27_hon_kubota_m, d27_9_ob27_hon_kubota_m | sold out | in stock |
| HON A6 · V&A Series: Vine | `ob27_hon_vavine` | d27_1_ob27_hon_vavine_m, d27_9_ob27_hon_vavine_m | sold out | in stock |

## Left out

- English-only official rows with no `_m` sale key: Weeks Moomin: At the Table (`wb27_moomintable`) and Moomin: A Day in the Life of Snufkin (`wb27_moominsnufkin`).
- Books (`ob27_jan`, `ob27_jan_en`, `cb27_jan_en`, `pb27_jan`, `ob27_op`, `cb27_avec`): the English and Japanese books are already separate rows on separate pages.
- Every Cover row (covers have no language edition).
- Designs PR #190 left out as Japanese-only (Hello Kitty Weeks, Moomin Special Edition Weeks, HON A6 ONE PIECE) are still not tracked.

## Side effects

- A design whose English edition is sold out everywhere but whose Japanese edition is in stock at the official store no longer appears on /sold-out-everywhere/, because a buyer can get it.
- Two size budgets in the tests were raised: search index raw size 60,000 to 62,000 bytes (each design's search terms now include "english japanese edition"), and the Hobonichi tracker HTML 600,000 to 640,000 bytes.
