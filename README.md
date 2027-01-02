# Stationery Drop Watch

Live at https://stationerydropwatch.com/. The home page is a hub for six restock trackers. The site checks 34 shops about every 30 minutes:

- **Hobonichi Techo 2027** (`/hobonichi-restock-tracker/`, plus per-product pages): Original A6, Cousin A5, the English Planner A6, HON, Weeks, Weeks Mega and covers at the Hobonichi shops in `stores.json`.
- **Dot grid journals** (`/dot-grid-journal-restock-tracker/`): Archer and Olive, Leuchtturm1917, Scribbles That Matter and Rhodia, size by size and color by color, plus Archer and Olive's dot grid refills. Notebook Therapy is listed as a link only. The tracker moved here on Nov 21, 2026. The old URL, `/archer-and-olive-dot-grid-journal/`, is now an Archer and Olive page that links to the tracker, and the old design pages under it 301 to the new ones. `/archer-and-olive-bullet-journal/` 301s to the Archer and Olive page.
- **Everyday notebooks** (`/everyday-notebooks/`): Leuchtturm1917, Rhodia, Archer and Olive, Hobonichi, Stalogy, Maruman Mnemosyne, Tomoe River, Sterling Ink, Aura Estelle, Wonderland 222, Nakabayashi Yu-Sari, Sakae Iroful and LIFE notebooks, plus Leuchtturm1917 2027 daily and weekly planners.
- **Field Notes** (`/field-notes-restock-tracker/`): Field Notes memo books, notebooks and planners pack by pack: Quarterly and limited editions, special series and the core line.
- **Indie Tomoe River planners** (`/tomoe-river-planners/`): 2027 planners on Tomoe River paper from Sterling Ink, TAKE A NOTE, Aura Estelle and Wonderland 222, plus authorized stockists.

- **Traveler's Company and MIDORI: removed Nov 19, 2026.** TRAVELER'S COMPANY USA asked us to remove both brands, and the owner approved. `/travelers-company-limited-edition/`, `/midori-md-limited-edition/` and the old Traveler's size guide URL now show the owner-approved notice (`TAKEDOWN_NOTICE` in `build_site.py`; do not edit its wording without the owner). The old item pages redirect to their brand's notice. Neither brand is checked, alerted, emailed or shown anywhere else.
- A new section is added in `SECTIONS` (`build_site.py`); until it has listings it shows only in the home page's "Coming to the tracker" box, which disappears when every section is live.

- **Limited-edition fountain pen ink** (`/limited-edition-fountain-pen-ink/`): limited, seasonal and shop-exclusive inks from Diamine, Sailor, Robert Oster, Jacques Herbin, Wearingeul and Ferris Wheel Press, only at shops on each brand's own dealer list (`inks.json` "brands"; see `research/inks-2026-11-21.md` in the owner's working copy). Every ink shop is already a shop in `stores.json`, so the site-wide shop count (distinct shop ids across `data/stock.json` and the public ink rows) only changes if a new shop is added. Pelikan, Colorverse, Lamy and Montblanc are left out until a dealer list verifies them. Milligram and every Designphil brand are never tracked.

- **Last day to order for Christmas delivery (2026)** (`/last-day-to-order-for-christmas-delivery-2026/`): a guide (in `GUIDES`, so it is listed on `/guides/`, the footer, the home Guides card and search). It lists only 2026 last-order dates that the shops themselves published, marks the rest of the tracked shops as not posted yet, and adds USPS, UPS and FedEx ship-by dates from the carriers' own pages, with source links. Dates were read from each page; they are not inferred.

- **Where to buy Diamine Inkvent 2026** (`/where-to-buy-diamine-inkvent-2026/`): a guide (in `GUIDES`, so it is listed on `/guides/`, the footer, the home Guides card and search). Statuses are live from the ink rows (`diamine-inkvent-2026`, `diamine-inkvent-teal-singles`); the 25 Teal ink names and types and Diamine's own page facts are a hand-entered snapshot in `content/inkvent_2026.json`. The guide shows no prices. Only shops on Diamine's retailer list. The signup box has Limited-edition inks pre-ticked (`signup_for(section="inks")`).

- **ADHD and neurodivergent journals** (`/adhd-neurodivergent-journals/`): a guide (in `GUIDES`, so it is listed on `/guides/`, the home Guides card and search). Owner-approved copy on picking an undated journal, brain dumps, evening wind-downs, trackers and dot grid, and coming back after skipped days. No prices and no Amazon links.

- **Monthly Restock Report** (`/reports/`, Issue #1 at `/reports/2026-11/`): a resource series, not a restock tracker and not in the top nav. Each issue is owner-approved copy rendered by `build_site.py`. Official brand stores and independent shops are shown as groups; individual independent shops are never ranked. The footer links to `/reports/`.

- **Lamy special and limited edition release calendar** (`/lamy-special-edition-release-calendar/`): a resource page, not a restock tracker (not in `NAV_TRACKERS` or the tracker count). Data is `lamy.json`, entered by hand from pages opened at the time; `build_site.py` renders it on every run. Upcoming pens move to Latest releases on their official date, or on the `first_listed` day when Lamy gave none; Latest shows the 20 newest, Older up to 50 more, the rest drop. Links go only to shops in `lamy.json` "shops" (each with authorization evidence) and to Lamy's US store as a link only. No script requests any shop for it; a stock status shows only when the existing checker already reports that exact URL. No Amazon or affiliate links; no signup box yet.

Pen stock and other paper are not tracked.

### IndexNow (`scripts/indexnow.py`)

After each production Cloudflare deploy, pages whose content changed are sent to IndexNow (Bing, Yandex and others share it). The key is public by design and is served at `/e17e837930352dd6bc6624c25bca8822.txt` (`site/`).

- The checker job runs `python scripts/indexnow.py fingerprint` after its data commit. It builds a copy of the repo with every checker-written value (statuses, prices, variant counts, check and restock times, the restock feed) set to one fixed value, then hashes each sitemap page's title, meta description, canonical and `<main>` without `<time>` elements. The hashes ship as `/data/indexnow-pages.json` (never committed).
- A stock or ink restock can publish the site mid-run, before that fingerprint step. Those publishes run `indexnow.py preserve`, which copies the live fingerprint file into the upload (or writes this build's fingerprints if the live file is already missing). Direct Upload replaces the whole site, so omitting the file would 404 the next Pages deploy's fetch.
- The deploy job reads the live copy of that file before uploading (`indexnow.py fetch`, with retries), then after a successful upload runs `indexnow.py ping`: new, changed and removed sitemap pages only, capped at 200, nothing sent when nothing changed. URLs and the HTTP status go to the workflow log. Neither step can fail the deploy. With no live file (the first deploy), that deploy is the baseline.
- Stock-only runs give identical hashes, so they never ping (checked against the last 40 commits on main: every `data:` commit gave 0 URLs except one that added the first check of new Robert Oster listings).
- Preview: `python3 scripts/indexnow.py ping --old A.json --new B.json --dry-run`.

### Ink tracker (`scripts/ink_tracker.py`)

The production checker groups stock and ink by shop. Up to 14 distinct shops can
be in progress, with at most 10 requests in flight. Waiting for a shop's next
permitted request leaves a slot free for another shop. The official feed and
shops with the most unique product pages start first. Each shop has one
session, clock, retry budget and cache. Both feeds retain catalog order.

For checkpoint scans, the longest mixed Shopify queue with at least 270 estimated
pages (distinct product pages plus currency) checks up to 40 planned ink rows
before stock, then finishes its ink rows after stock. Only one shop can do this.
It contributes ink coverage earlier, at the cost of later stock reads at that
shop and older readings for those inks. Other shops keep stock first. Prefixes
only prove coverage. They cannot nominate an alert. The scan writes ink
observations to runner temporary storage. The ink step validates and consumes them
without a second network pass. A missing or incomplete batch fails the ink step.
Daily discovery shares a retailer lock with the production check. The schedule,
25-second timeout, identity and 2.5-second minimum are unchanged. Longer applicable
Crawl-delay or numeric Request-rate intervals can slow or pause a shop.

    python3 scripts/ink_tracker.py check      # standalone ink scan only
    python3 scripts/ink_tracker.py discover   # daily (ink-discovery.yml): data/inks/discovery.json, pending.json, new_finds.json
    python3 scripts/ink_tracker.py approve <find_id> --ink <ink_id> [--name "..."] [--color "..."]

- Public ink stock (`site/data/inks/stock.json`) uses the same catalog eligibility filter as the HTML pages. Public ink changes (`site/data/inks/changes.json`) keep non-hidden historical events, including listings that later left the catalog. That history is intentional and is not an active listing.
- Statuses use the same polite fetcher and rules as `checker.py`. An unavailable product in the shop's own coming-soon collection (`inks.json` "coming_soon_collections") is "Not yet on sale", not sold out; available products in a pre-order collection are "Preorder". If that collection can't be read, the row is "Couldn't check".
- Ink changes go to `data/inks/changes.json`. `new_in_stock.py` (the drop-alert webhook) reads it too and adds new flips to in_stock to the ping with `tracker: "inks"` and `section: "inks"`, so the alert routine can email the Limited-edition inks list. A listing's first check never counts as a change, and hidden (pending) rows never alert.
- Discovery reads each verified shop's public `/products.json`. A shop's first scan is a baseline (remembered, not reported) apart from coming-soon or preorder items. After that, each new limited ink match becomes a pending find: it is checked from the next run, carries `"hidden": true`, and never renders. `data/inks/new_finds.json` lists that run's finds and a plain-text `note`; the note is empty on days with no finds. Nothing is sent from here.
- Owner approval: `approve` moves a find into `inks.json`; it shows on the page after the next check.
- The approval records the previous ink scan and whether it already had a hidden row. Until the first completed scan, the saved observation must match that approval exactly. A held scan leaves the approval pending for the next scan. The first completed scan must include the newly approved row.
- For a new stock listing, include its first real observation as usual. If a reviewed addition is awaiting that observation, list its exact URL, shop, canonical ID, variant and previous full scan timestamp in `FIRST_STOCK_CHECK` in `tests/reviewed_urls.py`. This only covers that prior snapshot. A future missing row still fails validation. Keep the URL verification step for all additions.
- Retirement: an ink whose every listing has been sold out for 60 days is moved to `data/inks/retired.json`, stops being checked, and is listed under "No longer tracked".

    python3 scripts/checker.py      # polite stock check -> data/stock.json, data/changes.json
    python3 scripts/build_site.py   # renders site/ from stores.json + data/ + content/
    cd site && python3 -m http.server 8000

- `stores.json`: tracked retailers and product URLs (first built by build_stores.py, now edited by hand). A product with a Leuchtturm1917, Archer and Olive, Scribbles That Matter or Notebook Therapy canonical (or a store with a `"brand"`) is dot grid; the rest are Hobonichi. The checker copies `section` into `data/stock.json` and `data/changes.json`, so alerts can link the right page. A section page is built only once it has listings.
- Link-only shops: a store with `"link_only": true` (Blesket, Milligram, Kinokuniya USA, Kinokuniya Singapore, and Notebook Therapy, until each gives written permission) is never requested. JetPens is `platform: "blocked"` and is listed the same way. The checker skips these shops and a network guard (`GuardedSession`) refuses any request to a link-only host, ink discovery skips it, and `new_in_stock.py` and `build_site.py` drop its rows and events. Its listings render as plain links with a neutral "Link only" label. To turn a shop back on, delete its `link_only` and `link_only_reason` lines in `stores.json`. `COUNT_LINK_ONLY_IN_SHOP_TOTALS` in `scripts/build_site.py` decides whether link-only shops are included in the "N shops" copy. Since Nov 23, 2026 it is False: the number is `N_STORES` (distinct shop ids in `data/stock.json` plus the public ink rows), not a fixed figure in the templates. With the data in this repo that count is 34 (ARCH Art Supplies added Dec 21, 2026; Sterling Ink, TAKE A NOTE, Aura Estelle and Wonderland 222 added Dec 26, 2026), which is what the live site shows. Hunter Paper Co (UK), Zakka Joy, ColorSwatch and Greenstar Paperie (US) were added on Hobonichi only that day; all four are on Hobonichi's official 2027 retailer list.
- `content/editor_picks.json`: the "From the editor" house ad. Add another object to `books` to show a second book.
- TODOs: grep for `TODO` / `data-todo` (newsletter form action).
- The checker only reports what stores return. Failed checks show as "Couldn't check" and are never guessed.
- Dead links (Dec 2026). A Shopify listing whose page and `.js` both return 404/410 keeps `status: "unknown"` (so every page still says "Couldn't check" and no restock email, recap or change event can treat it as news) and gains `gone: true`, `first_seen_gone` and, from the second gone run in a row, `gone_confirmed: true` in `data/stock.json`. A confirmed row is written to `data/dead-links.json` (never published, like `robots-blocks.json`) with a `pending` event, a `::warning::` line in the checker log, and up to 5 candidate replacement URLs found in the same shop's own product feed by JAN/SKU or design name (each with its title, availability and an "edition differs" / "size differs" flag). Candidates are suggestions: nothing is swapped without the owner's yes. The daily `qa/site_health.py` run reports open entries as `dead_links`. An entry clears itself when the listing answers again or is removed from `stores.json`.
- Run `python scripts/review_listings.py` to review the local stock and dead-link records offline. The JSON lists each unknown row once, groups the causes, and separates weak suggestions from identifiers worth checking by hand. A tracked variant needs its original ID in the shop catalog and in the suggested URL. A replacement still needs verification and owner approval. The report does not change listings or history.
- When the checker already reads a Shopify product page after an endpoint fails, it can use a JSON-LD Product with the exact product URL and matching Offer URL. A tracked option needs its own variant URL. Conflicting or unrelated offers stay unknown. The checker skips this fallback after HTTP 401, 403, 429 or 503.
- Gate for new listings: `python3 scripts/verify_new_listings.py [--base-ref origin/main] [--all]` checks every URL added to `stores.json` (compared with the base ref) answers 200 on its Shopify `.js` (or its page, for 1101.com); 404/410 or a non-product 200 fails, timeouts/403/429/5xx after 3 tries and robots.txt blocks are warnings, link-only shops are never requested. `.github/workflows/verify-new-listings.yml` runs it on pull requests that touch `stores.json`, and `build_stores.py` refuses to write `stores.json` with a listing that is not live.
- Restock times and last-check times are stored as ISO timestamps and rendered as Eastern Time. `site/assets/local-time.js` rewrites `time.time-instant` into the visitor's time zone and names that zone. If the browser cannot, the Eastern Time label stays. Guide dates and the 2027 calendar dates are not rewritten.

## SEO

- Prices: for Shopify listings the checker also stores `price_cents` (integer cents, from the same `.js` product data; `price_max_cents` too when the product's variants are priced differently) with `currency: "USD"`, but only when the shop's public `/meta.json` says it sells in USD. Other shops, Hobonichi's own store and failed `/meta.json` reads get no price fields. No page shows them now: the holiday gift guide and the Inkvent guide carry no prices (owner decision Dec 10, 2026; `tests/test_guides_no_prices.py` guards it).
- `build_site.py` also writes one restock page per product group (`GROUPS`): `site/<slug>/index.html`, e.g. `hobonichi-weeks-2027/`. Statuses are exactly what `data/stock.json` says.
- Every page gets a canonical URL, Open Graph/Twitter tags with a share image and alt text (`assets/brand/og-image.png` as the site-wide default, covering all four trackers with Clip, and `assets/brand/og-dotgrid.png` for the dot grid page, both made by `scripts/brand/make_og.py`) and JSON-LD (WebSite + FAQPage on home, BreadcrumbList + ItemList of tracked listings on product pages). The Weeks family page leaves that ItemList off: the same names and URLs are already in the tables. No Product markup: we have no prices or ratings to put in it. The default card (`og-image.png`) prints "We check N shops for you" with the site-wide total at the time it was made; `make_og.py` records N in `og-image.json`, the alt text repeats it, and the build prints a warning when it no longer matches `N_STORES` (re-run `make_og.py`). Hobonichi-only totals in page copy come from `N_SEC["hobonichi"]`. The site-wide total (`N_STORES`) is the number of distinct `store_id` values in `data/stock.json`, not the sum of the section counts. The home eyebrow counts restock trackers only (`NAV_TRACKERS`); the 2027 calendar, guides, and shop stay in the rest of the nav.
- `site/sitemap.xml` (lastmod = last status change on that page, or `CONTENT_LASTMOD` if the copy changed more recently; redirects are left out) and `site/robots.txt` are regenerated on every build, so the scheduled workflow keeps them current.
- The site is served at the root of the custom domain https://stationerydropwatch.com/, so `robots.txt` (which points at `/sitemap.xml`) is read by crawlers.

## Hosting (Cloudflare Pages)

The Cloudflare Worker `dropwatch-checker-trigger` in `infra/checker-trigger/` is the only automatic stock check timer. At :17 and :47 each hour it dispatches `.github/workflows/check-and-deploy.yml` on `main` through `workflow_dispatch`. A second GitHub cron can arrive late and add an extra check to the shared publication queue. If automatic checks stop, inspect the Worker cron, dispatch status and token binding before considering a manual check. Confirm there is no pending or active check first.

A push to `main` does not check stock: it rebuilds `site/` from the committed data files and uploads that artifact, without committing `data/stock.json` or `data/changes.json` or sending drop alerts. The checker still commits `data/` and `site/` only when a status changed. That commit is pushed with the Actions `GITHUB_TOKEN`, which does not start `on: push` workflows. `.github/workflows/cloudflare-pages.yml` deploys the artifact from a successful run of either kind to Cloudflare Pages. GitHub Pages is not the host.

Custom domain: `stationerydropwatch.com` (Cloudflare Pages). No `site/CNAME` file is shipped. Local links are root-relative (`/assets/...`), so the site must be served from a domain root.

The trigger Worker reads `GITHUB_TOKEN` from a secret binding (`secret_text`). The value is not in the repo. From `infra/checker-trigger/`:

    npx wrangler secret put GITHUB_TOKEN

Email-preference management links (`/api/email-prefs?token=`) carry a random 32-byte hex reference. The subscriber email, expiry, and nonce live in Cloudflare KV under `prefs:<token>` with a TTL of 1 day. The Pages minting helper and the Python CLI both cap custom lifetimes at 86,400 seconds. After a confirmed change, the `ManageLinkLimiter` Durable Object stores a used-link marker on an object named by the random nonce, and the KV binding deletes `prefs:<token>`. The marker holds only the token expiry time. An alarm removes it at that expiry. Bind the KV namespace to the Pages project as `PREFS_TOKENS` (or reuse `PREFS_NONCES`). Pages Functions fail closed if the KV binding, `PREFS_TOKEN_SECRET`, or `MANAGE_LINK_LIMITER` is missing, or if a KV or Durable Object call throws or times out. `scripts/mint_prefs_token.py` can still write the same manage-token KV record over the Cloudflare API, reads it back, and exits non-zero if `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, or `PREFS_KV_NAMESPACE_ID` is unset or the write/read-back fails. Do not put a subscriber email in a management URL. Cadence-purpose tokens are no longer minted or accepted.

### Publication lag alarm

[Publication lag alarm](.github/workflows/publication-lag.yml) reads the public [stock](https://stationerydropwatch.com/data/stock.json) and [ink](https://stationerydropwatch.com/data/inks/stock.json) feeds outside the production queue. It runs when a checker dispatch is requested on `main` and again on unsuccessful completion. Successful completions skip the extra probe. After separate activation, the [alarm Worker](infra/publication-alarm-trigger/README.md) requests a probe every ten minutes, even if checker dispatches stop. GitHub's :07 and :37 schedule remains a fallback and can run late. None of these probes starts a stock check.

The read-only probe checks both feeds again after 10 seconds if needed, retrying only affected feeds. **Publication lag** means a verified `run_finished` time is at least 75 minutes old. **Could not verify** means a feed remained unreachable or invalid. The two jobs share a monitor-only concurrency group, so observations and issue updates cannot overlap. Only the reporting job gets `issues: write` and `actions: read`. It receives fixed feed status codes and never copies API or feed responses into issues.

The reporter also checks for a stock checker request, even when both feeds are fresh. After a five-minute grace period it [reads the checker workflow history](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-workflow) on `main` for the latest due :17 or :47 UTC slot. It retries a negative or uncertain read once after ten seconds. **No on-time request** means no matching request arrived during that five-minute window. **Could not verify** means GitHub history could not be confirmed. The run summary names the slot. The checker result is independent of request timing and feed age.

Every probe looks back through up to eight recent checker dispatches on `main`, including the timer probes if a completion notification was missed. A failed, cancelled or timed-out run can raise an alarm immediately, even within the five-minute request window. New queued requests, push rebuilds and successful runs that skipped publication cannot clear that failure. Recovery requires a successful dispatch with a confirmed live upload. Incomplete evidence or no decisive outcome in those eight dispatches reports **Could not verify** after one retry.

- **New incident.** The monitor mentions `@Excelsior88` once in a new public GitHub issue and fails the run to trigger normal Actions failure notifications. Updates and recovery do not repeat the mention.
- **Ongoing incident.** Look for the open bot issue and check the run summary. A green reporting job can mean an incident is still open. A change in either feed, the checker request or its result updates that issue in place. Identical results cause no writes or additional failure alerts.
- **Recovery.** When both feeds are verified fresh, the latest due request is confirmed and the checker result confirms publication, the monitor records recovery and closes the issue in one update. A later outage opens a new issue.
- **Reporting failure.** If GitHub cannot confirm the issue operation, the job fails. Check the issue list before taking action. If only the failed reporter runs again, it checks both public feeds before the step that receives the issue token and reads checker history again in that step. Missing retry results cannot reuse older observations. A bot issue with the reserved title prefix and a missing marker requires manual review. The monitor stops before writing in that case or if 500 open bot issues prevent a complete lookup.

After rollout, verify a normal dispatch probe and a separate timer run. Verify the operator’s Actions failure and direct mention notification settings. On the first genuine outage, confirm receipt of the mention. The monitor sends no periodic reminders. Both signals depend on GitHub. [Scheduled workflows](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) can be disabled after 60 days of inactivity in public repositories. Check the timer again after any extended pause.

If the snapshot on `main` is newer, check queue wait, publication holds and the latest successful **Deploy (Direct Upload)** step. Compare the [served build](https://stationerydropwatch.com/data/build-source.json) and both public timestamps. Otherwise also check Worker dispatches and checker results. Timestamp-only updates can publish without a commit. A fresh public feed passes the age check even if the commit is old. It cannot clear a missing checker request. The alarm never dispatches checks, publishes data or replays alerts.

### Management-link requests on Cloudflare Pages

Before enabling the request form, deploy the private limiter Worker to the same account as Pages. From `infra/manage-link-limiter/`, run `npx wrangler deploy`. The migration creates the SQLite-backed `ManageLinkLimiter` Durable Object class. This Worker needs no public route or secrets. The Pages workflow does not deploy it.

In the Pages project, add a Durable Object binding named `MANAGE_LINK_LIMITER` pointing to `ManageLinkLimiter` in `sdw-manage-link-limiter`. Configure `KIT_API_KEY`, `TURNSTILE_SECRET`, `PREFS_TOKEN_SECRET`, the token KV binding above, `CF_EMAIL_API_TOKEN` (Email Sending only), `CF_ACCOUNT_ID` (or `CLOUDFLARE_ACCOUNT_ID`), and `MANAGE_EMAIL_FROM` (bare address on the onboarded sending domain). Redeploy Pages after binding changes. Use separate resources and credentials for preview testing.

The function selects a limiter object by HMAC of the normalized address and reserves a slot before looking up the subscriber. At most three requests per address are admitted in a rolling hour. Over-limit requests receive the normal generic reply. Used-link markers use a separate object name (`used:` plus the random nonce) so they do not share limiter state. A missing, unavailable, or hanging limiter prevents new sends and management-link opens or saves with HTTP 503. Verify delivery to an owner-controlled inbox after setup.

**Deploy the updated Worker first**, even if the binding already exists. Its successful responses include `X-SDW-Link-Result` with `reserved`, `unused`, or `consumed` for the corresponding operation. Updated Pages Functions reject a bare 204 with HTTP 503 and use an internal PUT for claims so older Workers reject the operation before modifying state. The new Worker also accepts the previous POST during rollout. If a link expires during a save, the Worker returns 410 and Pages shows the expired-link message. Missing limiter bindings are recorded in the token KV namespace when available, using the same 30-day failure records as runtime errors.

### Publication timing

The production checker holds one queue slot through the final Pages upload.
After tests and the checker succeed on main, it calls the local Pages workflow
with the immutable artifact ID from this attempt. There is no second scheduled
publisher. A diagnostic, blocked check or absent artifact cannot publish.
A failed-job-only retry cannot promote a previous attempt's artifact. Inspect
the live build before considering a retry. Use the next normal validated check
for fresh observations. The existing Pages project must already exist.

In the checker run, inspect **publish / deploy** and **Deploy (Direct Upload)**.
The following step compares the live build record and both feeds to the uploaded
files. Two consecutive complete matches three seconds apart confirm publication.
A mismatch or failed read resets the count. Reads back off for up to two minutes.
IndexNow still evaluates changed pages after a successful Direct Upload if the
CDN check fails. Skipped, superseded, failed or cancelled uploads do not qualify.
The summary records both feed ages at confirmation. A check-to-live age over five
minutes warns on normal scans. A failed confirmation fails the job and never
repeats the upload or sends any alert. An upload can have succeeded even when
confirmation fails. A skipped upload is never proof of recovery.

#### Stock alerts during a scan

On a normal main dispatch the checker runs once in a separate working directory.
Only complete, healthy shops can nominate new stock alerts. The first batch
waits at least five seconds and can grow while the safety checks run. There is
at most one checkpoint in the first 12 minutes. Late batches, unfinished shops,
ink and prior retries use the usual full-scan path. Both feeds share the
shop schedule above, with no second scan or additional dispatch.

Before saving or uploading, apply the full mass-block thresholds to the worst
possible outcome. Count every unobserved, paused or unreadable listing as
unknown. Hold if more than half of stock or more than 80% of ink is unknown.
For either feed with at least 100 unknown listings, stricter limits apply
(30% for stock, 25% for ink). Hidden pending inks count in the plan. Each shop
reports progress every ten listings. A complete result replaces that shop's
progress. No listing counts twice. If either threshold cannot be proved in
time, the normal scan takes over. Both normal mass-block checks still run.

The checkpoint replaces only verified restock rows. Require exact catalog
membership and match the live stock, history, ink and ink history. Keep the
last full-pass timestamps and put the newer times on the changed rows. The
temporary build record has `stock_checkpoint: true` and a run/attempt marker.
It does not count as a cycle, reset the lag alarm or trigger IndexNow.

The foreground job checks the tested revision and unchanged main, then saves
the stock delta, history and original pending IDs in one data commit. Only
after a successful upload and matching live changes and stock does it call
the webhook. An acknowledgement retires those IDs. Failed attempts retain
the same IDs and retry limits. The full scan must reproduce each event once.

**Recovery after a worker or publication failure**

Before Direct Upload, pin the previous complete Pages production deployment.
Require its build source to match the tested code and recheck its public
build and four data files. If Pages cannot verify that target, skip the
checkpoint upload. The full scan still runs. The upload records the pin
in its Pages deployment metadata so recovery survives loss of the scanner.

A separate job under the same publication lock checks for a stranded
checkpoint after the normal publish job finishes or is skipped. It can only
[restore the pinned Pages deployment](https://developers.cloudflare.com/pages/configuration/rollbacks/)
when the current production marker, source, public build and workflow attempt
all match. A replacement deployment takes precedence. Recovery verifies
the restored build, both feeds and both histories. It leaves Git observations,
alert IDs, receipts and retry counts intact. The next normal scan reconciles
them. Push rebuilds cannot promote an incomplete stock file.

A restoration leaves the run red. If the provider response is ambiguous,
verification fails or the workflow itself is cancelled, inspect the production
deployment, build record, both feeds and both histories before intervening.
Never repeat a rollback blindly. Recovery needs the project's existing Pages
read and deploy access. No alert or Git write credentials go to this job.

For a real event, compare the oldest observation age at the `live` and
`accepted` log entries with the sender outcome separately. Webhook acceptance
does not establish email delivery. If the checkpoint is refused, inspect the
full scan and pending queue before considering any intervention. Never replay
an event just because a step failed.

#### If Direct Upload succeeds but confirmation fails

Manually check the public site before any retry. Use the artifact ID from this
attempt and the **Deploy (Direct Upload)** log. A successful upload can take
time to appear on all three public URLs.

1. Compare the [live build](https://stationerydropwatch.com/data/build-source.json)
   with the artifact's `data/build-source.json`. Check both `sha` and `tested_sha`.
2. Refresh [stock](https://stationerydropwatch.com/data/stock.json) and
   [ink](https://stationerydropwatch.com/data/inks/stock.json) without the browser
   cache. Compare each `run_finished` and the complete JSON with the artifact.
   Timestamp-only updates can share a commit.
3. If all three match, record that confirmation lagged. If a newer verified
   upload is live, keep it. In either case, do not redeploy. For a missing,
   mixed or older result, record the run URL, revisions and both timestamps,
   report the discrepancy and follow the next normal validated check. Never
   force an upload, reuse the old artifact or replay alerts to clear a failure.
