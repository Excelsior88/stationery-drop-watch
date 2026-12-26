# Approved Jacques Herbin ink entries audit, 21 December 2026

Owner: open a separate follow-up draft PR to audit and clean up the 48 already-approved Herbin 1670/1798/350th entries (flagged by the 21 Dec pending-ink audit).

## What was tracked

Four Jacques Herbin inks, 92 listings, at Atlas Stationers, Dromgoole's, Goldspot Pens, The Goulet Pen Company and Pen Boutique:

| Ink | Listings |
| --- | --- |
| herbin-1670-anniversary (50ml) | 51 |
| herbin-1670-anniversary-15ml | 25 |
| herbin-1798 (50ml) | 9 |
| herbin-1798-15ml | 7 |

Of these, 48 came from approved finds in data/inks/pending.json (Dec 9, Dec 11 and Dec 12 approvals). The other listings, mostly the Dec 7 50ml 1670 rows, were added directly.

## Sources checked (live, Dec 21, 2026; no Reddit)

- jacquesherbin.com product pages for 1670 Ocean Blue, 1798 Amethyste de l'Oural, 350 Vert Atlantide (50ml and 15ml) and 1670 Storm Grey (Gris Orage). Each says the ink is "from the exclusive Jacques Herbin Prestige Collection" and commemorates a date in the house's history (founded 1670, ink production 1798). None says limited, numbered or discontinued. The Prestige Collection page says it "Launched in 2017".
- jacquesherbin.com "New prestige inks 2026" (12 November 2025) presents Opale Nocturne (1670) and Diamant Bleu (1798) as new colours added to the ongoing Prestige lines.
- Goldspot's "J. Herbin Anniversary Bottled Ink" collection lists all the 1670, 1798 and 350th Vert Atlantide colours as one anniversary range. None of them appears in Goldspot's "Limited and Numbered Editions" or "Goldspot Exclusives" collections. Goldspot's Stormy Grey page says "available in very limited supply", which is a stock note, not a limited edition; Herbin's own Storm Grey page lists it as a regular 1670 colour.
- Every one of the 80 distinct tracked product pages was fetched live (`/products/<handle>.js`).

## Result

- Removed: all 4 Herbin inks, 92 listings. Every colour tracked is a permanent 1670 Anniversary, 1798 Anniversary or 350th (Ink 350) Vert Atlantide colour.
- Kept: none. No genuine limited, numbered, discontinued or shop-exclusive Jacques Herbin ink was found among the tracked entries.

## Changes

- inks.json: the 4 Herbin inks removed. The `herbin` brand entry stays so discovery keeps watching Herbin dealers for any genuinely limited Herbin ink.
- data/inks/pending.json: the 48 approved Herbin finds are now `rejected`, with `rejected_at: 2026-12-21` and a reason. 39 ledger-only `rejected` rows were added for tracked Herbin product URLs that had no pending find. The 60 pending Herbin rows are untouched (they belong to the separate pending-queue PR).
- data/inks/discovery.json: 26 removed handles added to `seen`.
- data/inks/stock.json: 92 public Herbin rows removed and the summary recounted. Hidden rows for pending finds stay.
- data/changes.json and data/inks/changes.json: unchanged. The site only shows ink changes for listings still in inks.json.
- Pages: the Jacques Herbin brand page is replaced by a redirect to /limited-edition-fountain-pen-ink/ (301 in cloudflare/_redirects, meta-refresh stub for GitHub Pages). Sibling brand links skip brands without a page. The homepage FAQ, About page and llms.txt no longer name Jacques Herbin among tracked ink brands. The ink hub now lists Jacques Herbin under "No limited ink from these brands is on the tracker yet", which is the existing note for a watched brand with no tracked inks.
