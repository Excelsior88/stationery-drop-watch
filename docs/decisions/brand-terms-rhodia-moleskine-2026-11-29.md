# Decision log: brand terms, Rhodia, Moleskine and the Nov 29–30 tracker changes

Kept by: Grok Bot for the owner. Times are Eastern Time (America/New_York).
This is a record of what we decided and why, with sources. It is not legal advice.
Owner messages are quoted exactly as written (all Nov 29, 2026, ET):
- **t2220u:** "Do shoring up 1 3, and 4 - Hold two until were closer to that date ... new trackers, - lets check T&C for the official manufacturers on number 3, i dont want another designphil. and yes, obviously 4"
- **t2221u:** "you can have mitch do the brand terms cheeck as deep reserch"
- **t2225u** (on inks): "I defer to you on the inks,"
- **t2226u:** "yes" (merge PR #142)
- **t2227u:** "add rhodia, keep meticulous notes on why we made our decisions"
- **t2228u:** "as far as moleskin, ... draft an email explaining who we are, what we want to do, etc. and let me see it"
- **t2230u:** asked for a line offering not to track Moleskine at all if they prefer.
- **t2231u:** the owner sent the Moleskine email (see 2a).
- **t2232s9959** (widget answer): "Add Goldspot and fix the ink card wording, then show me before merging"
- **t2234u:** "go ahead and merge, but should we leave things out?" (merge PR #143)
- **t2235u:** asked to add the 7 other standard Goldspot Goalbook colors in a follow-up PR.
- **t2238s9987** (widget answer): "Add the Rhodia FAQ and About fix to #144, then merge"

---

## 1. Background: why we check brand terms at all (Designphil, Nov 19, 2026)

- **What happened.** We asked TRAVELER'S COMPANY USA for permission to use their official product photos. On **Nov 19, 2026** their support team replied asking us to drop both Designphil brands (Traveler's Company and MIDORI), because public restock alerts "push that stock toward resellers." (Quote as given in Mitch's report, `/workspace/sdw-rhodia-moleskine-terms.md`; the original email is not in the repo.)
- **What we did.** Removed both brands the same day: PR #63, merged as `7b8faf8fce5a6cb8fef5b73c73d988bf18292206` at 6:49 PM ET Nov 19, 2026; live-verified 7:04 PM ET. The site, checker, alerts and ink discovery now block `midori|traveler's|designphil` in code (`scripts/new_in_stock.py`, `scripts/ink_tracker.py`).
- **The lesson.** The trigger was not Designphil's published terms (which say "any party may link") but a brand's own objection, and it came in response to *our* request. So, before adding a brand, we now (a) read its published terms, brand and linking rules, and robots.txt, and (b) do not ask brands for photo permission.
- **Standing rule:** never recommend or track Designphil, MIDORI or Traveler's Company products.
- Sources: Designphil terms https://www.designphil.co.jp/english/terms-of-use/ · TRAVELER'S COMPANY USA FAQ https://shop.travelerscompanyusa.com/pages/faq · our local takedown report `takedown-2026-11-19/REPORT.md` (not in the repo).

## 2. Brand terms check: Rhodia and Moleskine (Nov 29, 2026)

- **Asked by:** owner **t2220u**: "new trackers, - lets check T&C for the official manufacturers on number 3, i dont want another designphil." Then **t2221u**: "you can have mitch do the brand terms cheeck as deep reserch", so Mitch did the research. Mitch's report: `/workspace/sdw-rhodia-moleskine-terms.md` (prepared Nov 29, 2026; read-only, no brand contacted).

### 2a. Moleskine: skipped

- **Decision:** Moleskine is **not tracked**. Instead of deciding on our own, the owner asked to ask Moleskine first. **t2228u:** "as far as moleskin, ... draft an email explaining who we are, what we want to do, etc. and let me see it". Per **t2230u**, the draft gained a line offering not to track Moleskine at all if they prefer.
- **Sent:** per **t2231u**, the owner sent it himself from the site's official email at about 10:55 PM ET Nov 29, 2026, to customercare@moleskine.com (the contact Moleskine's terms name for link consent), BCC stationerydropwatch@gmail.com.
- **Until Moleskine replies,** nothing about Moleskine goes on the site: no tracker, no listings, no links. If they decline, we don't track it.
- **Why:** Moleskine's US site terms (checked live Nov 29, 2026) require consent to link to moleskine.com at all and forbid deep links:
  > "Anyone interested in linking the Home page and other pages of the website, which are publicly accessible, please contact the Manager … The contact is necessary to enable the requesting consent to hyperlink to moleskine.com. … It is, in any case, forbidden the activation of deep hyperlinks (such as deep frames or deep links) to the Site … without the consent of the Manager."
  They also forbid reproducing any site content, images or logos without written consent. That is stricter on paper than Designphil's terms were, and it hands Moleskine a ready-made reason to object, which is exactly the risk we want to avoid.
- **Ownership:** Moleskine Srl, 100% owned by D'Ieteren Group.
- Sources: https://www.moleskine.com/en-us/terms-condition.html · https://www.dieterengroup.com/moleskine/

### 2b. Rhodia: added, with guardrails

- **Decision:** add Rhodia. Owner **t2227u** (Nov 29, 2026, about 10:45 PM ET): "add rhodia, keep meticulous notes on why we made our decisions".
- **Why it's OK:** Mitch found no published terms from Rhodia, Clairefontaine or Exaclair (its exclusive US distributor) that restrict third-party sites from listing, linking to or tracking Rhodia products. robots.txt on clairefontaine.com and exaclair.com allow crawling. The only "Rhodia" enforcement found was domain-name cases brought by **Rhodia Operations**, a separate chemicals company.
- **Ownership:** Rhodia belongs to the Exacompta Clairefontaine group (acquired 1997). Exaclair, Inc. is the group's US subsidiary and exclusive US distributor.
  Sources: https://www.exacomptaclairefontaine.fr/rhodia/ · https://exaclair.com/
- **Guardrails (all apply to this PR):**
  1. Track and link **retailer pages only**. Never scrape, link to or copy from the Rhodia US brand site (it also screens out bots) or any other brand site.
  2. Only retailers we can show are authorized Rhodia/Exaclair sellers (see 2c).
  3. Brand name used only to identify the product ("Rhodia · Goalbook softcover dot grid notebook"). No logos, no brand imagery, no brand fonts or colors, and nothing saying "official" or "authorized". There is no "Rhodia (official)" store on the site.
  4. No brand names in new page slugs, handles or domains. This PR adds no new page; Rhodia appears as a product group on the existing dot grid tracker.
  5. Our own wording only; no copied brand descriptions or photos.
  6. Do not ask Exaclair or Rhodia for photo permission (that's what started the Designphil removal). If that ever changes, it's the owner's call.
  7. The site-wide "independent, not affiliated" disclaimer stays.

### 2c. Rhodia: which shops (Atlas, then Goldspot), and why not Dromgoole's

- **Owner's ask:** **t2227u** "add rhodia"; the Goalbook at Dromgoole's and Atlas was the shortlist from our Nov 29 ideas list.
- **Evidence checked (Nov 29, 2026):** Exaclair's "Shop Online" retailer page, https://exaclair2.com/featured/shop_online.php, lists by brand. Under **Rhodia** it lists The Goulet Pen Company, Anderson Pens, Fountain Pen Hospital, Blick, JetPens, **Atlas Stationers**, Fahrney's, Wet Paint, iPenstore, **Goldspot**, Hyatt's and European Paper Company. **Dromgoole's appears under Clairefontaine and J. Herbin, not under Rhodia.**
  - **Caveat:** the live page returned HTTP 500 on the night of Nov 29, 2026. The list above was read from an older saved copy (a web search index); it still names Jet.com (closed in 2020), so it is not current. No newer official list was found (exaclair.com/where-to-buy/ sits behind a bot challenge).
  - Supporting: Atlas's own 2026 Sidewalk Sale post lists "Exaclair, Inc. (Rhodia, Clairefontaine, J. Herbin)" as a confirmed vendor. https://www.atlasstationers.com/blogs/news/sidewalk-sale-39-a-stationery-festival-august-13-14
  - Dromgoole's own Rhodia collection and About pages make no authorized-dealer statement (checked Nov 29, 2026).
- **Decision:** **Atlas only** in this PR. **Dromgoole's is excluded because it isn't on Exaclair's Rhodia list** (only its Clairefontaine and J. Herbin lists); it waits until an official source names it as a Rhodia retailer. Goldspot is on the same Exaclair list under Rhodia, is already a tracked shop, and lists Goalbooks; it was a candidate for the owner to approve separately; the owner approved it in t2232s9959 (see 2d).
- **What we track at Atlas:** https://www.atlasstationers.com/products/rhodia-softcover-goalbook, checked per color variant. Atlas's page says: numbered 5mm dot grid pages, undated annual and monthly pages, "Fauz leather soft cover", glued spine that lies flat, 90g ivory paper, two ribbon markers, back pocket, elastic closure. Its spec table says "Size N/A", so our label gives **no size**. (The page also gives two different page counts, 244 and 224, so we quote neither.)
  - 13 standard colors tracked: Iris, Anise, Black, Midnight, Orange, Peacock, Poppy, Purple, Rosewood, Sage, Sapphire, Silver, Turquoise.
  - Left out: Gold, Copper and Titane. They share Atlas's listing, but another retailer sells those colors as Rhodiarama Goalbooks in a different size, and Atlas's page doesn't settle it.
- **Robots:** Atlas's robots.txt disallows only sorted/filtered collection URLs; product pages and `.js` reads are allowed (checked Nov 29, 2026).

### 2d. Rhodia: Goldspot added (Nov 29, 2026, owner t2232s9959)

- **Asked by:** owner **t2232s9959**: "Add Goldspot and fix the ink card wording, then show me before merging".
- **Why Goldspot qualifies:** it is named under **Rhodia** on Exaclair's "Shop Online" retailer list (https://exaclair2.com/featured/shop_online.php; same old-saved-copy caveat as 2c). It was already a tracked shop. Its robots.txt (checked Nov 29, 2026) disallows only admin, cart, checkout, orders, account and similar paths; product pages and `.js` reads are allowed.
- **Same edition and size as Atlas, matched by Exaclair SKU:** Atlas's variant SKUs (RHD-117741 … RHD-117808, from https://www.atlasstationers.com/products/rhodia-softcover-goalbook.js) match Goldspot's per-color product SKUs (R117741 … R117808). Goldspot titles every one "Rhodia Goalbook A5 Dot Grid Notebook in <color> - 5.75 x 8.25". Our label still gives no size, because the Atlas listing doesn't state one.
- **12 Goldspot rows** (one product page per color, no variants): Iris, Anise, Black, Midnight, Orange, Peacock, Poppy, Purple, Sage, Sapphire Blue, Silver, Turquoise. **Rosewood** isn't on Goldspot (no page found), so Atlas alone covers it.
- **Left out at Goldspot:**
  - Rhodiarama Dotted Goalbook in Titane and Copper ("5.5 in x 8.25"), a different edition and size. Goldspot's Copper SKU R117812 is the same as Atlas's Copper (RHD-117812), which confirms that Atlas's metallic colors are the Rhodiarama edition and were right to leave out (2c).
  - Standard A5 colors Atlas doesn't stock (Raspberry, Beige, Tangerine, Yellow, Lilac, Taupe, White): left out of PR #143 to keep the two shops exactly matched. Added later (see 2e).
  - Cross pen + Goalbook gift sets (vendor "Goldspot Pens"): a bundle, not the notebook.
- **Tracker check before the PR (Nov 29, 2026, ~11:10 PM ET):** `checker.check_store` on the 12 new rows returned real statuses for all of them (11 in stock, Midnight sold out), with no "Couldn't check".
- **Dot grid copy:** the sentence is built from live stock, so after the first checker run it reads "We check Rhodia at 2 independent shops, not on the brand's own site."

### 2e. Rhodia: the 7 other standard Goldspot colors added (Nov 29, 2026, owner t2234u / t2235u)

- **Asked by:** owner **t2234u**: "go ahead and merge, but should we leave things out?" (PR #143 merged as `091d52e335a03e078c0c8af97c32b845ad8c1c5d`, 11:11 PM ET). Then **t2235u** asked for the follow-up: add the 7 other colors.
- **Why:** full coverage. Once a shop is verified for a product, we track every color it sells of that exact edition, not a subset. The colors were left out of #143 only because Atlas doesn't sell them. That was a matching choice, not an edition difference.
- **Same edition, by SKU and size:**
  - Goldspot's per-product SKUs: Raspberry R117752, Beige R117745, Tangerine R117754, Yellow R117756, Lilac R117751, Taupe R117744, White R117815.
  - Exaclair's 2026 Rhodia catalog puts all seven in its "Dot Grid Goalbook" table (Softcover, 6 x 8¼" (A5), 90g ivory, 240 pages), the same table as the 12 colors matched to Atlas (https://exaclairretailers.com/uploaded/catalogs/EX2026-consumers/Exaclair_2026_Rhodia.pdf). That file sits behind a bot challenge, so we read it from a search-index copy (Nov 29, 2026).
  - All seven Goldspot titles read "Rhodia Goalbook A5 Dot Grid Notebook in <color> - 5.75 x 8.25". Each carries Goldspot's `book-size_A5` tag (White: `book-size-a5`) and sits in the same color group as the other 12.
- **Caveats:**
  - Goldspot's Taupe description says "5 1/2” x 8 3/4”" and 224 pages, while its title says 5.75 x 8.25. Hyatt's, another Exaclair-listed Rhodia retailer, titles Taupe (UPC 3037921177440) "5.75X8.25 Dot Grid".
  - European shops call White 117815C a "Rhodiarama Goalbook". So do some shops for standard colors such as Taupe (Rhodiarama is the European name for the softcover line). Its specs match the standard Goalbook: A5, 240 pages, 90g ivory, 5mm dot grid.
  - Page counts vary by source (224 numbered dot pages, 240 pages in total), so our label still gives no size or page count.
- **Still left out:** Rhodiarama Titane and Copper (Goldspot titles them 5.5 x 8.25), the Cross pen gift sets, and Rosewood (no Goldspot page). Note: Exaclair's 2026 catalog lists Gold, Copper and Titane (117811C/117812C/117814C) in the same Goalbook table at 6 x 8¼". Goldspot's own titles give a different size, so they stay out unless the owner decides otherwise.
- **Tracker check before the PR (Nov 29, 2026, ~11:30 PM ET):** `checker.check_store` on all 19 Goldspot Goalbook rows returned real statuses: 16 in stock, Midnight and Tangerine sold out. No "Couldn't check".
- **No false restocks:** the new rows' first check is a first observation and writes no change event.

### 2f. Rhodia in the FAQ and About shop lists (Nov 29, 2026, owner t2238s9987)

- **Asked by:** owner **t2238s9987**: "Add the Rhodia FAQ and About fix to #144, then merge".
- **Why:** after #143 went live, the homepage FAQ line ("Dot grid journaling: 14 shops, Archer and Olive (official), Leuchtturm1917 (official) and Scribbles That Matter (official).") and the About page's dot grid list named only the makers' own stores, so Rhodia was missing.
- **Change:** `dotgrid_names()` now adds "Rhodia (at independent shops)" after the maker stores. Rhodia is never marked "(official)", because we check it only at verified retailers (Atlas, Goldspot) and never on its own site. The same list also feeds the footer link list. The guides (best dot grid journals, holiday gift guide) were left alone, as asked.

## 3. Limited inks added after Inkvent (Nov 29, 2026; merged Nov 29, 10:45 PM ET)

- **Asked by:** owner **t2220u** ("and yes, obviously 4"). On the choice of inks, **t2225u**: "I defer to you on the inks," then **t2226u** "yes" to merge PR #142 (`db70899b884a57709f87fb919715a22658d7242e`, 10:45 PM ET).
- **Why:** the ink tracker was mostly Diamine Inkvent, which ends with the season. These four lines are limited or anniversary inks already in our discovery scan, at shop+brand pairs already on each brand's own dealer list (`inks.json` "brands"; research/inks-2026-11-21.md):
  1. Diamine 160th Anniversary inks, 6 colors, 75ml: Dromgoole's, Goldspot, Pen Boutique, Cult Pens.
  2. Sailor Manyo 5th Anniversary inks, 5 colors, limited: Yoseka, Wonder Pens, Cult Pens (3 colors).
  3. Sailor Compass Dipton Sheen inks, 3 colors, limited, 20ml: Dromgoole's, Pen Boutique.
  4. Robert Oster Holiday Season limited inks, 4 standard and 4 Shake 'n' Shimmy: Cult Pens.
- **Why we don't say "limited" for Diamine 160th:** the shops' pages call it "160th Anniversary" but none says "limited", so neither do we. Sailor and Robert Oster lines say "limited" because the shops' own titles do.
- **Homepage ink card fixed (Nov 29, 2026, owner t2232s9959):** the card read "Diamine Inkvent, Sailor Manyo and other limited inks, at shops on each brand's own dealer list.", which implied the Diamine 160th Anniversary inks are limited. It now reads "Diamine Inkvent, Sailor Manyo, Diamine 160th Anniversary and more, at shops on each brand's own dealer list." Each name matches a line in `inks.json` and in live `data/inks/stock.json` (Diamine Inkvent Calendar 2026 and Teal Edition; Sailor Manyo Takenoko, Kaki, Aka-Mai and 5th Anniversary; Diamine 160th Anniversary inks). "Dealer list" holds because `inks.json` tracks only shop+brand pairs on each brand's dealer list.
- **No false restocks:** a new listing's first check is a first observation and writes no change event, so it cannot trigger a drop alert. Verified after the merge: none of the 51 ink rows or 5 new Hobonichi rows appeared in `data/changes.json` or `data/inks/changes.json`.

## 4. Take Note: Original A6 (Japanese) removed (Nov 29, 2026)

- **Asked by:** owner **t2220u** ("Do shoring up 1 3, and 4"). Merged in PR #142 (t2226u).
- **Why:** the page returned HTTP 404 and had shown "Couldn't check" since it was added on Nov 23, 2026. Take Note's search, product sitemap and Hobonichi collection showed no Japanese Original A6 listing, so there was no correct replacement URL. The row was never in `data/changes.json`, so no history was lost. Take Note stays tracked for its other Hobonichi listings.

## 5. No Hobonichi rows at Goulet, Goldspot, Cult Pens or Lovenotebooks (Nov 29, 2026)

- **Asked by:** owner **t2220u** (shoring up item 3, thin shops).
- **Why not:** we track Hobonichi only at shops on Hobonichi's own 2027 stockist list, https://www.1101.com/store/techo/2027/placelist_en.json (read Nov 29, 2026). None of these four is on it. Present & Correct and Greenstar Paperie are, so they got Weeks Mega rows in PR #142 (Present & Correct: Canaria Yellow, Sea Glass, Midnight Blue; Greenstar: Sea Glass, Pink Sapphire). The four shops stay tracked for Leuchtturm1917 and inks.

## 6. Hobonichi April-start editions: on hold until near Feb 1, 2027

- **Asked by:** owner **t2220u**: "Hold two until were closer to that date."
- **Why:** Hobonichi's April-start editions (Japanese Original, Cousin and Weeks) go on sale Feb 1, 2027 at 11 AM JST, and shops won't have pages before then. Revisit in mid-to-late January 2027.
- Source: https://www.1101.com/store/techo/en/faq/articles/4889929315230.html
