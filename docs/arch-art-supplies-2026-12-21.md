# ARCH Art Supplies (added Dec 21, 2026)

ARCH Art Supplies is an independent shop in San Francisco, California (shop.archsupplies.com). It is on Hobonichi's official 2027 Where to Buy list. The owner approved adding it on Dec 21, 2026 ("So long as their boilerplate is okay, lets do it"), after 16 days and two unanswered emails (Dec 5 and Dec 14). Its robots.txt and Terms of Service are standard Shopify boilerplate, with no stricter ban on monitoring.

**Status:** merged Dec 21, 2026. On Dec 22, 2026 the owner approved removing two listings whose pages now return 404: Weeks · Colors: Canaria Yellow (`hobonichi-techo-weeks-2027-english-colors-canaria-yellow`) and Weeks Mega · Colors: Sea Glass (`hobonichi-techo-weeks-mega-2027-english-colors-sea-glass`). On Dec 24, 2026 the owner approved removing four more 404 listings: Weeks · V&A: Welcome to the V&A (`hobonichi-techo-weeks-2027-english-v-a-series-welcome`), Weeks · Smooth: Lavender Milk (`hobonichi-techo-weeks-2027-english-paper-series-smooth-lavender-milk`), Weeks · Colors: Midnight Blue (`hobonichi-techo-weeks-2027-english-colors-midnight-blue`), and Weeks · Colors: Sea Glass (`hobonichi-techo-weeks-2027-colors-sea-glass`). ARCH now has 76 rows (57 Hobonichi, 19 everyday). The live lookalike `hobonichi-techo-weeks-mega-2027-english-colors-canaria-yellow` stays.

## What this adds
- The shop entry `arch` (Shopify, checked with the honest User-Agent). It is not a partner shop, so Bosc Paper Supply Co. stays first and Laywine's second.
- 82 rows, each checked live on ARCH's Shopify `.js` endpoint (HTTP 200) on Dec 21, 2026:
  - Hobonichi Techo 2027: 63 rows (43 in stock, 20 sold out). Books, covers, HON, Weeks and Weeks Mega, English Weeks only.
  - Everyday notebooks: 19 rows (15 in stock, 4 sold out).
    - Hobonichi notebooks: 10 rows (8 in stock, 2 sold out): graph, lined and blank in A5 and A6, Tomitaro Makino A5 and A6, and Moomin A5 and A6 (pinned to their size variants).
    - Rhodia graph pads: 4 rows (all in stock): No. 16 and No. 18, Orange and Black, pinned per variant.
    - Leuchtturm1917 Weekly Planner & Notebook Dotted Medium (A5) 2027: 5 rows (3 in stock, 2 sold out), pinned per color.
- First check: 58 in stock, 24 sold out, 0 "Couldn't check". `scripts/verify_new_listings.py` reports 82 of 82 ok.
- These are first observations, so `data/changes.json` and `data/inks/changes.json` are untouched.

## Left out
- Five Dec 19 ARCH URLs that now return 404: HON A6 Bow & Tie Sheep (`hon-a6-sheep`), A6 cover V&A Strawberry Thief, A5 cover Yumi Kitagishi White Cat Village, A5 cover V&A Blackthorn, and Weeks Shirt Fabric Graph Plaid.
- Japanese-edition Weeks (5 listings). Retail shops track the English Weeks.
- Japanese Cousin A5 book, and the Japanese Day-Free A5 book (only the A6 Day-Free is tracked).
- ARCH's Leuchtturm1917 A5 Weekly Planner & Notebook is the **dotted** hardcover: its barcodes (4070292002439 to 4070292002491) match Leuchtturm1917 US "Dotted, Medium (A5) / Hardcover". So it is tracked as `lt-weekly-nb-dotted-a5-2027`, not the ruled `lt-weekly-nb-medium-2027`.
- The Leuchtturm1917 Wallet, A7, Weekly Seasons, Quarterly and Monthly Booklet are not tracked items.
- Midori/Designphil products are not tracked.

## Copy and tests
- The shop total goes from 29 to 30. Everyday notebooks goes from 28 to 29 shops, and Hobonichi from 21 to 22.
- The homepage `<title>` is unchanged.
- Regenerated `og-image.png` (30 shops).
- Pinned counts in tests updated with dated comments.
- New test: `tests/test_arch_art_supplies_dec21.py`.
