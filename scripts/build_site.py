#!/usr/bin/env python3
"""Build the static site in site/ from stores.json, data/*.json and content/*.json.
Never invents data: every status shown comes from data/stock.json written by checker.py.
A recent-restock row keeps the historical event time, and its status is the latest check."""
import json, html, os, re, datetime as dt, shutil, hashlib, sys, collections
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog  # noqa: E402
from restock_rule import BUYABLE, NOT_BUYABLE, is_restock_event  # noqa: E402  # SDW-11 shared rule

ROOT = Path(__file__).resolve().parent.parent
SITE = Path(os.environ["DROPWATCH_SITE_OUT"]) if os.environ.get("DROPWATCH_SITE_OUT") else ROOT / "site"  # draft builds write elsewhere
ET = ZoneInfo("America/New_York")
DETROIT = ZoneInfo("America/Detroit")
E = html.escape

# Links that go into page data and data/search-index.json must be https:// or a same-site path ("/x", never "//host").
# site/assets/app.js applies the same rule (safeHref) when it renders them; this catches bad store data at build time.
_SAFE_HREF = re.compile(r"^(?:https://|/(?![/\\]))", re.I)


def safe_href(url, where=""):
    """Return url if it is https:// or a same-site path, else "#" with a build warning (never fail the 30-minute build)."""
    u = str(url or "").strip()
    if _SAFE_HREF.match(u):
        return u
    print(f"WARNING: unsafe link replaced with '#'{' (' + where + ')' if where else ''}: {u[:120]!r}")
    return "#"

# Amazon links on this site are only for the owner's own KDP planners and journals.
# Clickable links use the owner's Amazon Associates tag. JSON-LD keeps the canonical /dp/<ASIN> URL.
AMAZON_ASSOCIATE_TAG = "sdwbooks-20"
AMAZON_ASSOCIATE_DISCLOSURE = "As an Amazon Associate I earn from qualifying purchases."
AFFILIATE_POLICY = (
    "Tracked third-party stationery store links on Stationery Drop Watch do not use affiliate links. "
    "Links to our own KDP books and planners on Amazon use our Amazon Associates tag (sdwbooks-20), "
    "so we earn a small commission on qualifying purchases of our own books at no extra cost."
)
_ASIN = re.compile(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})")

def own_amazon_canonical(url):
    """Canonical amazon.com/dp/<ASIN> URL with no tag or ref params."""
    m = _ASIN.search(url)
    return f"https://www.amazon.com/dp/{m.group(1)}" if m else url.split("?")[0]

def own_amazon_link(url):
    """Canonical amazon.com/dp/<ASIN> URL with the owner's Associates tag."""
    base = own_amazon_canonical(url)
    if "/dp/" not in base:
        return base
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}tag={AMAZON_ASSOCIATE_TAG}"

def amazon_associate_note():
    """Required Amazon Associates disclosure, in the site's muted note style."""
    return f'<p class="muted small">{AMAZON_ASSOCIATE_DISCLOSURE}</p>'

stores = json.loads((ROOT / "stores.json").read_text())
PUBLIC_STOCK_DROP = ("error", "available_variants", "total_variants", "status_held", "status_before_gone")

# Never promote arbitrary diagnostics or new internal fields to a visitor feed.
PUBLIC_LISTING = frozenset("""
    store_id store canonical label type url section title checked_at first_seen status
    status_since method gone first_seen_gone gone_confirmed official_note price_cents
    price_max_cents currency robots_paused last_successful_at
""".split())
PUBLIC_INK = PUBLIC_LISTING | {"ink_id", "ink", "brand", "color", "available_variants", "total_variants"}
PUBLIC_EVENT = frozenset("at from to store_id store label url section ink_id hidden".split())


def project(record, fields):
    return {k: v for k, v in record.items() if k in fields}


def public_snapshot(raw, products, fields):
    out = project(raw, {"run_started", "run_finished", "not_checked", "link_only"})
    out["products"] = [project(row, fields) for row in products]
    out["summary"] = catalog.recount(out["products"])
    return out


def public_stock(raw, stores_cfg=None):
    stores_cfg = stores_cfg or stores
    products = catalog.filter_stock_rows(raw.get("products") or [], stores_cfg)
    return public_snapshot(raw, products, PUBLIC_LISTING)


def align_for_build(public, path):
    from observation_times import align_times, DeployRefused
    try:
        if align_times(public, path):
            print(f"Using verified observation times from {path}")
    except DeployRefused:
        print(f"::warning::Unable to refresh {path}. The final freshness check still applies.")


USE_LIVE_TIMES = os.environ.get("SDW_CODE_REBUILD") == "1"
stock = json.loads((ROOT / "data/stock.json").read_text())
if USE_LIVE_TIMES:
    _published_stock = public_stock(stock)
    align_for_build(_published_stock, "/data/stock.json")
    stock.update({k: _published_stock[k] for k in ("run_started", "run_finished")})
    for row, published in zip(catalog.filter_stock_rows(stock["products"], stores), _published_stock["products"]):
        if "checked_at" in published:
            row["checked_at"] = published["checked_at"]
changes = json.loads((ROOT / "data/changes.json").read_text())
picks = json.loads((ROOT / "content/editor_picks.json").read_text())

# Some shops put an availability phrase in the product or variant title ("In Stock - Ships Now",
# "Preorder Only - Ships Mid February", "... In Stock", "[SOLD OUT]"). Our status column already says
# that, and a stale phrase can contradict it, so pages show the title without it. A ship date stays.
# Display only: the status, the row keys and the stock matching never read this cleaned title.
# The raw data files keep the shop's exact title.
_TITLE_STATUS = (
    (re.compile(r"^\s*PREVIEW\s*[-\u2013\u2014:|]\s*", re.I), ""),  # Wonder Pens leaves "PREVIEW - " on titles after launch
    (re.compile(r"\s*[/|-]?\s*In Stock\s*-\s*Ships Now\b", re.I), ""),
    (re.compile(r"\bPre-?order Only - (Ships [^/]+)", re.I), r"\1"),
    (re.compile(r"\s*\[(?:SOLD OUT|PRE-?ORDER|IN STOCK)\]", re.I), ""),
    (re.compile(r"\s*[/|-]?\s*Pre-?order\s*$", re.I), ""),
    (re.compile(r"\s+-?\s*In Stock\s*$", re.I), ""),
    (re.compile(r"\s*\u263e"), ""),  # Notebook Therapy's decorative crescent moon in its titles
    # Archer and Olive's own variant title says "192 Pags" (checked on their product .js, Dec 14, 2026).
    # The checker matches the row by variant id and then stores that shop title, so the pages correct
    # it here. data/stock.json and stores.json keep the shop's wording except the two source_title typos
    # fixed to "192 Pages", which the checker does not match on.
    (re.compile(r"\b192 Pags\b"), "192 Pages"),
    # Sterling Ink's shop title uses "Weeks Size"; the public site bans that phrase as a Hobonichi fit claim.
    (re.compile(r"\bWeeks Size\b"), "Weeks-size"),
)
def display_title(t):
    for rx, rep in _TITLE_STATUS:
        t = rx.sub(rep, t)
    return t.strip()
for _p in stock["products"]:
    if _p.get("title"):
        _p["title"] = display_title(_p["title"])

# Traveler's Company and MIDORI were removed on Nov 19, 2026, at TRAVELER'S COMPANY USA's request (owner
# approved). Their old URLs show TAKEDOWN_NOTICE instead. Rows left in data/ from before the removal, and any row
# whose URL is no longer in stores.json, never reach a page, a restock feed or the site/data copies.
TAKEDOWN_SECTIONS = catalog.TAKEDOWN_SECTIONS
TAKEDOWN_STORES = catalog.TAKEDOWN_STORES  # the two brands' own stores
_TRACKED_URLS = catalog.tracked_urls(stores)

def taken_down(r):
    return r.get("section") in TAKEDOWN_SECTIONS or r.get("store_id") in TAKEDOWN_STORES or r.get("url") not in _TRACKED_URLS

stock["products"] = catalog.filter_stock_rows(stock["products"], stores)
changes = catalog.filter_stock_rows(changes, stores)
stock["summary"] = catalog.recount(stock["products"])

# Link-only shops ("link_only": true in stores.json; permission to check stock is pending). The checker never requests
# them. Their listings stay on the site as plain links to the shop's own product page: no status, no "last checked", no
# stock counts, no restock events. Rows or events for them still sitting in data/ from before the switch are dropped
# here too, so no page, feed or site/data copy shows them. To turn a shop back on, delete its "link_only" lines in
# stores.json: nothing in this file changes.
LINK_ONLY = {s["id"] for s in stores["stores"] if s.get("link_only")}
stock["products"] = [p for p in stock["products"] if p.get("store_id") not in LINK_ONLY]
changes = [c for c in changes if c.get("store_id") not in LINK_ONLY]
LINK_ROWS = [dict(store_id=s["id"], store=s["name"], canonical=p.get("canonical"), label=p["label"], type=p["type"], url=p["url"],
                  status="link_only", title=display_title(p.get("source_title") or ""),
                  **({"section": p["section"]} if p.get("section") else {}))
             for s in stores["stores"] if s.get("link_only") for p in s["products"]]
LINK_LABEL = "Link only"
MORE_INFO_LABEL = "More Information"
MORE_INFO_HREF = "/transparency/"

GONE_LABEL = "Listing unavailable · under review"


def listing_gone(listing):
    """True when the checker confirmed the product page is gone (SDW-13). Never invents sold_out."""
    return bool(listing.get("gone_confirmed") or listing.get("gc"))


def display_status(listing):
    """Visitor-facing status key for badges and filters. gone_confirmed stays distinct from sold_out."""
    if listing_gone(listing):
        return "gone_confirmed"
    return listing.get("status") or listing.get("st") or ""


def listing_link(url, label, status, css=""):
    """Keep historical labels readable when the shop no longer has a destination."""
    attr = f' class="{E(css)}"' if css else ""
    if status == "gone_confirmed":
        return f'<span{attr}>{E(label)}</span>'
    return f'<a{attr} href="{E(url)}" rel="noopener" target="_blank">{E(label)}</a>'


def listing_item_list(name, rows):
    """Number the remaining shop destinations in the page's display order."""
    linked = [row for row in rows if not listing_gone(row)]
    return {"@context": "https://schema.org", "@type": "ItemList", "name": name,
            "numberOfItems": len(linked), "itemListElement": [
                {"@type": "ListItem", "position": i, "name": f"{r.get('title') or r['label']} at {r['store']}",
                 "url": r["url"]} for i, r in enumerate(linked, 1)]}


def status_badge(st, gone_confirmed=False):
    """Status pill. A link-only pill gets a "More Information" link to /transparency/ immediately to its left
    (owner t1866u, Nov 23, 2026). app.js statusBadge() does the same for rows it renders in the browser.
    Confirmed-gone listings (SDW-13) show an under-review state instead of "Couldn't check" or sold_out."""
    if gone_confirmed or st == "gone_confirmed":
        return f'<span class="badge gone_confirmed">{GONE_LABEL}</span>'
    if st == "link_only":
        return (f'<span class="lo-wrap"><a class="more-info" href="{MORE_INFO_HREF}" aria-label="More information about link-only listings (Transparency page)">{MORE_INFO_LABEL}</a>'
                f'<span class="badge link_only">{LINK_LABEL}</span></span>')
    return f'<span class="badge {E(st)}">{STATUS.get(st, LINK_LABEL)}</span>'
LINK_HINT = "Check stock at the shop"
# One switch for the shop totals. False (Nov 23, 2026, owner t1796u) counts only shops the checker
# actually requests, so link-only shops are never in "N shops" (N_STORES, from data/stock.json and the ink rows).
# They still show on the trackers with their "Link only" label.
COUNT_LINK_ONLY_IN_SHOP_TOTALS = False

# Limited-edition ink tracker (scripts/ink_tracker.py). Its rows live in data/inks/, apart from stock.json, so
# they never reach the Hobonichi or dot grid pages, the restock feeds or the drop-alert webhook. A page shows
# only rows of inks listed in inks.json (owner-approved). Pending finds ("hidden": true) never render.
INK_CFG = json.loads((ROOT / "inks.json").read_text()) if (ROOT / "inks.json").exists() else {"brands": {}, "inks": []}
def _ink_load(name, default):
    f = ROOT / "data/inks" / name
    return json.loads(f.read_text()) if f.exists() else default
INK_STOCK = _ink_load("stock.json", {"products": [], "run_started": None, "run_finished": None})
INK_CARRIED = os.environ.get("SDW_INK_CARRIED") == "1"
if USE_LIVE_TIMES or INK_CARRIED:
    _rows = catalog.filter_ink_rows(INK_STOCK["products"], stores, INK_CFG)
    _published_ink = public_snapshot(INK_STOCK, _rows, PUBLIC_INK)
    align_for_build(_published_ink, "/data/inks/stock.json")
    INK_STOCK.update({k: _published_ink[k] for k in ("run_started", "run_finished")})
    for _original, _published in zip(_rows, _published_ink["products"]):
        if "checked_at" in _published:
            _original["checked_at"] = _published["checked_at"]
INKS = {i["id"]: i for i in INK_CFG["inks"]}
_INK_URLS = {l["url"] for i in INK_CFG["inks"] for l in i["listings"]}
_STORE_IDS = {x["id"] for x in stores["stores"]}
def _ink_public(r):
    return catalog.ink_row_eligible(r, stores, INK_CFG)
for _r in INK_STOCK["products"]:
    if _r.get("title"):
        _r["title"] = display_title(_r["title"])
INK_ROWS = [r for r in INK_STOCK["products"] if _ink_public(r)]
INK_CHANGES = [c for c in _ink_load("changes.json", []) if _ink_public(c)]
INK_RETIRED = {k: v for k, v in _ink_load("retired.json", {}).items() if k in INKS}
INK_SLUG = "limited-edition-fountain-pen-ink"
INK_NAV = "Limited inks"
INK_LIVE = bool(INK_ROWS)

def ink_delay_message():
    if not INK_CARRIED:
        return ""
    # Early stock updates reuse the previous ink feed while the scan continues.
    # The complete scan replaces the private checkpoint marker.
    if "checkpoint_shops" in stock:
        return "Ink results are pending for this update."
    return "The latest ink check failed."

def ink_delay_notice():
    message = ink_delay_message()
    if not message:
        return ""
    return (f'<p class="muted" role="status">{message} '
            f'Ink availability was last checked {time_tag(INK_STOCK["run_finished"])}. '
            'Confirm availability at the shop.</p>')

# Lamy special and limited edition release calendar (lamy.json, owner-approved design Nov 23, 2026). A resource page, not a
# restock tracker: it is not in NAV_TRACKERS or the tracker count, and no script requests any shop for it. Pens, dates,
# sources and shop URLs are entered by hand from pages someone opened. A stock status shows only when the existing checker
# already reports that exact URL (data/stock.json or the ink rows); otherwise the shop is a plain link with no status.
# Only shops listed in lamy.json "shops" (each with authorization evidence) may be linked. No Amazon or affiliate links.
LAMY_CFG = json.loads((ROOT / "lamy.json").read_text()) if (ROOT / "lamy.json").exists() else {"pens": [], "shops": {}}
LAMY_SLUG = "lamy-special-edition-release-calendar"
LAMY_NAV = "Lamy releases"
LAMY_LIVE = bool(LAMY_CFG.get("pens"))
LAMY_LATEST_MAX = int(LAMY_CFG.get("latest_max", 20))
LAMY_OLDER_MAX = int(LAMY_CFG.get("older_max", 50))
_LAMY_BANNED_HOSTS = re.compile(r"amazon\.|amzn\.|a\.co/|[?&]tag=|[?&](aff|affiliate|ref)=|skimlinks|awin|shareasale|rakuten", re.I)

def lamy_validate(cfg):
    """Refuse to build a calendar that links a shop without authorization evidence, an unknown or link-only-by-rule shop,
    an Amazon or affiliate URL, or a Designphil brand."""
    known = {s["id"]: s for s in stores["stores"]}
    for sid, info in cfg.get("shops", {}).items():
        if sid not in known:
            raise SystemExit(f"lamy.json: shop {sid!r} is not in stores.json")
        if info.get("evidence") not in ("own_site", "owner_list"):
            raise SystemExit(f"lamy.json: shop {sid!r} has no authorization evidence")
    blob = json.dumps(cfg).lower()
    for word in ("midori", "traveler", "designphil"):
        if word in blob:
            raise SystemExit(f"lamy.json: contains {word!r}")
    for p in cfg.get("pens", []):
        urls = [l["url"] for l in p.get("listings", [])] + [s[1] for s in p.get("sources", [])] + ([p["lamy_us_url"]] if p.get("lamy_us_url") else [])
        for u in urls:
            if _LAMY_BANNED_HOSTS.search(u):
                raise SystemExit(f"lamy.json: {p['id']}: Amazon or affiliate URL {u}")
        for l in p.get("listings", []):
            if l["store_id"] not in cfg.get("shops", {}):
                raise SystemExit(f"lamy.json: {p['id']}: {l['store_id']} is not an authorized Lamy shop in lamy.json")
        if p.get("lamy_us_url") and not p["lamy_us_url"].startswith("https://www.lamy.com/en-us/"):
            raise SystemExit(f"lamy.json: {p['id']}: Lamy US link must be on www.lamy.com/en-us/")
        for k in ("official_date", "first_listed"):
            if p.get(k):
                dt.date.fromisoformat(p[k])
lamy_validate(LAMY_CFG)

# Canonical products from other brands (e.g. Archer and Olive).
OTHER_BRAND = {c["id"] for c in stores["canonical"] if c.get("brand")}
CANON_SECTION = {c["id"]: c["section"] for c in stores["canonical"] if c.get("section")}
CANON_IDS = {c["id"] for c in stores["canonical"]}
CANON_LABEL = {c["id"]: c["label"] for c in stores["canonical"]}
# Item alerts need at least one listing we actually check. Link-only shops never make an item watchable.
MONITORED_CANON_IDS = {p.get("canonical") for p in stock["products"] if p.get("canonical")}
# Kit item:<id> tags are created only from this closed set. Keep in sync with site/functions/api/_canonical-items.js.
CANONICAL_ITEM_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
HOBO_SHOPS = {s["id"] for s in stores["stores"] if not s.get("brand") and not s.get("section")}
# The site keeps brand families apart, never mixed: Hobonichi (home tracker, calendar, Hobonichi product pages)
# plus one page per other section below. A listing's section is its own "section", its canonical's "section",
# or (older dot grid entries) a canonical with a "brand" or a store entry with a "brand".
DOTGRID_SHOPS = [s for s in stores["stores"] if s.get("brand")]
# Dot grid brands we track only at independent shops, never on the brand's own site (no maker store row).
# Rhodia: owner t2227u, Nov 29, 2026. Retailer pages only; see docs/decisions/brand-terms-rhodia-moleskine-2026-11-29.md.
RETAILER_ONLY_DOTGRID_BRANDS = {"rhodia": "Rhodia"}

def retailer_only_dotgrid_brands():
    """(brand id, display name) for retailer-only brands that have at least one listing in stores.json."""
    canons = {c["id"]: c.get("brand") for c in stores["canonical"]}
    used = {canons.get(p.get("canonical")) for s in stores["stores"] if not s.get("link_only") for p in s.get("products") or []}
    return [(b, n) for b, n in RETAILER_ONLY_DOTGRID_BRANDS.items() if b in used]
SECTIONS = {  # non-Hobonichi sections in nav/footer order; each has one page (the GROUPS entry with that section)
    # Slugs stay on the published URLs. Visible names describe what the page tracks.
    # /dot-grid-journal-restock-tracker/ covers all four dot-grid makers. It used to live at
    # /archer-and-olive-dot-grid-journal/, which is now an Archer and Olive page (AO_SLUG) that links here.
    "dotgrid": dict(slug="dot-grid-journal-restock-tracker", nav="Dot grid journals", name="dot grid journals",
                    foot="Dot grid journaling", link="Dot grid journals", count="dot grid journals",
                    one="dot grid journal", amazon=None),
    # Everyday notebooks (Dec 12, 2026, owner t3011u/t3018u): ruled, squared and blank notebooks, and later other everyday
    # staples from partner shops. Dot grid stays on the dot grid page; this page never says "miscellaneous".
    "everyday": dict(slug="everyday-notebooks", nav="Everyday notebooks", name="everyday notebooks",
                     foot="Everyday notebooks", link="Everyday notebooks", count="everyday notebooks",
                     one="everyday notebook", amazon=None),
    # Field Notes (Dec 12, 2026, owner t3038u and t3041s13725): Quarterly and limited editions, special series and the
    # core line at the 10 shops on Field Notes' own retail locator plus Bosc Paper Supply Co. Its own page, never mixed.
    "fieldnotes": dict(slug="field-notes-restock-tracker", nav="Field Notes", name="Field Notes memo books",
                       foot="Field Notes", link="Field Notes", count="Field Notes memo books",
                       one="Field Notes", amazon=None),
    # Indie Tomoe River planners (Dec 26, 2026, owner-approved 4-brand lineup): Sterling Ink, TAKE A NOTE,
    # Aura Estelle and Wonderland 222. Own page, never mixed with Everyday notebooks' Tomoe River notebooks.
    "tomoe": dict(slug="tomoe-river-planners", nav="Tomoe River planners", name="indie Tomoe River planners",
                  foot="Indie Tomoe River planners", link="Tomoe River planners", count="indie Tomoe River planners",
                  one="indie Tomoe River planner", amazon=None),
}
EVERYDAY_SLUG = SECTIONS["everyday"]["slug"]
FIELDNOTES_SLUG = SECTIONS["fieldnotes"]["slug"]
TOMOE_SLUG = SECTIONS["tomoe"]["slug"]
# Field Notes category accordions, in page order (see fold_blocks_html). Each Field Notes canonical names its "fold".
FIELDNOTES_FOLDS = (("quarterly", "Quarterly & Limited Editions"), ("series", "Special Series"), ("core", "Core Editions"))

def g_sec(g):
    return g.get("section", "hobonichi")

def everyday_see_also(tag="p"):
    """Cross-link from dot grid pages to Everyday notebooks, only once that page has listings."""
    if "everyday" not in LIVE:
        return ""
    link = f'Looking for ruled, squared or blank? See <a href="{EVERYDAY_SLUG}/">Everyday notebooks</a>.'
    return f'<p class="small">{link}</p>' if tag == "p" else link

def explore_items():
    """Descriptive links from the Hobonichi pages, which Google already indexes, to the other trackers, the guides
    and the shop, which it has not indexed yet (audit Dec 14, 2026). Same list on the home page and Hobonichi pages."""
    items = [(DOTGRID_SLUG + "/", "Dot grid journal restock tracker: Leuchtturm1917, Scribbles That Matter and Archer and Olive")]
    if "everyday" in LIVE:
        items.append((EVERYDAY_SLUG + "/", "Everyday notebooks restock tracker: ruled, squared, blank, and 2027 planners"))
    if "fieldnotes" in LIVE:
        items.append((FIELDNOTES_SLUG + "/", "Field Notes restock tracker: Quarterly and limited editions"))
    if "tomoe" in LIVE:
        items.append((TOMOE_SLUG + "/", "Indie Tomoe River planner restock tracker: Sterling Ink, TAKE A NOTE, Aura Estelle and Wonderland 222"))
    items += [("where-to-buy-hobonichi-2027/", "Where to buy the Techo 2027, shop by shop"),
              ("best-dot-grid-journals/", "Best dot grid journals compared"),
              ("shop/", "Our own planners, journals and printables (shop)")]
    return "".join(f'<li><a href="{h}">{E(t)}</a></li>' for h, t in items)

def hub_trail(g):
    """Breadcrumb steps above a tracker group. Hobonichi groups sit under the Hobonichi tracker hub;
    the other sections' trackers are top level, like Dot grid journals."""
    if g.get("slug") == AO_SLUG:
        return ((DOTGRID_SLUG + "/", SECTIONS["dotgrid"]["nav"]),)
    return ((HOBO_TRACKER, "Hobonichi tracker"),) if g_sec(g) == "hobonichi" else ()

def section_of(p):
    s = p.get("section") or CANON_SECTION.get(p.get("canonical"))
    if s:
        return s
    return "dotgrid" if (p.get("canonical") in OTHER_BRAND or p["store_id"] not in HOBO_SHOPS) else "hobonichi"

def is_dotgrid(p):
    return section_of(p) == "dotgrid"

def section_products(sec):
    return [p for p in stock["products"] if section_of(p) == sec]

def hobo_products():
    return section_products("hobonichi")

N_STORES = len({p["store_id"] for p in stock["products"]} | {r["store_id"] for r in INK_ROWS} | ({r["store_id"] for r in LINK_ROWS} if COUNT_LINK_ONLY_IN_SHOP_TOTALS else set()))  # stores the checkers actually check (inks included)
N_INK = len({r["store_id"] for r in INK_ROWS})  # shops on the ink tracker
N_SEC = {k: len({p["store_id"] for p in section_products(k)} | ({r["store_id"] for r in LINK_ROWS if section_of(r) == k} if COUNT_LINK_ONLY_IN_SHOP_TOTALS else set())) for k in ("hobonichi", *SECTIONS)}  # shops per section, from data
LIVE = [k for k in SECTIONS if section_products(k)]  # sections that have tracked listings (and so a page)

def catalog_has_section(sec):
    """True when stores.json still lists checked products for this section."""
    for s in stores["stores"]:
        if s.get("link_only"):
            continue
        for p in s.get("products") or []:
            if section_of(dict(p, store_id=s["id"])) == sec:
                return True
    return False

# A checker run that started before a new tracker landed can rewrite stock.json without
# those listings. LIVE would then drop the section, and the Trackers menu, footer and
# sitemap would lose it. Refuse that rebuild: the catalog is still published.
_missing_live = [k for k in SECTIONS if catalog_has_section(k) and k not in LIVE]
if _missing_live:
    raise SystemExit("stock.json is missing listings for catalogued trackers: "
                     + ", ".join(_missing_live)
                     + ". Refusing to rebuild the Trackers menu without them.")

def section_shops(sec):
    """Store entries with listings in a section. Bosc, then Laywine's, then the rest in stores.json order."""
    ids = {p["store_id"] for p in section_products(sec)}
    if COUNT_LINK_ONLY_IN_SHOP_TOTALS:
        ids |= {r["store_id"] for r in LINK_ROWS if section_of(r) == sec}
    return shops_led([s for s in stores["stores"] if s["id"] in ids])

# Shop's home country, from its own site or domain (stores.json "country", first word). Never a shipping claim.
_REGION_FIX = {}  # id -> country tag, for a shop whose stores.json "country" is missing
# Partner shops (stores.json "partner_priority": true): shops that reached out to us directly (owner t3019u, Dec 12, 2026).
# Within the same stock status they sort ahead of other shops; they never jump a better status. Works for checked and
# link-only listings alike. The Transparency page says so.
# Bosc Paper Supply Co. leads, then Laywine's, then any other partner, in prose lists, store filters and tables.
PRIORITY_SHOPS = frozenset(x["id"] for x in stores["stores"] if x.get("partner_priority"))
PARTNER_LEAD = ("bosc", "laywines")

def shop_priority(store_id):
    """Lower sorts earlier: Bosc, then Laywine's, then any other partner, then everyone else.
    Use it right after the status rank. The caller's next key keeps the previous tie-break (name or stores.json order)."""
    try:
        return PARTNER_LEAD.index(store_id)
    except ValueError:
        return len(PARTNER_LEAD) if store_id in PRIORITY_SHOPS else len(PARTNER_LEAD) + 1

def partner_row_rank(store_id):
    """app.js sorts a higher pr first within one status. None when the shop is not a partner."""
    if store_id == "bosc":
        return 3
    if store_id == "laywines":
        return 2
    if store_id in PRIORITY_SHOPS:
        return 1
    return None

def _store_pos():
    return {s["id"]: i for i, s in enumerate(stores["stores"])}

def shops_led(shop_dicts):
    """Bosc, then Laywine's, then the rest in their previous stores.json order."""
    pos = _store_pos()
    return sorted(shop_dicts, key=lambda s: (shop_priority(s["id"]), pos.get(s["id"], 10_000)))

def names_by_shop(rows, id_key="store_id", name_key="store"):
    """Unique shop names: Bosc, then Laywine's, then the rest A to Z."""
    seen = {}
    for r in rows:
        sid = r.get(id_key)
        if sid:
            seen.setdefault(sid, r.get(name_key) or "")
    return [seen[s] for s in sorted(seen, key=lambda s: (shop_priority(s), seen[s].casefold()))]

REGION = {x["id"]: _REGION_FIX.get(x["id"]) or (x.get("country") or "").split()[0] for x in stores["stores"]}
REGION_NAME = {"US": "United States", "CA": "Canada", "SG": "Singapore", "UK": "United Kingdom", "AU": "Australia", "JP": "Japan", "TW": "Taiwan"}
assert all(REGION[x["id"]] in REGION_NAME for x in stores["stores"]), "every shop needs a country tag"

# A shop whose name ends with its country (e.g. "Leuchtturm1917 US") shows the plain name plus the
# country tag, like every other shop, so the country never appears twice.
# "Leuchtturm1917 US (official)" becomes "Leuchtturm1917 (official)" plus the tag, so official
# stores stay marked without repeating the country.
_STRIP = {}
for _x in stores["stores"]:
    _raw = _x["name"]
    _name = _raw.rstrip()
    _official = ""
    if re.search(r"\s+\(official\)$", _name, flags=re.I):
        _official = " (official)"
        _name = re.sub(r"\s+\(official\)$", "", _name, flags=re.I).rstrip()
    _sfx = " " + REGION[_x["id"]]
    if _name.upper().endswith(_sfx):
        _name = _name[:-len(_sfx)].rstrip()
    _display = _name + _official
    if _display != _raw:
        _STRIP[_raw] = _display
        _x["name"] = _display
# Older change-log rows predate the "(official)" name and read "Leuchtturm1917 US". Same shop, same display name.
_STRIP.setdefault("Leuchtturm1917 US", "Leuchtturm1917 (official)")
for _r in stock["products"] + changes + stock.get("not_checked", []) + LINK_ROWS + INK_ROWS + INK_CHANGES:
    for _k in ("store", "name"):
        if _r.get(_k) in _STRIP:
            _r[_k] = _STRIP[_r[_k]]

def region_legend(store_ids):
    """One-line key for the country tags in the stock tables below or above it: where each shop is based."""
    cs = sorted({REGION.get(i) for i in store_ids if REGION.get(i)}, key=list(REGION_NAME).index)
    if not cs:
        return ""
    return ('<p class="muted small region-legend">Country tags show where each shop is based, not where it ships: '
            + ", ".join(f'<span class="region">{c}</span> {REGION_NAME[c]}' for c in cs) + ".</p>")

def nshops(n, w="shop"):
    return f"{n} {w}" if n == 1 else f"{n} {w}s"

def region_tag(store_id, compact=False):
    r = REGION.get(store_id, "")
    if not r:
        return ""
    if compact:
        return f' <span class="region">{r}</span>'
    return f' <span class="region" title="Shop based in {REGION_NAME[r]}">{r}</span>'

def countries_present(store_ids):
    """Country codes actually used by these shops, in REGION_NAME order. No invented countries."""
    present = {REGION.get(i) for i in store_ids if REGION.get(i)}
    return [c for c in REGION_NAME if c in present]

def country_filter_label(store_ids, attr):
    """A Based-in filter, only when two or more countries are present. attr is the select's id or data-filter."""
    cs = countries_present(store_ids)
    if len(cs) < 2:
        return ""
    opts = "".join(f'<option value="{E(c)}">{E(REGION_NAME[c])}</option>' for c in cs)
    return (f'<label>Based in<select {attr}><option value="">All countries</option>{opts}</select></label>')

def group_toggle_html():
    """Hidden until JS runs; without JS the native <details> summaries still open one group at a time."""
    return ('<div class="group-toolbar">'
            '<button type="button" class="group-toggle" data-group-toggle hidden>Expand all</button>'
            '</div>')

def filter_compact_open():
    """Mobile/short-viewport sticky bar. Hidden until JS marks the document; the full controls stay usable without JS."""
    return ('<div class="filter-bar-compact">'
            '<button type="button" class="filter-panel-toggle" aria-expanded="false" aria-controls="filter-panel">Filters</button>'
            '<p class="filter-match" data-filter-match role="status"></p>'
            '<button type="button" class="filter-clear-compact" hidden>Clear</button>'
            '</div>'
            '<div class="filter-panel" id="filter-panel">')

def filter_compact_close():
    return "</div>"

def names_and(n):
    return ", ".join(n[:-1]) + " and " + n[-1] if len(n) > 1 else "".join(n)

def dotgrid_names():
    """Store names as shown in shop lists, including an (official) mark when present.
    Only shops we check: a link-only maker store (Notebook Therapy since Nov 23, 2026) is left out.
    Retailer-only brands (Rhodia) follow as "Rhodia (at independent shops)", never "(official)":
    we check them only at verified retailers (owner t2238s9987, Nov 29, 2026)."""
    return names_and([s["name"] for s in DOTGRID_SHOPS if not s.get("link_only")]
                     + [f"{n} (at independent shops)" for _b, n in retailer_only_dotgrid_brands()])

def bare_shop_name(name):
    """Store name without a trailing (official) mark, for brand lists in prose."""
    return re.sub(r"\s+\(official\)$", "", name, flags=re.I).rstrip()

def dotgrid_brand_names():
    return names_and([bare_shop_name(s["name"]) for s in DOTGRID_SHOPS] + [n for _b, n in retailer_only_dotgrid_brands()])

def dotgrid_checked_brand_names():
    """Brands we check: makers whose own store we check, plus retailer-only brands (Rhodia) checked at independent shops.
    A link-only maker (Notebook Therapy since Nov 23, 2026) is left out."""
    return names_and([bare_shop_name(s["name"]) for s in DOTGRID_SHOPS if not s.get("link_only")]
                     + [n for _b, n in retailer_only_dotgrid_brands()])

def dotgrid_link_only_clause():
    """'Notebook Therapy is listed as a link only: we don't check its stock.' or '' when every maker is checked."""
    lo = [bare_shop_name(s["name"]) for s in DOTGRID_SHOPS if s.get("link_only")]
    if not lo:
        return ""
    one = len(lo) == 1
    return f"{names_and(lo)} {'is' if one else 'are'} listed as {'a link only' if one else 'links only'}: we don't check {'its' if one else 'their'} stock."

def _dotgrid_coverage():
    """Maker-only brand names, mixed-coverage phrases, and independent-shop counts."""
    only, mixed, counts = [], [], {}
    listings = section_products("dotgrid")
    for s in DOTGRID_SHOPS:
        if s.get("link_only"):
            continue  # not checked (Notebook Therapy since Nov 23, 2026): never "We check ... on each maker's own store"
        canons = {p.get("canonical") for p in s.get("products") or [] if p.get("canonical")}
        shops = {p["store_id"] for p in listings if p.get("canonical") in canons}
        name = bare_shop_name(s["name"])
        independents = shops - {s["id"]}
        if not independents:
            only.append(name)
        else:
            n = len(independents)
            counts[s["id"]] = n
            mixed.append(f"{name} at its official US store and {n} independent {'shop' if n == 1 else 'shops'}")
    canon_brand = {c["id"]: c.get("brand") for c in stores["canonical"]}
    for b, name in retailer_only_dotgrid_brands():
        shops = {p["store_id"] for p in listings if canon_brand.get(p.get("canonical")) == b}
        if shops:  # no maker store: never "on each maker's own store" or "official"
            counts[b] = len(shops)
    return only, mixed, counts

def leuchtturm_independent_count():
    return _dotgrid_coverage()[2].get("leuchtturm-us", 0)

def dotgrid_meta_desc():
    """Tracker meta/og description, kept within DESC_LIMIT so it is not cut mid-phrase."""
    n = leuchtturm_independent_count()
    shops = "shop" if n == 1 else "shops"
    counts = _dotgrid_coverage()[2]
    extra = "".join(f", {counts[b]} for {name}" for b, name in retailer_only_dotgrid_brands() if counts.get(b))
    if extra:  # shorter wording so the retailer-only brand still fits in DESC_LIMIT
        return f"Are {dotgrid_checked_brand_names()} in stock? Official stores, {n} independent {shops} for Leuchtturm1917{extra}."
    return (
        f"Are {dotgrid_checked_brand_names()} in stock right now? Official stores, "
        f"plus {n} independent {shops} for Leuchtturm1917."
    )

def dotgrid_retailer_only_sentence():
    """'We check Rhodia at 1 independent shop, not on the brand's own site.' or '' (no retailer-only listings yet)."""
    counts = _dotgrid_coverage()[2]
    parts = [f"{name} at {counts[b]} independent {'shop' if counts[b] == 1 else 'shops'}"
             for b, name in retailer_only_dotgrid_brands() if counts.get(b)]
    if not parts:
        return ""
    return f"We check {names_and(parts)}, not on the brand's own site."

def dotgrid_where_checked():
    """Which shops we check for each dot-grid brand, from the live stock file."""
    only, mixed, _counts = _dotgrid_coverage()
    extra = (" " + dotgrid_retailer_only_sentence()) if dotgrid_retailer_only_sentence() else ""
    if only and mixed:
        return f"We check {names_and(only)} on each maker's own store, and {names_and(mixed)}.{extra}"
    if mixed:
        return f"We check {names_and(mixed)}.{extra}"
    return f"We check {names_and(only) or dotgrid_brand_names()} on each maker's own store.{extra}"

def shop_names(sec):
    return dotgrid_names() if sec == "dotgrid" else names_and([s["name"] for s in section_shops(sec)])

def sections_phrase():
    """'dot grid journals' (live sections only, joined with commas and 'and')."""
    return names_and([SECTIONS[k]["name"] for k in LIVE])

def non_hobonichi_phrase():
    """Every tracker besides Hobonichi, for the home and Organization descriptions: live sections plus the inks."""
    return names_and([SECTIONS[k]["name"] for k in LIVE] + (["limited-edition fountain pen inks"] if INK_LIVE else []))

def organization():
    """Shared Organization JSON-LD. Locality only: no street address."""
    return {"@type": "Organization", "name": "Stationery Drop Watch", "legalName": "Stationery Drop Watch LLC", "url": BASE,
            "description": f"Independent restock tracker for Hobonichi Techo 2027 planners and covers, plus {non_hobonichi_phrase()}. Statuses come straight from each shop's public product data.",
            "logo": BASE + "assets/brand/icon-512.png", "email": PUBLIC_EMAIL,
            "sameAs": [s[2] for s in SOCIALS],
            "address": {"@type": "PostalAddress", "addressLocality": "Hamtramck",
                        "addressRegion": "MI", "addressCountry": "US"}}

def fmt_et(iso):
    """No-JS label for one instant: "Nov 3, 11:47 AM ET" (the year is added only when it isn't this year).
    "ET" is America/New_York. It is not the visitor's zone. local-time.js rewrites time.time-instant when it can."""
    t = dt.datetime.fromisoformat(iso).astimezone(ET)
    yr = f", {t.year}" if t.year != dt.datetime.now(ET).year else ""
    return t.strftime("%b %-d") + yr + t.strftime(", %-I:%M %p ET")

def time_tag(iso):
    """An instant. datetime stays the stored ISO timestamp. The text is Eastern Time until local-time.js runs.
    title keeps the exact zoned stamp available on hover and as an accessible name."""
    exact = fmt_et(iso)
    return f'<time class="time-instant" datetime="{E(iso)}" title="{E(exact)}">{E(exact)}</time>'

def elapsed_tag(iso):
    """Exact zoned timestamp by default. local-time.js rewrites time.time-elapsed into a live relative age.
    datetime stays the stored ISO timestamp so a stale build-time phrase cannot linger."""
    exact = fmt_et(iso)
    return f'<time class="time-elapsed" datetime="{E(iso)}" title="{E(exact)}">{E(exact)}</time>'

def observation_times(ls):
    """Distinct checked_at values for a product group, oldest first."""
    return sorted({l.get("checked_at") for l in ls if l.get("checked_at")})

def scan_completed_html(run=None):
    """Whole-site scan completion. Per-shop rows use checked_at instead of this stamp."""
    iso = run or stock.get("run_finished")
    return f'Latest scan completed {elapsed_tag(iso)}' if iso else ""

def same_display_minute(first, last):
    # Compare instants in UTC so the repeated local hour at DST end stays distinct.
    return (first.astimezone(dt.timezone.utc).replace(second=0, microsecond=0) ==
            last.astimezone(dt.timezone.utc).replace(second=0, microsecond=0))


def checked_line(ls):
    """Product-group observation time: one stamp, or a range when shops were checked at different times."""
    if not ls:
        return ""
    times = sorted((iso for iso in observation_times([l for l in ls if l.get("status") != "unknown"])
                    if _parse_instant(iso)), key=_parse_instant)
    if not times:
        return scan_completed_html()
    if len(times) == 1 or same_display_minute(_parse_instant(times[0]), _parse_instant(times[-1])):
        return f'checked {time_tag(times[-1])}'
    return f'checked {time_tag(times[0])}–{time_tag(times[-1])}'

def observation_html(row):
    # Both primary listing rows and compact tracker rows use the same labels
    # as the shop summary. A pause or removal isn't a fresh attempt.
    checked = row.get("checked_at") or row.get("ck")
    if not _parse_instant(checked) or listing_gone(row) or row.get("robots_paused") or row.get("paused"):
        return ""
    if "ck" in row:
        stamp = "Attempted" if row["st"] == "unknown" else (
            "Previous observation" if row.get("previous") else "Observed")
    else:
        stamp = availability_observation(HOBO_TRACKER, row)[1]
    return f'<span class="sub obs-when">{stamp} {time_tag(checked)}</span>'


def observation_flag(listing, run_started=None):
    """Failed and stale observations stay distinct from a successful sold-out check.
    Confirmed-gone rows use the unavailable badge instead of a 'Check failed' flag."""
    if listing_gone(listing):
        return ""
    if listing.get("robots_paused") or listing.get("paused"):
        return '<span class="obs-flag obs-failed">Check paused</span>'
    if listing.get("status") == "unknown" or listing.get("st") == "unknown":
        return '<span class="obs-flag obs-failed">Check failed</span>'
    checked = listing.get("checked_at") or listing.get("ck")
    started = run_started or stock.get("run_started")
    if checked and started and checked < started:
        return '<span class="obs-flag obs-stale">Stale observation</span>'
    return ""

def item_is_watchable(cid):
    """True only when the canonical id is on the allowlist and at least one monitored listing exists."""
    return bool(cid) and cid in CANON_IDS and cid in MONITORED_CANON_IDS

def listing_facet(l):
    """One listing's filter fields, kept together so store and status cannot cross-match."""
    sid = l.get("store_id") or l.get("sid") or ""
    status = "gone_confirmed" if listing_gone(l) else (l.get("status") or l.get("st") or "")
    hay = " ".join(x for x in (
        l.get("store") or l.get("s"), l.get("title"), l.get("label") or l.get("p"), l.get("canonical")
    ) if x)
    return {
        "s": sid,
        "st": status,
        "c": REGION.get(sid, "") or l.get("rg") or "",
        "z": listing_size(l) if (l.get("label") or l.get("title") or l.get("type")) else (l.get("sz") or ""),
        "l": listing_language(l) if (l.get("label") or l.get("title")) else (l.get("lg") or ""),
        "n": l.get("store") or l.get("s") or "",
        "q": hay,
    }

def listings_attr(ls):
    """Compact per-listing payload: store|status|country|size|lang|shop|search, rows joined by ;;."""
    rows = []
    for l in ls:
        f = listing_facet(l)
        # Ink has hundreds of rows. The filter searches both n and q, so
        # keep the shop in n once to make room for machine-readable times.
        if l.get("ink_id") and f["n"]:
            f["q"] = f["q"].removeprefix(f["n"] + " ")
        rows.append("|".join((f[k] or "").replace("|", " ").replace(";", " ") for k in ("s", "st", "c", "z", "l", "n", "q")))
    return f' data-listing-facets="{E(";;".join(rows))}"'

def sort_attrs(ls, name=""):
    """Sort keys for shared card reordering: name, latest restock, shops in stock, first seen."""
    restocked = ""
    added = ""
    shops, in_shops = set(), set()
    in_stock = 0
    for l in ls or []:
        url = l.get("url") or ""
        ra = _LATEST_RESTOCK.get(url) or ""
        if ra and ra > restocked:
            restocked = ra
        seen = l.get("first_seen") or ""
        if seen and (not added or seen < added):
            added = seen
        sid = l.get("store_id") or l.get("s") or ""
        st = l.get("status") or l.get("st") or ""
        if sid and st != "link_only":
            shops.add(sid)
            if st == "in_stock":
                in_shops.add(sid)
                in_stock += 1
    return (f' data-sort-name="{E(name or "")}" data-restocked="{E(restocked)}"'
            f' data-added="{E(added)}" data-in-shops="{len(in_shops)}"'
            f' data-shops="{len(shops)}" data-in-stock="{in_stock}"')

GUIDE_DATES = ROOT / "data/guide_dates.json"

def guide_updated(fn):
    """A guide's "updated" date: the day its template (the build function's source) last changed.
    Stored as {name: {hash, date}} in data/guide_dates.json; stock rebuilds don't move it."""
    import hashlib, inspect, json as _j
    db = _j.loads(GUIDE_DATES.read_text()) if GUIDE_DATES.exists() else {}
    h = hashlib.sha256(inspect.getsource(fn).encode()).hexdigest()[:16]
    e = db.get(fn.__name__)
    if not e or e["hash"] != h:
        e = db[fn.__name__] = {"hash": h, "date": dt.datetime.now(DETROIT).date().isoformat()}
        GUIDE_DATES.write_text(_j.dumps(db, indent=1, sort_keys=True) + "\n")
    d = dt.date.fromisoformat(e["date"])
    return f"updated {d.strftime('%b')} {d.day}, {d.year}"

def guide_modified(fn):
    """ISO date behind a guide's visible "updated" line, for its Article dateModified and sitemap lastmod,
    so the structured data and the page say the same day. Call after guide_updated(fn) has run."""
    import json as _j
    return _j.loads(GUIDE_DATES.read_text())[fn.__name__]["date"]

def reading_time_mins(text, wpm=220):
    """Whole-minute reading time from visible words (UI #14)."""
    words = len(re.findall(r"[A-Za-z0-9']+", re.sub(r"<[^>]+>", " ", text or "")))
    return max(1, (words + wpm - 1) // wpm)

def guide_meta_html(category, published, updated=None, body="", tracker_href=None, tracker_label=None):
    """Category, reading time, published/updated dates, optional filtered-tracker cross-link (UI #14)."""
    mins = reading_time_mins(body)
    pub = dt.date.fromisoformat(str(published)[:10])
    pub_s = f"{pub.strftime('%b')} {pub.day}, {pub.year}"
    bits = [f'<span class="guide-cat">{E(category)}</span>',
            f'<span class="guide-read">{mins} min read</span>',
            f'<span class="guide-pub">Published {E(pub_s)}</span>']
    if updated:
        bits.append(f'<span class="guide-upd">{E(updated if updated.startswith("updated") else "updated " + updated)}</span>')
    meta = '<p class="guide-meta">' + " · ".join(bits) + "</p>"
    if tracker_href and tracker_label:
        meta += (f'<p class="guide-track-link muted small">Live stock: '
                 f'<a href="{E(tracker_href)}">{E(tracker_label)}</a></p>')
    return meta

def updated_on(iso):
    """Visible "updated Mon D, YYYY" label for a YYYY-MM-DD content date."""
    d = dt.date.fromisoformat(str(iso)[:10])
    return f"updated {d.strftime('%b')} {d.day}, {d.year}"

def iso_date_detroit(iso):
    """Calendar date of a check timestamp in America/Detroit, the zone the guide dates use."""
    when = dt.datetime.fromisoformat(iso)
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return when.astimezone(DETROIT).date().isoformat()

def article_modified(fn, *checks):
    """Later of the template date and any real check dates, so dateModified does not sit behind the last check."""
    dates = [guide_modified(fn)]
    for iso in checks:
        if iso:
            dates.append(iso_date_detroit(iso))
    return max(dates)

STATUS = {"in_stock": "In stock", "preorder": "Preorder", "coming_soon": "Not yet on sale",
          "sold_out": "Sold out", "unknown": "Couldn't check",
          "gone_confirmed": GONE_LABEL}
DOTGRID_SLUG = SECTIONS["dotgrid"]["slug"]
# The old tracker URL. It is now a page about Archer and Olive only (a GROUPS entry with aux=True).
AO_SLUG = "archer-and-olive-dot-grid-journal"
TN_SLUG = "travelers-company-limited-edition"   # takedown notice since Nov 19, 2026
MIDORI_SLUG = "midori-md-limited-edition"       # takedown notice since Nov 19, 2026
TN_GUIDE_SLUG = "travelers-notebook-regular-vs-passport-vs-card-size"  # old guide URL; 301 to the takedown notice since Nov 22, 2026
TAKEDOWN_ITEMS = {TN_SLUG: ("regular-black", "regular-blue", "regular-brown", "regular-camel", "regular-olive",
                            "road-trip-brown", "card-size-20th-anniversary-black"),
                  MIDORI_SLUG: ("md-diary-2027-a5", "md-diary-1-day-1-page-2027-a5")}
# Old slugs that now redirect (meta refresh + canonical) to their new page. Never listed in the sitemap.
REDIRECTS = {"archer-and-olive-bullet-journal": AO_SLUG + "/",
             MIDORI_SLUG: TN_SLUG + "/",  # duplicate of the Traveler's notice: one canonical page, the other 301s
             "faq": "#good-to-know",
             # Dec 21, 2026: the Jacques Herbin brand page went away when its permanent 1670/1798/350th lines were removed.
             "limited-edition-fountain-pen-ink/jacques-herbin": INK_SLUG + "/"}
# Old Traveler's Company and MIDORI pages are gone for good (owner t2081u, Nov 27, 2026): the item pages, the old
# Regular-size page and the old size guide return HTTP 410 from site/functions/_middleware.js (Pages _redirects can't
# send 410). The takedown notice (TN_SLUG) and the MIDORI_SLUG 301 to it stay. Never in the sitemap or linked.
GONE_PATHS = tuple([f"{parent}/{slug}" for parent, slugs in TAKEDOWN_ITEMS.items() for slug in slugs]
                   + ["travelers-notebook-regular-size", TN_GUIDE_SLUG])
# Home is a hub; the Hobonichi tracker (the old homepage content) lives on its own page.
HOBO_TRACKER = "hobonichi-restock-tracker/"
# Header: one link per restock tracker, then the rest of the site. Wraps on narrow screens; nothing is hidden.
# NAV is not part of the tracker count. The calendar, guides, and shop are resources, not extra trackers.
# LIVE follows SECTIONS order, so Tomoe River planners sits with the other restock trackers
# (after Field Notes, before Limited inks). The same list feeds the desktop Trackers dropdown,
# the mobile Menu panel, and the footer. Lamy releases is added beside them and is not a tracker.
NAV_TRACKERS = ([(HOBO_TRACKER, "Hobonichi tracker")] + [(SECTIONS[k]["slug"] + "/", SECTIONS[k]["nav"]) for k in LIVE]
                + ([(INK_SLUG + "/", INK_NAV)] if INK_LIVE else []))
# Desktop header (owner t3027u, Dec 12, 2026): a Trackers dropdown, then these links on one row.
# Follow us lives in the footer and the mobile Menu panel only.
NAV = [("hobonichi-2027/", "2027 calendar"), ("guides/", "Guides"),
       ("shop/", "Shop"), ("about/", "About"), ("/#alerts", "Alerts")]
# Mobile Menu panel: every tracker, then the rest of the site, including Follow us.
NAV_MENU = [("hobonichi-2027/", "2027 calendar"), ("guides/", "Guides"),
            ("follow/", "Follow us"), ("about/", "About"), ("shop/", "Shop"),
            ("/#alerts", "Alerts")]

def tracker_count_label():
    """Eyebrow count of restock trackers only (Hobonichi plus each section that has listings)."""
    n = len(NAV_TRACKERS)
    return f"{n} restock tracker" if n == 1 else f"{n} restock trackers"
SHOP_NAME = "Our planners and journals"  # h1 of /shop; the breadcrumb and header link both say Shop.
# The workflow cron is "17,47 * * * *": two runs an hour. Every page says it the same way.
CHECK_FREQ = "about every 30 minutes"
N_HOBO = N_SEC["hobonichi"]   # Hobonichi shops we check
N_DG = N_SEC["dotgrid"]        # dot grid shops we check
TITLE_SUFFIX = " · Drop Watch"  # Dec 20, 2026 audit: shorter suffix so SERP titles stay under ~65 chars
TITLE_LIMIT = 60  # search-result titles past this are cut off
TITLE_FULL_LIMIT = 70  # Dec 21, 2026 audit: document <title> including the suffix, homepage excluded
DESC_LIMIT = 155  # meta descriptions past this can be cut off in search results
BRAND_SHORT = " · Drop Watch"

# Guide templates hash their own source for the visible "updated" date. Short titles for those
# pages are applied here, so the guide functions themselves stay byte-for-byte and the date does not move.
TITLE_OVERRIDES = {
    "Stationery gifts that are actually in stock: holiday gift guide 2026": "Stationery gifts in stock: holiday gift guide 2026",
    "Hobonichi Techo vs Cousin vs Weeks (2027): sizes, layouts, who each suits": "Hobonichi Techo vs Cousin vs Weeks",
    "Best dot grid journals compared: Archer and Olive vs Leuchtturm1917 vs Scribbles That Matter vs Notebook Therapy": "Best dot grid journals compared",
    "Hobonichi Techo January-start vs April-start: which one should you buy?": "2027 restocks: January-start vs April-start",
    "Hobonichi 2027 restocks: January-start vs April-start": "2027 restocks: January-start vs April-start",
    "Last day to order stationery for Christmas delivery, shop by shop (2026)": "Last day to order stationery for Christmas 2026",
}
DESC_OVERRIDES = {
    "Dot grid journals compared: paper weight (gsm), pages, size and features for Archer and Olive, Leuchtturm1917, Scribbles That Matter and Notebook Therapy, from each maker's page, plus live stock.":
    "Dot grid journals compared by paper, pages, size and features: Archer and Olive, Leuchtturm1917, Scribbles That Matter and Notebook Therapy.",
}

def seo_title(base, home=False):
    """Document title: key phrase first, then one brand suffix, ' · Drop Watch' (Dec 20, 2026 audit:
    the longer ' · Stationery Drop Watch' suffix truncated in search results). The key phrase stays
    within TITLE_LIMIT; the suffix is the part a search result cuts off first. A title that already
    names the site is left alone. home=True keeps the home page title exactly as it was (owner,
    Dec 12, 2026: do not change it): `Hobonichi, dot grid and ink restock tracker · Drop Watch`."""
    text = " ".join(str(base).split())
    for suffix in (TITLE_SUFFIX, BRAND_SHORT, " · Stationery Drop Watch"):
        if text.endswith(suffix):
            text = text[: -len(suffix)].rstrip(" ·")
    text = TITLE_OVERRIDES.get(text, text)
    if "Stationery Drop Watch" in text or text.endswith("Drop Watch"):
        return text
    if not home:
        finished = text + TITLE_SUFFIX
        # Dec 21, 2026 audit: drop " tracker" when the full title is over 60 and "restock" still names the page.
        if len(finished) > 60 and text.endswith(" restock tracker"):
            shorter = text[: -len(" tracker")] + TITLE_SUFFIX
            if len(shorter) <= TITLE_FULL_LIMIT:
                return shorter
        return finished
    if len(text) + len(TITLE_SUFFIX) <= TITLE_LIMIT:
        return text + TITLE_SUFFIX
    if len(text) + len(BRAND_SHORT) <= TITLE_LIMIT:
        return text + BRAND_SHORT
    return text

def title_core(title):
    """The key phrase of a finished title, without the brand suffix."""
    for suffix in (TITLE_SUFFIX, BRAND_SHORT, " · Stationery Drop Watch"):
        if title.endswith(suffix):
            return title[: -len(suffix)]
    return title

def title_fits(core, home=False):
    """True when the finished document title stays within the audit limits."""
    finished = seo_title(core, home=home)
    if home:
        return True
    return len(title_core(finished)) <= TITLE_LIMIT and len(finished) <= TITLE_FULL_LIMIT

SEO_WARNINGS = []

def seo_warn(kind, fname, text, limit):
    """Build-time warning for a title or description over its limit. Printed, never silent."""
    msg = f"SEO warning: {kind} over {limit} characters ({len(text)}) on {fname}: {text}"
    SEO_WARNINGS.append(msg)
    print(msg)

def seo_desc(text):
    """Meta description of about 160 characters, cut on a word if a template runs long."""
    text = " ".join(str(text).split())
    text = DESC_OVERRIDES.get(text, text)
    if len(text) <= DESC_LIMIT:
        return text
    cut = text[: DESC_LIMIT - 1].rsplit(" ", 1)[0].rstrip(" ,;:—-")
    if not cut.endswith("."):
        cut += "."
    return cut

# Public URL of the site (custom domain on Cloudflare Pages). Used for canonical/OG URLs, JSON-LD and sitemap.xml.
BASE = "https://stationerydropwatch.com/"
CNAME = "stationerydropwatch.com"
OG_IMAGE = BASE + "assets/brand/og-image.png?v=20261226-1"  # 1200x630, made by scripts/brand/make_og.py (site-wide default card)
# The default card covers all five trackers and shows Clip. ?v= is a cache-buster: bump it whenever og-image.png is remade so Cloudflare and link-preview scrapers stop serving the old copy. It prints the shop count from when it was made,
# recorded beside it in og-image.json; main() warns when that no longer matches N_STORES (re-run make_og.py).
_OG_META = ROOT / "site/assets/brand/og-image.json"
OG_SHOPS = json.loads(_OG_META.read_text())["shops"] if _OG_META.exists() else None
OG_ALT = ("Stationery Drop Watch: Never miss a stationery restock. "
          + (f"We check {OG_SHOPS} shops for you: " if OG_SHOPS else "Restock tracker for ")
          + f"Hobonichi Techo 2027, dot grid journals, everyday notebooks, Field Notes, indie Tomoe River planners and limited-edition inks, checked {CHECK_FREQ}. Clip, the paper clip mascot, holds a magnifying glass.")
OG_DOTGRID = BASE + "assets/brand/og-dotgrid.png"  # same script; used on the dot grid journaling page
OG_DOTGRID_ALT = ("Stationery Drop Watch: dot grid journal restock tracker for " + dotgrid_checked_brand_names() + ", checked " + CHECK_FREQ
                  + ("." + " " + dotgrid_link_only_clause() if dotgrid_link_only_clause() else ""))
PRINT_DROP_LASTMOD = "2027-01-02"  # Current Free and Pro descriptions on the static pages
CONTENT_LASTMOD = "2026-11-12"  # floor for pages whose HTML changed in the Nov 12 refresh
X_HANDLE = "@stationerydrop"
LOCAL_LINK = re.compile(r'\b(href|src|srcset)="(?!https?:|mailto:|#|/|\.\./|data:)([^"]*)"')

def page(fname, title, desc, body, ld=(), og_type="website", og_image=OG_IMAGE, og_alt=OG_ALT, noindex=False):
    return _page(fname, title, desc, body, ld, og_type, og_image, og_alt, noindex)

def pretty(path):
    """Public form of a local page path: 'index.html' -> '', everything else keeps its trailing slash
    ('about/', 'guides/', 'about/#x'). Every page is a directory with an index.html and one canonical URL
    that ends in a slash. Only 404.html is a flat file."""
    if re.match(r"index\.html(?=[?#]|$)", path):
        return path[len("index.html"):]
    return re.sub(r"^([^?#]*?)\.html(?=[?#]|$)", r"\1", path)

# One URL style: trailing slash on every page. The three pages that used to be flat files.
LEGACY_FLAT_PAGES = ("hobonichi-2027.html", "about.html", "privacy.html")

def url_for(fname):
    """Absolute public URL: index.html -> BASE, 'slug/' -> BASE + 'slug/'."""
    return BASE + pretty(fname)

PUBLIC_EMAIL = "admin@stationerydropwatch.com"
# The LLC's business mailbox (owner, Nov 30, 2026). Public on Contact, Privacy and Terms. Never a home address.
MAILING_ADDRESS_LINES = ("Stationery Drop Watch LLC", "14943 E 9 Mile Rd", "Unit #244", "Eastpointe, MI 48021")
# Designated DMCA agent as filed with the U.S. Copyright Office (Dec 1, 2026).
# The name and postal lines are shown verbatim. The filed phone and email stay
# these exact values, but the page reveals each one only after a click. The
# HTML stores character codes; assets/app.js builds the tel: and mailto: links.
DMCA_PHONE_SUMMARY = "Click here for number"
DMCA_EMAIL_SUMMARY = "Click here for email"
# The agent's name, phone and email come from the build environment, never from the repo (Dec 14, 2026, owner
# approved moving them out of the public repo). In GitHub Actions they are the repository secrets below, so the
# live /terms/ page reads exactly as filed. A local build or a test with no secrets gets obvious dummy values.
DMCA_ENV = (("SDW_DMCA_AGENT_NAME", "Dummy Agent Name"),
            ("SDW_DMCA_PHONE", "555-010-0100"),
            ("SDW_DMCA_EMAIL", "dmca-agent@example.invalid"))

def dmca_values():
    """(name, phone, email) of the designated DMCA agent, read from the environment at call time."""
    return tuple((os.environ.get(k) or "").strip() or dummy for k, dummy in DMCA_ENV)

def require_dmca_secrets():
    """A real build (GitHub Actions) must never publish dummy contact details: stop it instead."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        missing = [k for k, _ in DMCA_ENV if not (os.environ.get(k) or "").strip()]
        if missing:
            raise SystemExit("DMCA agent secrets missing in this build: " + ", ".join(missing))

def dmca_agent_lines():
    name, phone, email = dmca_values()
    return (
        f"Designated Agent: {name}",
        "Stationery Drop Watch LLC",
        "14943 E 9 Mile Rd, Unit #244",
        "Eastpointe, MI 48021",
        f"Phone: {phone}",
        f"Email: {email}",
    )

def mailing_address_block():
    """The postal address, one line per row (Contact page)."""
    return "<br>".join(E(x) for x in MAILING_ADDRESS_LINES)

def mailing_address_inline():
    """The postal address on one line (Privacy, Terms)."""
    return E(", ".join(MAILING_ADDRESS_LINES))

def _char_codes(text):
    """Decimal code points, so the rendered page does not contain the address or number verbatim."""
    return ",".join(str(ord(c)) for c in text)

def dmca_reveal(kind, label, value):
    """Underlined button matching the old DMCA disclosure. app.js turns the codes into a tel: or mailto: link."""
    return (f'<button type="button" class="dmca-reveal" data-dmca="{E(kind)}" data-chars="{_char_codes(value)}" '
            f'aria-expanded="false">{E(label)}</button>')

def dmca_agent_block():
    """The filing block. Name and address stay verbatim. Phone and email are click-to-reveal.
    A div, not a p, so the controls stay valid HTML. No inline script (CSP)."""
    _name, phone, email = dmca_values()
    rows = []
    for line in dmca_agent_lines():
        if line == f"Email: {email}":
            rows.append("Email: " + dmca_reveal("email", DMCA_EMAIL_SUMMARY, email))
        elif line == f"Phone: {phone}":
            rows.append("Phone: " + dmca_reveal("phone", DMCA_PHONE_SUMMARY, phone))
        else:
            rows.append(E(line))
    return '<div class="dmca-agent">' + "".join(f"<div>{row}</div>\n" for row in rows) + "</div>"
# Kit tip page (owner approved the footer link, card t2550s11366, 2026-12-05).
TIP_URL = "https://stationery-drop-watch.kit.com/products/keep-drop-watch-free"
TIP_LINK = f'<a href="{TIP_URL}">tip to help keep it free</a>'
TIP_LINE = f'<p class="muted tip-line">Drop Watch is free. If it\'s helped you, you can {TIP_LINK}.</p>'
TIP_ABOUT = f'<p>Running Drop Watch costs money, but it stays free for everyone. If it\'s helped you, you can {TIP_LINK}.</p>'

# One sentence, on every page footer and on About and Contact.
INDEPENDENT_NOTE = (
    "Stationery Drop Watch is an independent site. "
    "It is not affiliated with or endorsed by any brand or shop we track. "
    "Brands or shops can ask to be removed at {email}."
)

def independent_note():
    return INDEPENDENT_NOTE.format(email=plain_email())

def plain_email():
    """Visible address, not a mailto link. The comments keep Cloudflare from obfuscating it."""
    return f"<!--email_off-->{E(PUBLIC_EMAIL)}<!--/email_off-->"

def mailto_email():
    """The visible address as a mailto link (Contact, About, Privacy). Same comments, same literal address."""
    return f'<!--email_off--><a href="mailto:{E(PUBLIC_EMAIL)}">{E(PUBLIC_EMAIL)}</a><!--/email_off-->'

def jsonld(obj):
    # Keep the large ink link list inside the mobile HTML budget without dropping links.
    compact = len(obj.get("itemListElement", ())) >= 400
    payload = json.dumps(obj, ensure_ascii=False, separators=(",", ":") if compact else None).replace("</", "<\\/")
    script = '<script type="application/ld+json">' + payload + "</script>"
    if PUBLIC_EMAIL in payload:  # keep the publisher address literal in the page source
        return "<!--email_off-->" + script + "<!--/email_off-->"
    return script

def tracker_page_ld(name, fname, modified):
    """CollectionPage JSON-LD with dateModified for a tracker hub or the Lamy calendar."""
    day = modified or ""
    if day and "T" in str(day):
        day = iso_date_detroit(day)
    elif day and len(str(day)) > 10:
        day = str(day)[:10]
    data = {"@context": "https://schema.org", "@type": "CollectionPage", "name": name,
            "url": url_for(fname if str(fname).endswith("/") else str(fname) + "/")}
    if day:
        data["dateModified"] = day
    return data

# JSON-LD types that can carry dateModified. Product/Offer stay off tracker pages.
DATE_MODIFIED_TYPES = {"WebPage", "AboutPage", "CollectionPage", "Article", "Book", "ItemList", "WebSite"}

def live_check_day():
    """Calendar date of the latest stock check, matching the visible Last check banner."""
    return iso_date_detroit(stock["run_finished"])

def live_stock_page(fname):
    """True for pages whose visible copy is driven by the latest stock check."""
    if fname in ("index.html", HOBO_TRACKER, SOLDOUT_SLUG + "/", AO_SLUG + "/",
                 DOTGRID_SLUG + "/", EVERYDAY_SLUG + "/", FIELDNOTES_SLUG + "/", TOMOE_SLUG + "/"):
        return True
    if any(fname == g["slug"] + "/" for g in GROUPS):
        return True
    if any(fname == design_fname(d) for d in DESIGNS):
        return True
    if fname.startswith(EVERYDAY_SLUG + "/"):
        return True
    if INK_LIVE and (fname == INK_SLUG + "/" or fname.startswith(INK_SLUG + "/")):
        return True
    return False

def page_reviewed_day(fname):
    """Build or reviewed date for a static or editorial page."""
    if fname == "hobonichi-2027/":
        return guide_modified(build_hobonichi)
    if fname in STATIC_LASTMOD:
        return STATIC_LASTMOD[fname][:10]
    if fname == "shop/":
        return shop_lastmod()[:10]
    if fname == "follow/":
        return PRINT_DROP_LASTMOD
    if fname == "contact/":
        return "2026-11-20"
    if fname == "guides/":
        return latest(DG_GUIDE_LASTMOD, TAKEDOWN_DATE, CONTENT_LASTMOD, INKVENT_PUBLISHED,
                      XMAS_PUBLISHED, FN_GUIDE_PUBLISHED, ADHD_GUIDE_PUBLISHED)[:10]
    if any(fname == b["path"] for b in BOOK_PAGES):
        return BOOK_PAGE_DATE
    if fname in (REPORTS_SLUG + "/", REPORT_NOV_SLUG + "/"):
        return REPORT_NOV_PUBLISHED
    if fname == TN_SLUG + "/":
        return TAKEDOWN_DATE
    if fname == LAMY_SLUG + "/":
        day = lamy_lastmod()
        return iso_date_detroit(day) if day and "T" in str(day) else str(day)[:10]
    return CONTENT_LASTMOD

def page_modified_day(fname):
    """ISO date for JSON-LD dateModified: last check on live pages, reviewed date on static pages."""
    if live_stock_page(fname):
        return live_check_day()
    return page_reviewed_day(fname)

def ensure_page_dates(fname, title, ld):
    """Give every content page a dateModified on its main JSON-LD object."""
    if fname == "404.html":
        return ld
    day = page_modified_day(fname)
    out = []
    dated = False
    for obj in ld:
        item = json.loads(json.dumps(obj))
        kind = item.get("@type")
        if kind in DATE_MODIFIED_TYPES:
            if not item.get("dateModified"):
                item["dateModified"] = day
            dated = True
        elif item.get("dateModified"):
            dated = True
        out.append(item)
    if not dated:
        kind = "AboutPage" if fname == "about/" else "WebPage"
        out.insert(0, {"@context": "https://schema.org", "@type": kind,
                       "name": title_core(title), "url": url_for(fname), "dateModified": day})
    return tuple(out)

# Per-tracker accent keys (UI #12). Availability badges stay shared; accents only tint chrome.
TRACKER_ACCENT = {
    HOBO_TRACKER.rstrip("/"): "hobonichi",
    "hobonichi-restock-tracker": "hobonichi",
    DOTGRID_SLUG.rstrip("/"): "dotgrid",
    INK_SLUG.rstrip("/"): "inks",
    FIELDNOTES_SLUG.rstrip("/"): "fieldnotes",
    EVERYDAY_SLUG.rstrip("/"): "everyday",
    TOMOE_SLUG.rstrip("/"): "tomoe",
}


def tracker_accent_class(fname):
    """Body class for per-tracker accents on the hero, headings, buttons, dividers, cards, and nav.

    Guide pages keep the shared guide chrome. PR #323/#324 applied accents to tracker,
    child, brand, and product pages. Two guide slugs share a tracker prefix
    (hobonichi-techo-vs-cousin-vs-weeks/, field-notes-quarterly-editions/) and must
    not pick up tracker pills or nav accents.
    """
    key = fname.rstrip("/")
    if any(key == href.rstrip("/") for href, _ in GUIDES):
        return ""
    if key in TRACKER_ACCENT:
        return f"trk-{TRACKER_ACCENT[key]}"
    for prefix, accent in (
        ("hobonichi-techo-", "hobonichi"), ("hobonichi-weeks-", "hobonichi"),
        ("archer-and-olive-", "dotgrid"), ("dot-grid-", "dotgrid"),
        ("limited-edition-fountain-pen-ink", "inks"),
        ("field-notes-", "fieldnotes"),
        ("everyday-notebooks", "everyday"),
        ("tomoe-river-planners", "tomoe"),
    ):
        if key.startswith(prefix) or key == prefix.rstrip("-"):
            return f"trk-{accent}"
    return ""


def _page(fname, title, desc, body, ld=(), og_type="website", og_image=OG_IMAGE, og_alt=OG_ALT, noindex=False):
    url = url_for(fname)
    raw_desc = DESC_OVERRIDES.get(" ".join(str(desc).split()), " ".join(str(desc).split()))
    title = seo_title(title, home=(fname == "index.html"))  # one brand suffix on every page except the home title
    if fname != "index.html" and (len(title_core(title)) > TITLE_LIMIT or len(title) > TITLE_FULL_LIMIT):
        seo_warn("title", fname, title, TITLE_FULL_LIMIT)
    elif len(title_core(title)) > TITLE_LIMIT:
        seo_warn("title", fname, title, TITLE_LIMIT)
    if len(raw_desc) > DESC_LIMIT:  # the template ran long, so seo_desc() will cut it on a word
        seo_warn("description", fname, raw_desc, DESC_LIMIT)
    desc = seo_desc(desc)
    ld = ensure_page_dates(fname, title, ld)
    guide_page = fname in ("where-to-buy-hobonichi-2027/", "hobonichi-techo-vs-cousin-vs-weeks/", "hobonichi-january-start-vs-april-start/", JP_SLUG + "/", "best-dot-grid-journals/", GIFT_SLUG + "/", INKVENT_SLUG + "/", XMAS_SLUG + "/", FN_GUIDE_SLUG + "/", ADHD_GUIDE_SLUG + "/", ACW_SLUG + "/")  # guides sit under Guides (the calendar keeps its own nav item)
    if guide_page and og_type == "website":  # every guide is an article for link previews (SEO sweep Dec 10, 2026)
        og_type = "article"
    # Hobonichi product pages sit under the tracker. The Techo vs Cousin vs Weeks guide
    # starts with hobonichi-techo-, but it is a guide, so only Guides is current.
    hobo_page = fname.startswith(("hobonichi-techo-", "hobonichi-weeks-")) and not guide_page
    def cur(h):  # this page, or the page it sits under (product pages under the tracker, design pages under their section)
        return (h == fname or (hobo_page and h == HOBO_TRACKER) or (guide_page and h == "guides/")
                or (h in [x for x, _ in NAV_TRACKERS] and h.endswith("/") and fname.startswith(h)))
    has_signup = 'id="alerts"' in body
    if has_signup and 'data-alert-item="' not in body:
        # Guides and brand pages can share a tracker signup without listing watchable products.
        body = body.replace(ITEM_BAR_LINE, TRACKER_BAR_LINE).replace(ITEM_HINT, TRACKER_HINT)
        destination = item_tracker_link(fname, body)
        if destination:
            body = body.replace('<div class="strip-fine">', '<div class="strip-fine">' + destination, 1)
    def nav_a(h, t, cls=""):
        if h == "/#alerts":
            if not has_signup:
                t = "All alerts"
            elif fname != "index.html":
                h = "#alerts"
        attrs = f' class="{cls}"' if cls else ""
        if cur(h):
            attrs += " aria-current=page"
        return f'<a href="{h}"{attrs}>{E(t)}</a>'
    trk = "".join(nav_a(h, t) for h, t in NAV_TRACKERS)
    if LAMY_LIVE:  # the Lamy release calendar sits beside the trackers but is not one (not in NAV_TRACKERS or the count)
        trk += nav_a(LAMY_SLUG + "/", LAMY_NAV)
    # Desktop bar: The trackers sit in a Trackers dropdown
    # (details/summary, so it opens by click, tap, Enter or Space without JavaScript; app.js closes it on an
    # outside click or Escape). The summary is marked when the current page is a tracker or sits under one.
    trk_hrefs = [h for h, _ in NAV_TRACKERS] + ([LAMY_SLUG + "/"] if LAMY_LIVE else [])
    trk_cur = " is-current" if any(cur(h) for h in trk_hrefs) else ""
    bar_inner = (f'<details class="nav-dropdown{trk_cur}"><summary>Trackers</summary>'
                 f'<div class="nav-dropdown-panel">{trk}</div></details>'
                 + "".join(nav_a(h, t) for h, t in NAV))
    # Narrow screens use a Menu disclosure: every tracker, then the rest of the site (Follow us included).
    menu_inner = (f'<span class="nav-trackers">{trk}</span>'
                  f'<span class="nav-rest">{"".join(nav_a(h, t) for h, t in NAV_MENU)}</span>')
    # The wrapper is a div, not a nav: the bar and the menu are separate landmarks, never nested.
    nav = (f'<nav class="site-nav site-nav-bar" aria-label="Main">{bar_inner}</nav>'
           f'<details class="nav-menu"><summary>Menu</summary>'
           f'<nav class="site-nav site-nav-panel" aria-label="Menu">{menu_inner}</nav></details>')
    foot_items = list(NAV_TRACKERS) + ([(LAMY_SLUG + "/", LAMY_NAV)] if LAMY_LIVE else []) + [
        ("guides/", "Guides"), ("reports/", "Reports"), ("hobonichi-2027/", "2027 calendar"), ("sold-out-everywhere/", "Sold out everywhere"), ("shop/", "Shop"),
        ("follow/", "Follow us"),
        ("about/", "About"), ("/#good-to-know", "FAQ"), ("contact/", "Contact"), ("privacy/", "Privacy"), ("terms/", "Terms"), ("transparency/", "Transparency"), ("for-shops/", "For shops and brands"),
        (TIP_URL, "Tip Drop Watch")]  # owner approved, card t2550s11366, 2026-12-05
    foot_nav = "".join(f'<a href="{h}">{E(t)}</a>' for h, t in foot_items)
    ld_html = "".join(jsonld(x) for x in ld)
    body_cls = tracker_accent_class(fname)
    body_attr = f' class="{body_cls}"' if body_cls else ""
    doc = f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title><meta name="description" content="{E(desc)}">
{'<meta name="robots" content="noindex">' if noindex else f'<link rel="canonical" href="{E(url)}">'}
<meta property="og:type" content="{og_type}"><meta property="og:site_name" content="Stationery Drop Watch">
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{E(url)}"><meta property="og:locale" content="en_US">
<meta property="og:image" content="{og_image}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{E(og_alt)}">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:site" content="{X_HANDLE}">
<meta name="twitter:title" content="{E(title)}"><meta name="twitter:description" content="{E(desc)}"><meta name="twitter:image" content="{og_image}"><meta name="twitter:image:alt" content="{E(og_alt)}">
<link rel="preload" href="assets/fonts/newsreader-var.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="assets/fonts/liberation-sans-regular.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="assets/style.css?v={ASSET_V['style.css']}">
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" href="assets/brand/favicon.svg" type="image/svg+xml">
<link rel="icon" href="assets/brand/favicon-32.png" type="image/png" sizes="32x32">
<link rel="icon" href="assets/brand/favicon-96.png" type="image/png" sizes="96x96">
<link rel="icon" href="assets/brand/favicon-192.png" type="image/png" sizes="192x192">
<link rel="apple-touch-icon" href="assets/brand/apple-touch-icon.png" sizes="180x180">
<meta name="theme-color" content="#fbf6ec">
<meta name="google-site-verification" content="ehGQbmQs5JxWElUIdG8edUxqUYenrSKHsw-bf0v0YzU" />
<meta name="google-site-verification" content="TIX916oAoBcBQiw9fOlEYtdMJCR7GQYKtW67hfrmcA8" />
{ld_html}
</head><body{body_attr}>
<a class="skip" href="#content">Skip to content</a>
<header class="masthead"><div class="wrap">
  <a class="brand" href="index.html" aria-label="Stationery Drop Watch home"><picture><source media="(max-width:340px)" srcset="assets/brand/icon.svg"><img class="brand-logo" src="assets/brand/logo.svg" alt="Stationery Drop Watch" width="248" height="44"></picture></a>
  <div class="site-nav">{nav}</div>
</div></header>
<main id="content" class="wrap">{body}</main>
<footer class="foot"><div class="wrap">
  <p class="foot-brand"><img class="foot-mark" src="assets/brand/sdw-mark-footer.png" alt="" width="74" height="34" loading="lazy" decoding="async"><strong>Stationery Drop Watch</strong> checks {N_STORES} shops {CHECK_FREQ}.</p>
  <p class="muted foot-legal">&copy; {dt.datetime.now(ET).year} Stationery Drop Watch LLC. All rights reserved.</p>
  <nav class="foot-nav" aria-label="Footer">{foot_nav}</nav>
  {bookish_footer()}
  <p class="muted">Statuses come straight from each store's public product data at the time shown. Always confirm on the store's page before you plan around it.</p>
  <p class="muted">{independent_note()}</p>
  <p class="foot-badge"><a href="https://www.saashub.com/stationery-drop-watch?utm_source=badge&utm_campaign=badge&utm_content=stationery-drop-watch&badge_variant=color&badge_kind=approved" target="_blank" rel="noopener"><img class="badge-saashub" src="/assets/badges/saashub_v2_150x50.png" srcset="/assets/badges/saashub_v2_150x50.png 1x, /assets/badges/saashub_v2_300x100.png 2x" alt="Stationery Drop Watch on SaaSHub" width="150" height="63" loading="lazy"></a> <a href="/privacy/"><img class="badge-zero-cookies" src="/assets/badges/zero-cookies-badge_v2_150x50@1x.png" srcset="/assets/badges/zero-cookies-badge_v2_150x50@1x.png 1x, /assets/badges/zero-cookies-badge_v2_300x100@2x.png 2x" alt="Zero cookies: this site sets no cookies" width="150" height="63" loading="lazy"></a> <img class="badge-hamtramck" src="/assets/badges/sdw-hamtramck_FT-D_compact-pill_150x50@1x_bold.png" srcset="/assets/badges/sdw-hamtramck_FT-D_compact-pill_150x50@1x_bold.png 1x, /assets/badges/sdw-hamtramck_FT-D_compact-pill_300x100@2x_bold.png 2x" alt="Designed in Hamtramck, Michigan" width="150" height="63" loading="lazy" decoding="async"></p>
</div></footer>
<script src="assets/local-time.js?v={ASSET_V['local-time.js']}" defer></script>
<script src="assets/app.js?v={ASSET_V['app.js']}" defer></script>
</body></html>"""
    # The site is served at the domain root, so make every local link root-relative ("assets/x" -> "/assets/x").
    # "index.html" becomes "/" and directory links stay "/about/" so internal links match the canonical URLs.
    doc = LOCAL_LINK.sub(lambda m: f'{m.group(1)}="/{pretty(m.group(2))}"', doc)
    return cf_images(doc)

NEWSLETTER = "dropwatch"  # Buttondown username (kept for the cutover fallback; signups now go to Kit)
KIT_FORM_ID = "10225471"  # Kit form "Never miss a stationery restock" (data-uid ada05fa216)
# Signups post to our own Pages Function (site/functions/api/subscribe.js), which checks Cloudflare Turnstile and then
# calls the Kit API (Kit's plain HTML form post is quarantined by Kit's captcha, so it cannot be used directly).
KIT_SIGNUP_ACTION = "/api/subscribe"
# Public Turnstile sitekey for stationerydropwatch.com (managed mode). SDW_TURNSTILE_SITEKEY overrides it for local and
# preview builds (Cloudflare's always-pass test key 1x00000000000000000000AA).
TURNSTILE_SITEKEY = os.environ.get("SDW_TURNSTILE_SITEKEY", "0x4AAAAAAGM1G3F90gZdAcnK")
# Kit tag ids (hobonichi, dot-grid, inks, everyday-notebooks, field-notes, tomoe-river-planners). The form posts them as tags[]; alerts send to one tag per tracker.
# everyday-notebooks (27283429) was created Dec 12, 2026 (owner t3019u); field-notes (27299974) the same night (owner t3046u).
# tomoe-river-planners (27864106) was created Dec 26, 2026, with hidden instant:tomoe-river-planners (27864107).
# site/functions/api/subscribe.js allows the same ids.
KIT_TAGS = (("hobonichi", "26280763", "Hobonichi"), ("dot-grid", "26280764", "Dot grid journals"), ("inks", "26280765", "Limited-edition inks"),
            ("everyday-notebooks", "27283429", "Everyday notebooks"), ("field-notes", "27299974", "Field Notes"),
            ("tomoe-river-planners", "27864106", "Tomoe River planners"))
# Cadence tags (created in Kit for the signup radio and /api/email-prefs). The form posts cadence=instant|daily, not these ids.
KIT_CADENCE_TAGS = (("instant-alerts", "27596425"), ("daily-roundup", "27596334"))
# Site section -> Kit tag slug (the tracker page pre-ticks its own tag).
SECTION_KIT_TAG = {"hobonichi": "hobonichi", "dotgrid": "dot-grid", "inks": "inks", "everyday": "everyday-notebooks",
                   "fieldnotes": "field-notes", "tomoe": "tomoe-river-planners"}
KIT_PRIVACY_URL = "https://kit.com/privacy"

# Page types: trackers (home + GROUPS) use hero + .layout with a sidebar; guides and info pages use article.prose.
# Every page that offers email signup has at most one signup box, under the intro.
SIGNUP_ACTION = KIT_SIGNUP_ACTION

# One Kit list with a tag per tracker (Hobonichi, dot grid journals, limited-edition inks, everyday notebooks, Field Notes, Tomoe River planners): a subscriber gets restock emails
# for the trackers they tick, plus occasional site updates. Tracker, product and design labels name the brand or category
# on that page, never a single design or SKU. The signup note is the same on every box,
# including the shop, and mentions confirmation because Kit's form is double opt-in.
# It must not give a daily number.
# SPEED_LINE is backed by data/changes.json (Oct 26-Nov 11, 2026): of 19 restocks where we also saw the sell-out,
# 7 sold out within an hour and 14 within 6 hours. Re-check it before changing the wording.
SPEED_LINE = "Restocks often sell out within hours."
LIST_LINE = (
    "Free restock emails for the trackers you pick: Hobonichi, dot grid journals, limited-edition inks, everyday notebooks, Field Notes and Tomoe River planners. "
    "Pick at least one, plus an occasional update when we add a tracker or release something new. "
    "Unsubscribe anytime. We'll email you a confirmation link. You aren't on the list until you click it."
)
SIGNUP_COPY = {
    "alerts": ("Get an email when anything we track restocks", LIST_LINE),
    "shop": ("Get an email when anything we track restocks", LIST_LINE),
}
TAGLINE = "Never miss a stationery restock"
ONE_LIST_LABEL = "Get an email when anything we track restocks"
SIGNUP_LABELS = {
    "hobonichi": "Get an email when Hobonichi items restock",
    "dotgrid": "Get an email when dot grid journals restock",
    "inks": "Get an email when limited-edition inks restock",
    "everyday": "Get an email when everyday notebooks restock",
    "fieldnotes": "Get an email when Field Notes restock",
    "tomoe": "Get an email when Tomoe River planners restock",
}

ITEM_BAR_LINE = "Instant alerts or 8:30 PM ET daily roundup · up to 10 items with instant alerts"
TRACKER_BAR_LINE = "Whole trackers only · Instant alerts or 8:30 PM ET daily roundup"
ITEM_HINT = "Pick whole trackers, or get instant alerts for up to 10 items. Choose Add to watchlist on each product, then Finish alert setup."
TRACKER_HINT = "Pick whole trackers for restock emails. This page uses whole-tracker alerts."

def item_tracker_link(fname, body):
    """Point readers to the matching item controls where the subject is unambiguous."""
    checked = re.findall(r'id="alerts-tag-([^"]+)" checked', body)
    if checked == ["hobonichi"] or fname in ("where-to-buy-hobonichi-2027/", "hobonichi-techo-vs-cousin-vs-weeks/", JP_SLUG + "/"):
        href, label = HOBO_TRACKER, "Hobonichi"
    elif checked == ["dot-grid"] or fname == "best-dot-grid-journals/":
        href, label = SECTIONS["dotgrid"]["slug"] + "/", "dot grid journal"
    elif checked == ["everyday-notebooks"]:
        href, label = SECTIONS["everyday"]["slug"] + "/", "everyday notebook"
    else:
        return ""
    return f'<p>For individual items, visit the <a class="item-tracker-link" href="{href}">{label} tracker</a>.</p>'

def signup_for(subject=None, back=None, section=None, compact=False, item_watch=None):
    """Signup box for a product, design, or tracker page. Label is brand-level, never a single item.
    subject and back stay on the signature so older callers still work; section picks the label.
    compact is the short bar under a tracker intro.
    item_watch is False on hubs whose cards have no per-item watch control."""
    label = SIGNUP_LABELS.get(section, ONE_LIST_LABEL)
    pre = SECTION_KIT_TAG.get(section)
    if item_watch is None:
        item_watch = section not in ("inks", "fieldnotes")
    return signup(label=label, note=LIST_LINE, kicker=TAGLINE, preselect=pre, compact=compact, item_watch=item_watch)

def signup(kind="alerts", label=None, note=None, kicker=TAGLINE, preselect=None, compact=False, item_watch=True):
    """Turnstile requires JavaScript for /api/subscribe. Link to Kit if it is unavailable.
    Kit's form is double opt-in. The box is always
    id="alerts", so "#alerts" links work on every page. Every page has at most one signup form.
    Every box carries the TAGLINE kicker except the home hero, whose h1 already says it.
    preselect is a tag slug to tick by default on a tracker page; otherwise every tracker is ticked.
    compact adds signup-bar (tighter padding) and does not change fields or ids.
    The form sits in a disclosure that loads collapsed; #alerts, Add to watchlist, and
    form status messages expand it."""
    d_label, d_note = SIGNUP_COPY[kind]
    label, note = label or d_label, note or d_note
    sid = "alerts"
    eid = "email-top"
    extra = " signup-bar" if compact else ""
    kicker_html = f'<p class="strip-kicker">{E(kicker)}</p>\n    ' if kicker else ""
    # Owner approved, card t2552s11381, 2026-12-05: one tip line directly below the sign-up box.
    tip = f"\n{TIP_LINE}"
    boxes = "".join(
        f'<label class="strip-check"><input type="checkbox" name="tags[]" value="{tid}" id="{sid}-tag-{slug}"'
        f'{" checked" if (preselect is None or preselect == slug) else ""}> {E(name)}</label>'
        for slug, tid, name in KIT_TAGS)
    # Instant is the default. Cadence descriptions wrap when the hint is longer than one line.
    cadence = (
        f'<fieldset class="strip-cadence"><legend>How often should we email you?</legend>'
        f'<div class="strip-cadence-options">'
        f'<label class="strip-radio"><input type="radio" name="cadence" value="instant" id="{sid}-cadence-instant" checked>'
        f'<span class="strip-radio-copy"><span class="strip-radio-label">Instant alerts</span>'
        f'<span class="strip-radio-desc">Every restock, right away</span></span></label>'
        f'<label class="strip-radio strip-radio-daily"><input type="radio" name="cadence" value="daily" id="{sid}-cadence-daily">'
        f'<span class="strip-radio-copy"><span class="strip-radio-label">Daily roundup (8:30 PM ET)</span>'
        f'<span class="strip-radio-desc">One evening email on days your trackers have restocks</span></span></label>'
        f'</div>'
        f'<p class="item-cadence-note" hidden>Item alerts need Instant delivery, so they go out right away when those items restock. Your previous Daily or Instant choice returns when the draft list is empty.</p>'
        f'</fieldset>')
    watch_hint = ITEM_HINT if item_watch else TRACKER_HINT
    bar_heading = {"field-notes": "Get Field Notes restock emails", "inks": "Get ink restock emails"}.get(preselect, "Get restock emails")
    bar_line = ITEM_BAR_LINE if item_watch else TRACKER_BAR_LINE
    return f"""<section class="signup-strip{extra}" id="{sid}" aria-label="{E(label)}">
  <details class="signup-disclosure">
    <summary class="signup-disclosure-summary">
      <span class="signup-bar-copy">
        <span class="signup-bar-heading">{E(bar_heading)}</span>
        <span class="signup-bar-line">{bar_line}</span>
        <span class="signup-draft-badge" hidden></span>
      </span>
      <span class="signup-disclosure-toggle">
        <span class="signup-toggle-closed">Set up alerts ▾</span>
        <span class="signup-toggle-open">Close ▴</span>
      </span>
    </summary>
    <div class="signup-disclosure-body">
    <p class="signup-fallback">This form needs JavaScript for verification. You can <a href="https://stationery-drop-watch.kit.com/ada05fa216" rel="noopener" target="_blank">sign up on Kit</a> using the options there. Tracker, watchlist and delivery choices here won’t transfer.</p>
    {kicker_html}<form class="signup-form kit-signup-form" action="{SIGNUP_ACTION}" method="post" data-turnstile="1">
    <label class="strip-label" for="{eid}">{E(label)}</label>
      <div class="draft-scope" hidden>
        <p class="draft-scope-detail"></p>
        <button type="button" class="draft-scope-use" aria-pressed="false">Use saved watchlist</button>
        <button type="button" class="draft-scope-tracker" aria-pressed="false">Use trackers</button>
        <button type="button" class="draft-scope-discard">Discard saved draft</button>
      </div>
      <fieldset class="strip-trackers"><legend>What would you like to watch?</legend>{boxes}<p class="strip-item-hint">{E(watch_hint)}</p></fieldset>
      <div class="item-watch" hidden>
        <p class="item-watch-count" aria-live="polite">0 of 10 selected · Alerts still need setup</p>
        <ul class="item-watch-chips" aria-label="Draft watchlist"></ul>
        <p class="item-watch-limit" hidden>You can watch up to 10 items at once. Remove one to add another.</p>
        <p class="item-watch-draft-note"><strong>New here?</strong> Enter your email, choose <strong>Notify me</strong> and confirm by email.</p>
        <p class="item-watch-draft-note"><strong>Already subscribed?</strong> <a href="/api/email-prefs">Manage existing alerts</a>. Open the emailed link in this browser, check the items you want, choose <strong>Add reviewed draft items</strong>, then <strong>Save</strong>.</p>
        <button type="button" class="item-watch-clear">Clear list</button>
      </div>
      <input type="hidden" name="item" value="">
      <div class="item-watch-fields" hidden></div>
      {cadence}
      <div class="signup-email-row">
      <input id="{eid}" type="email" name="email_address" aria-label="{E(label)}" placeholder="you@example.com" required autocomplete="email">
      <button type="submit">Notify me</button>
      </div>
      <p class="signup-summary" aria-live="polite">We'll email the trackers and cadence you picked above.</p>
      <input type="text" name="website" class="hp-field" tabindex="-1" autocomplete="off" aria-hidden="true">
      <div class="cf-turnstile" data-sitekey="{TURNSTILE_SITEKEY}" data-appearance="interaction-only" data-theme="light" data-size="flexible"></div>
      <p class="signup-status" role="status" aria-live="polite" hidden></p>
  </form>
  <div class="strip-fine">
  <p class="signup-confirm-note strip-manage">We'll email you a confirmation link. You aren't on the list until you click it. <a href="/api/email-prefs">Manage existing alerts</a></p>
  <p class="strip-agree">By signing up, you agree to our <a href="terms/">Terms</a> (personal use only, no reselling or bots) and <a href="privacy/">Privacy notice</a>.</p>
  <details class="signup-legal">
    <summary>About these emails</summary>
    <p class="strip-note">{E(note)} Emails are sent via <a href="https://kit.com" target="_blank" rel="noopener">Kit</a>.</p>
  </details>
  </div>
    </div>
  </details>
</section>{tip}"""

def item_alert_button(cid, label=None, text="Add to watchlist"):
    """Subtle control that adds a product to the page's single signup form watch list. Not a form."""
    if not item_is_watchable(cid):
        return ""
    label = label or CANON_LABEL[cid]
    return (f'<button type="button" class="alert-item-btn" data-alert-item="{E(cid)}" '
            f'data-alert-label="{E(label)}" data-alert-text="{E(text)}" aria-pressed="false" '
            f'aria-label="{E("Add " + label + " to watchlist")}">{E(text)}</button>')

def design_canonical_ids(d):
    """Canonical ids covered by a design page's monitored listings, in stores.json order.
    Link-only shops do not make an item watchable."""
    found = {l.get("canonical") for l in design_listings(d) if l.get("canonical") in CANON_IDS}
    return [c["id"] for c in stores["canonical"] if c["id"] in found and item_is_watchable(c["id"])]

def design_item_alert_html(d):
    ids = design_canonical_ids(d)
    if not ids:
        if link_listings(d["match"]) and not design_listings(d):
            return ('<p class="item-alert-cta muted">Automatic stock alerts aren\'t available for link-only shops. '
                    'Open the shop\'s page to check stock yourself.</p>')
        return ""
    if len(ids) == 1:
        btn = item_alert_button(ids[0], d["full"], "Add to watchlist")
    else:
        btn = "".join(item_alert_button(cid, CANON_LABEL[cid], f"Add {CANON_LABEL[cid]} to watchlist") for cid in ids)
    return f'<p class="item-alert-cta">{btn}</p>'

def watchable_canonical_ids():
    """Canonical ids that static watch controls may offer: monitored listings only, never link-only-only designs."""
    ids = []
    for c in stores["canonical"]:
        cid = c["id"]
        if not CANONICAL_ITEM_RE.fullmatch(cid):
            raise SystemExit(f"canonical id is not a safe Kit item tag suffix: {cid!r}")
        if item_is_watchable(cid):
            ids.append(cid)
    return sorted(set(ids))

def write_canonical_allowlist():
    """Write the Kit item-id allowlist used by /api/subscribe. Unknown ids never reach POST /v4/tags."""
    ids = watchable_canonical_ids()
    body = ",\n".join(f"  {json.dumps(i)}" for i in ids)
    labels = ",\n".join(
        f"  {json.dumps(cid)}: {json.dumps(CANON_LABEL[cid])}"
        for cid in sorted(CANON_LABEL)
        if CANON_LABEL.get(cid)
    )
    text = ("// Generated by scripts/build_site.py from monitored canonical ids. Do not edit.\n"
            "export const CANONICAL_ITEMS = new Set([\n"
            f"{body}\n"
            "]);\n"
            "// Human-readable names for every canonical id, including items that later became link-only.\n"
            "export const CANONICAL_ITEM_LABELS = {\n"
            f"{labels}\n"
            "};\n")
    dest = ROOT / "site" / "functions" / "api"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "_canonical-items.js").write_text(text)
    if SITE.resolve() != (ROOT / "site").resolve():
        out = SITE / "functions" / "api"
        out.mkdir(parents=True, exist_ok=True)
        (out / "_canonical-items.js").write_text(text)

def spring_signup():
    """Above-the-fold Hobonichi callout on the 2027 calendar and the January vs April guide.
    Same Kit form, action, and tags as every other box. Hobonichi is pre-ticked."""
    return signup(label=SIGNUP_LABELS["hobonichi"], note=LIST_LINE, kicker="Spring 2027 restock alerts",
                  preselect="hobonichi", compact=True)

def crumbs(*trail):
    """Breadcrumb for every non-home page: Home > ... > this page. trail = (href, label) pairs; the last one is this page."""
    parts = ['<a href="index.html">Home</a>'] + [f'<a href="{h}">{E(t)}</a>' for h, t in trail[:-1]] + [f'<span aria-current="page">{E(trail[-1][1])}</span>']
    return '<nav class="crumbs" aria-label="Breadcrumb">' + ' <span aria-hidden="true">›</span> '.join(parts) + '</nav>'

def crumbs_ld(*trail):
    items = [("index.html", "Home")] + list(trail)
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": t, "item": url_for(h)} for i, (h, t) in enumerate(items)]}

def eyebrow(*parts):
    """One eyebrow format: "Section · detail · detail"."""
    return f'<p class="eyebrow">{E(" · ".join(parts))}</p>'



def editor_block(page="home"):
    """Owner's own books for one page: "home" (Hobonichi side, the default) or "dotgrid"."""
    items = []
    for b in picks["books"]:
        if b.get("hidden") or page not in b.get("pages", ["home"]):
            continue
        if b.get("coming_soon"):
            items.append(f"""<article class="book coming-soon" data-book-id="{E(b['id'])}">
  <div class="book-cover placeholder" aria-hidden="true"><span>Coming soon</span></div>
  <div class="book-body">
    <p class="eyebrow">{E(b.get('kicker',''))}</p>
    <h3>{E(b['pitch'])}</h3>
    <p>{E(b['blurb'])}</p>
    <a class="btn" href="#alerts">{E(b.get('cta','Get notified'))}</a>
  </div>
</article>""")
            continue
        details = "".join(f"<li>{E(d)}</li>" for d in b.get("details", []))
        inside = ("<p class=\"book-inside-h\">What's inside</p><ul class=\"book-inside\">"
                  + "".join(f"<li>{E(x)}</li>" for x in b["inside"]) + "</ul>") if b.get("inside") else ""
        if b.get("cover"):
            cover = f'<img src="{E(b["cover"])}" alt="{E(b.get("cover_alt") or b["title"] + " cover")}" width="200" height="300" loading="lazy">'
            cover_cls = "book-cover"
        else:  # no verified cover image: a plain title tile, never an invented cover
            cover = f'<span>{E(b.get("cover_text", b["title"]))}</span>'
            cover_cls = "book-cover placeholder"
        items.append(f"""<article class="book" data-book-id="{E(b['id'])}">
  <a class="{cover_cls}" href="{E(own_amazon_link(b['url']))}" data-own-product rel="noopener" target="_blank">
    {cover}</a>
  <div class="book-body">
    <p class="eyebrow">{E(b.get('kicker',''))}</p>
    <h3>{E(b['pitch'])}</h3>
    <p class="book-title">{E(b['title'].replace(" - ", " – "))} <span class="muted">· {E(b.get('format',''))}</span></p>
    {f"<p>{E(b['blurb'])}</p>" if b.get('blurb') else ""}
    <ul class="book-details">{details}</ul>{inside}
    <a class="btn" href="{E(own_amazon_link(b['url']))}" data-own-product rel="noopener" target="_blank">View on Amazon</a>
  </div>
</article>""")
    if not items:
        return ""
    return f"""<section class="card editor" aria-label="{E(picks['heading'])}">
  <p class="eyebrow">{E(picks['heading'])}</p>
  <div class="books">{''.join(items)}</div>
  <p class="muted small">Our own planners and journals. <a href="shop/">See them all</a>.</p>
</section>"""

# BUYABLE / NOT_BUYABLE / is_restock_event come from restock_rule (SDW-11): shared with alerts.

# 30-day restock counts (site-build only). Events map to a product by exact listing URL, never by label.
RESTOCK_WINDOW_DAYS = 30

def url_canonical_map(products=None):
    """Exact listing URL -> canonical id. Labels can differ across shops, so they are never the key."""
    rows = stock["products"] if products is None else products
    return {p["url"]: p["canonical"] for p in rows if p.get("url") and p.get("canonical")}

def restock_window_now(now=None):
    """The instant the 30-day window ends: the last check, so a rebuild of the same data stays stable."""
    if now is None:
        now = stock["run_finished"]
    if isinstance(now, str):
        now = dt.datetime.fromisoformat(now)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return now

def restock_counts_by_canonical(changes_=None, products=None, now=None, window_days=RESTOCK_WINDOW_DAYS):
    """Restock events in the last `window_days`, counted per canonical after an exact URL match."""
    now = restock_window_now(now)
    cutoff = now - dt.timedelta(days=window_days)
    url_to_canon = url_canonical_map(products)
    counts = {}
    for c in (changes if changes_ is None else changes_):
        if not is_restock_event(c):
            continue
        canon = url_to_canon.get(c.get("url"))
        if not canon:
            continue
        at = dt.datetime.fromisoformat(c["at"])
        if at.tzinfo is None:
            at = at.replace(tzinfo=dt.timezone.utc)
        if at < cutoff:
            continue
        counts[canon] = counts.get(canon, 0) + 1
    return counts

def canonical_tracking_starts(products=None):
    """Earliest first_seen per canonical: when we started tracking that product."""
    starts = {}
    for p in (stock["products"] if products is None else products):
        canon, seen = p.get("canonical"), p.get("first_seen")
        if not canon or not seen:
            continue
        if canon not in starts or seen < starts[canon]:
            starts[canon] = seen
    return starts

_URL_CANONICAL = url_canonical_map()
_RESTOCK_COUNTS_30D = restock_counts_by_canonical()
_CANONICAL_STARTS = canonical_tracking_starts()


def latest_restock_by_url(changes_=None):
    """Most recent restock timestamp per listing URL (UI #8 Recently restocked)."""
    latest = {}
    for c in (changes if changes_ is None else changes_):
        if not is_restock_event(c):
            continue
        url, at = c.get("url"), c.get("at")
        if url and at and (url not in latest or at > latest[url]):
            latest[url] = at
    return latest


_LATEST_RESTOCK = latest_restock_by_url()

def canonicals_for_listings(ls):
    """Canonical ids for these listings, from the listing row or an exact URL match."""
    out = []
    seen = set()
    for l in ls:
        canon = l.get("canonical") or _URL_CANONICAL.get(l.get("url"))
        if canon and canon not in seen:
            seen.add(canon)
            out.append(canon)
    return out

def restock_count_for_canonicals(canons, counts=None):
    counts = _RESTOCK_COUNTS_30D if counts is None else counts
    return sum(counts.get(c, 0) for c in canons)

def restock_count_for_listings(ls, counts=None):
    return restock_count_for_canonicals(canonicals_for_listings(ls), counts)

def tracking_start_for_listings(ls, starts=None):
    starts = _CANONICAL_STARTS if starts is None else starts
    found = [starts[c] for c in canonicals_for_listings(ls) if c in starts]
    if found:
        return min(found)
    return tracking_start(ls)

def tracked_full_window(started_iso, now=None, window_days=RESTOCK_WINDOW_DAYS):
    start = dt.datetime.fromisoformat(started_iso)
    if start.tzinfo is None:
        start = start.replace(tzinfo=dt.timezone.utc)
    return (restock_window_now(now) - start) >= dt.timedelta(days=window_days)

def fmt_track_date(iso):
    """Calendar date in Eastern Time, e.g. "Dec 12, 2026"."""
    t = dt.datetime.fromisoformat(iso).astimezone(ET)
    return t.strftime("%b %-d, %Y")

def restock_count_copy(count, started_iso, now=None):
    """Design-page line: full 30-day window, or the shorter window since tracking started."""
    full = tracked_full_window(started_iso, now)
    if full:
        if count <= 0:
            return "No restocks recorded in the last 30 days"
        if count == 1:
            return "Restocked once in the last 30 days"
        return f"Restocked {count} times in the last 30 days"
    day = fmt_track_date(started_iso)
    if count <= 0:
        return f"No restocks recorded since we started tracking on {day}"
    if count == 1:
        return f"Restocked once since we started tracking on {day}"
    return f"Restocked {count} times since we started tracking on {day}"

def restock_count_line_html(ls, now=None):
    """One line under a design-page hero. Empty when the page has no checked listings."""
    if not ls:
        return ""
    started = tracking_start_for_listings(ls)
    copy = restock_count_copy(restock_count_for_listings(ls), started, now)
    return f'<p class="muted small restock-count-line">{E(copy)}</p>'

def restock_badge_label(count, started_iso, now=None):
    """Compact hub badge text. Empty when the count is 0 so those rows stay clean."""
    if count <= 0:
        return ""
    times = "1 restock" if count == 1 else f"{count} restocks"
    if tracked_full_window(started_iso, now):
        return f"{times} in 30 days"
    return times

def restock_badge_html(count, started_iso, now=None):
    label = restock_badge_label(count, started_iso, now)
    if not label:
        return ""
    return f'<span class="badge restock-count">{E(label)}</span>'

def restock_badge_for_listings(ls, now=None):
    if not ls:
        return ""
    return restock_badge_html(restock_count_for_listings(ls), tracking_start_for_listings(ls), now)

def restock_badge_for_canonical(canon, now=None):
    if not canon:
        return ""
    started = _CANONICAL_STARTS.get(canon) or stock["run_started"]
    return restock_badge_html(_RESTOCK_COUNTS_30D.get(canon, 0), started, now)

def link_listings(match):
    """Link-only listings that a page's own matcher (group or design) covers."""
    return [r for r in LINK_ROWS if match(r)]

def link_status_rows(ls, compact=False):
    """Table rows for link-only listings: the shop's own page, no status and no check time."""
    rows = []
    for l in sorted(ls, key=lambda l: (shop_priority(l["store_id"]), l["store"], l["label"])):
        size, lang = listing_size(l), listing_language(l)
        country = REGION.get(l["store_id"], "")
        attrs = [f'data-store="{E(l["store_id"])}"', 'data-status="link_only"']
        if size or not compact:
            attrs.append(f'data-size="{E(size)}"')
        if lang or not compact:
            attrs.append(f'data-lang="{E(lang)}"')
        if country or not compact:
            attrs.append(f'data-country="{E(country)}"')
        rows.append(f'<tr class="link-only-row" {" ".join(attrs)}><td><a href="{E(l["url"])}" rel="noopener" target="_blank">{E(l["store"])}</a>{region_tag(l["store_id"], compact=compact)} <span class="sub variant">{E(l.get("title") or l["label"])}</span></td>'
                    f'<td>{status_badge("link_only")} <span class="sub">{LINK_HINT}</span></td>'
                    f'<td class="shop-action"><a href="{E(l["url"])}" rel="noopener" target="_blank">Check shop</a></td></tr>')
    return "".join(rows)

def link_note(ls):
    """One line under a table that has link-only rows."""
    if not ls:
        return ""
    n = len({l["store_id"] for l in ls})
    return (f'<p class="muted small link-only-note">{n} {"shop is" if n == 1 else "shops are"} listed as a link only. '
            f'We don\'t check {"its" if n == 1 else "their"} stock, so no status is shown. Open the shop\'s page to see what it has.</p>')

def listed_unchecked():
    """Link-only shops still configured in stores.json.

    An older stock.json can name a shop that was removed (Nanami Paper). The
    pages follow stores.json, which is the list the checker will write next.
    """
    allowed = {s["id"] for s in stores["stores"] if s.get("platform") not in ("shopify", "hobonichi")}
    return [n for n in stock.get("not_checked", []) if n.get("id") in allowed]

def listed_link_only():
    """Link-only shops (stores.json "link_only"): name, url and reason, for the "we list but don't check" notes."""
    return [dict(id=x["id"], name=x["name"], url=x["url"], reason="Link only for now: we don't check its stock, so no status is shown.")
            for x in stores["stores"] if x.get("link_only")]

def link_only_shops_sentence():
    names = [n["name"] for n in listed_link_only()]
    if not names:
        return ""
    return (f"{names_and(names)} {'is' if len(names) == 1 else 'are'} listed as {'a link only' if len(names) == 1 else 'links only'} for now: "
            f"we don't check {'its' if len(names) == 1 else 'their'} stock, so no status is shown.")

def link_only_clause():
    """FAQ sentence. Singular when JetPens is the only shop we link and do not check."""
    blocked = _blocked_clause()
    extra = link_only_shops_sentence()
    if blocked == "Every shop we list is checked automatically.":
        return extra or blocked
    return blocked + (" " + extra if extra else "")

def _blocked_clause():
    names = [n["name"] for n in listed_unchecked()]
    if len(names) == 1:
        return f"{names[0]} is listed as a link only, because its site blocks automated checks."
    if len(names) == 2:
        return f"{names[0]} and {names[1]} are listed as links only, because their sites block automated checks."
    if not names:
        return "Every shop we list is checked automatically."
    return f"{', '.join(names[:-1])}, and {names[-1]} are listed as links only, because their sites block automated checks."

def product_key(p):
    """Group listings of the same product across stores: canonical id, else a normalized title."""
    if p.get("canonical"):
        return p["canonical"]
    t = re.sub(r"\[[^\]]*\]", " ", p["label"].lower())
    t = re.sub(r"\b(hobonichi|techo|2027|planner)\b", " ", t)
    return "t:" + " ".join(re.findall(r"[a-z0-9&]+", t))

def sold_everywhere_html(items, status="status", shop="store_id"):
    """The sold-out sentence, inside a product group.

    Shown only when every listing in that group is sold out. A coming-soon or unchecked
    listing keeps the group quiet."""
    if not items or {item[status] for item in items} != {"sold_out"}:
        return ""
    n = len({item[shop] for item in items})
    text = (f"Sold out at every shop we track ({n} shops)." if n > 1
            else "Sold out at the only shop we track.")
    return f'<p class="muted small">{text}</p>'

# Size and language come only from fields the checker already stores (type, label, title).
# A listing that does not name one is left blank. It is never guessed, and it is never counted as in stock.
_ISO_SIZE = re.compile(r"\b(A4|A5|A6|A7|B5|B6|B7)\b", re.I)
_SIZE_RANK = {name: i for i, name in enumerate(
    ["A6", "A5", "A4", "A7", "B6", "B5", "B7", "Letter", "Square", "TN", "Pocket",
     "Weeks", "Weeks Mega", "Regular", "Card", "Large"])}
# Archer and Olive names some notebooks by a short code (LS, SQ, 8x8, TN, PS) instead of an A or B paper size.
# These plain labels apply to dot grid listings only, so the Hobonichi size logic is never touched.
_DOTGRID_SIZES = (
    ("Letter", re.compile(r"\b(?:LS|letter)\b", re.I)),
    ("Square", re.compile(r"\b(?:SQ|square|8\s*[x\u00d7]\s*8)\b", re.I)),
    ("TN", re.compile(r"\bTN\b", re.I)),
    ("Pocket", re.compile(r"\b(?:PS|pocket)\b", re.I)),
)

def listing_blob(p):
    return " ".join(x for x in (p.get("label"), p.get("title"), p.get("canonical")) if x)

def listing_size(p):
    """Named size only. Weeks and Weeks Mega are the type field. Paper sizes and Regular/Card/Large
    are read from the listing's own label or title."""
    t = p.get("type") or ""
    if t in ("Weeks", "Weeks Mega"):
        return t
    blob = listing_blob(p)
    m = _ISO_SIZE.search(blob)
    if m:
        return m.group(1).upper()
    if t.startswith("Dot grid"):
        for name, rx in _DOTGRID_SIZES:
            if rx.search(blob):
                return name
    low = blob.lower()
    if "card size" in low:
        return "Card"
    if re.search(r"\bregular(?:\s+size)?\b", low):
        return "Regular"
    if re.search(r"\blarge\b", low) or re.search(r"\bsize l\b", low):
        return "Large"
    return ""

def listing_language(p):
    """English or Japanese only when that listing's label or title says so.
    A title that names both is not treated as one language."""
    blob = " ".join(x for x in (p.get("label"), p.get("title")) if x)
    found = []
    for word in re.findall(r"\b(English|Japanese)\b", blob, re.I):
        name = "English" if word.lower() == "english" else "Japanese"
        if name not in found:
            found.append(name)
    return found[0] if len(found) == 1 else ""

def listing_family(p):
    """Hobonichi family from the same groups the restock pages already use."""
    for g in GROUPS:
        if g_sec(g) == "hobonichi" and g["match"](p):
            return g["short"], g["slug"]
    return "Other", "other"

def facet_values(items, fn):
    vals = []
    for it in items:
        v = fn(it)
        if v and v not in vals:
            vals.append(v)
    vals.sort(key=lambda v: (_SIZE_RANK.get(v, 50), v))
    return vals

def show_language_filter(items, fn):
    seen = {fn(it) for it in items}
    named = seen - {""}
    return bool(named) and ("" in seen or len(named) > 1)

def unavailable_count(n):
    return f"{n} {'listing' if n == 1 else 'listings'} unavailable"


def listing_tally(rows, summarize):
    """Keep confirmed removals separate from unsuccessful checks, including compact tracker rows."""
    active = [row for row in rows if not listing_gone(row)]
    gone = len(rows) - len(active)
    if not gone:
        return summarize(active)
    return (summarize(active) + " · " if active else "") + unavailable_count(gone)


def in_stock_tally(statuses):
    """In-stock count. unknown is not in stock, and it is not folded into the checked total."""
    n = len(statuses)
    unk = sum(s == "unknown" for s in statuses)
    inn = sum(s == "in_stock" for s in statuses)
    if not n:
        return "No listings"
    if unk == n:
        return "couldn't check this listing" if n == 1 else f"couldn't check these {n} listings"
    if unk:
        return f"{inn} of {n - unk} checked listings in stock · {unk} couldn't be checked"
    return f"{inn} of {n} listings in stock"

def shop_tally(ls):
    """Counts only listings we check. Link-only listings are named, never counted as stock or as checked."""
    return listing_tally(ls, _active_shop_tally)


def _active_shop_tally(ls):
    chk = [r for r in ls if r["st"] != "link_only"]
    links = len({r["sid"] for r in ls if r["st"] == "link_only"})
    link_bit = f" · {links} {'shop' if links == 1 else 'shops'} link only" if links else ""
    if not chk:
        return "Link only, we don't check stock"
    shops = len({r["sid"] for r in chk})
    in_shops = len({r["sid"] for r in chk if r["st"] == "in_stock"})
    if shops == 1:  # one checked shop: name it instead of "N of 1 shop in stock"
        shop = chk[0]["s"]
        if in_shops:
            phrase = f"In stock at {shop}"
        elif all(r["st"] == "unknown" for r in chk):
            phrase = f"Couldn't check {shop} this run"
        else:
            phrase = f"Not in stock at {shop}"
        lead = f"{phrase} · {in_stock_tally([r['st'] for r in chk])}" if len(chk) > 1 else phrase
        return f"{lead}{link_bit}"
    return f"{in_stock_tally([r['st'] for r in chk])} · {in_shops} of {shops} shops in stock{link_bit}"

def official_note(l):
    """Optional note from Hobonichi's own feed (checker.hobonichi_note), only on sold-out official rows.
    Older stock.json rows don't have the field, so they render as before."""
    note = l.get("official_note")
    return note if note and l.get("store_id") == "1101" and l.get("status") == "sold_out" else None

def compare_product(ls):
    """One product, every shop that lists it, so the statuses sit next to each other."""
    order = {"in_stock": 0, "preorder": 1, "coming_soon": 2, "sold_out": 3, "unknown": 4, "link_only": 5}
    ls = sorted(ls, key=lambda r: (order.get(r["st"], 9), shop_priority(r["sid"]), r["s"].lower()))
    h = ls[0]
    name = f'<a href="{E(h["dp"])}">{E(h["gn"])}</a>' if h.get("dp") and not h.get("dpl") else E(h["gn"])
    shops = len({r["sid"] for r in ls})
    bits = [E(h.get("t") or ""), f"{shops} {'shop' if shops == 1 else 'shops'}"]
    if h.get("dp"):
        bits.append(f'<a href="{E(h["dp"])}">{E(h.get("dpl") or "Design page")}</a>')
    note = sold_everywhere_html(ls, "st", "sid")
    badge = (f'<span class="badge restock-count">{E(h["rl"])}</span>' if h.get("rl")
             else restock_badge_for_canonical(h.get("c") or h.get("g") or ""))
    alert = item_alert_button(h.get("c") or "")
    items = []
    for r in ls:
        region = f' <span class="region" title="Shop\'s home country">{E(r["rg"])}</span> ' if r.get("rg") else ""
        variant = f'<span class="sub variant">{E(r["p"])}</span>' if r.get("p") and r["p"] != r.get("gn") else ""
        title = f'<span class="sub">{E(r["title"])}</span>' if r.get("title") and r["title"] not in (r.get("gn"), r.get("p")) else ""
        observed = observation_html(r)
        flag = observation_flag(r)
        dst = display_status(r)
        if listing_gone(r):
            items.append(f'<li><span class="compare-shop">{E(r["s"])}{region}{variant}{title}</span>'
                         f'{status_badge(dst, gone_confirmed=True)}{observed}</li>')
            continue
        items.append(
            f'<li><span class="compare-shop"><a href="{E(r["u"])}" target="_blank" rel="noopener">{E(r["s"])}</a>{region}{variant}{title}</span>'
            f'{status_badge(dst, gone_confirmed=bool(r.get("gc")))}{observed}{flag}'
            + (f'<span class="official-note">{E(r["on"])}</span>' if r.get("on") and r.get("st") == "sold_out" else "")
            + f'<a class="shop-action" href="{E(r["u"])}" target="_blank" rel="noopener">{"Shop" if r["st"] in ("in_stock", "preorder") else "Check shop"}</a></li>')
    anchor = f' id="{E(h["g"])}"' if re.fullmatch(r"[A-Za-z][\w-]*", h.get("g") or "") else ""
    return f'''<article class="compare"{anchor}>
  <header class="compare-head"><h3>{name}</h3>{badge}{alert}<p class="compare-tally">{E(shop_tally(ls))}</p><p class="sub">{" · ".join(b for b in bits if b)}</p>{note}</header>
  <ul class="compare-shops">{"".join(items)}</ul>
</article>'''

def family_tally(rows):
    return in_stock_tally([r["st"] for r in rows if r["st"] != "link_only"])


def tracker_static(rows):
    """No-JS listing groups. Families start closed; the summary is a real control, so they still open."""
    order = {"in_stock": 0, "preorder": 1, "coming_soon": 2, "sold_out": 3, "unknown": 4, "link_only": 5}
    fam_order = [g["slug"] for g in GROUPS if g_sec(g) == "hobonichi"] + ["other"]
    by_fam = {}
    for r in rows:
        by_fam.setdefault(r.get("fam") or "other", {}).setdefault(r["g"], []).append(r)
    parts = []
    for fam in fam_order:
        products = by_fam.get(fam)
        if not products:
            continue
        groups = sorted(products.values(), key=lambda ls: (
            min(order.get(r["st"], 9) for r in ls),
            -len({r["sid"] for r in ls}),
            ls[0].get("gn", "").lower()))
        name = groups[0][0].get("famn") or "Other"
        all_rows = [r for ls in groups for r in ls]
        body = "".join(compare_product(ls) for ls in groups)
        parts.append(f'''<details class="fam-block" id="{E(fam)}">
  <summary><span class="fam-name">{E(name)}</span><span class="fam-meta">{E(listing_tally(all_rows, family_tally))}</span></summary>
  <div class="fam-products">{body}</div>
</details>''')
    return "".join(parts)

LISTINGS_JUMP = '<a class="btn listings-jump" href="#tracker">See listings<span aria-hidden="true">↓</span></a>'


def listings_heading(key, metadata=""):
    # The homepage index also searches each item's tracker label.
    label = next(label for code, label, _ in _SEARCH_TRACKERS if code == key)
    return (f'<div class="section-head"><h2 id="listings-title" tabindex="-1" data-category="{E(label)}">'
            f'Every listing we track</h2>{metadata}</div>')


def tracker_block(prods, rows, search_hint, other_opt="", extra="", prefix=""):
    """Filterable list of every listing in `prods` (driven by assets/app.js).
    Without JavaScript the same groups are in the page, inside noscript."""
    canon = {c["id"]: c["label"] for c in stores["canonical"]}
    sids = {p["store_id"] for p in prods} | {r["sid"] for r in rows if r["st"] == "link_only"}
    store_opts = "".join(f'<option value="{E(x["id"])}">{E(x["name"])}</option>' for x in shops_led([x for x in stores["stores"] if x["id"] in sids]))
    prod_opts = "".join(f'<option value="{E(k)}">{E(v)}</option>' for k, v in canon.items() if any(p.get("canonical") == k for p in prods))
    type_opts = "".join(f'<option value="{E(t)}">{E(t)}</option>' for t in sorted({p["type"] for p in prods}))
    # In stock must be selectable even with no matches, to mirror the shortcut checkbox.
    present_status = []
    for k, v in STATUS.items():
        if k == "gone_confirmed":
            if any(listing_gone(p) for p in prods) or any(r.get("gc") for r in rows):
                present_status.append((k, v))
        elif k == "unknown":
            if any(p["status"] == "unknown" and not listing_gone(p) for p in prods):
                present_status.append((k, v))
        elif k == "in_stock" or any(p["status"] == k for p in prods):
            present_status.append((k, v))
    status_opts = "".join(f'<option value="{k}">{v}</option>' for k, v in present_status)
    if any(r["st"] == "link_only" for r in rows):
        status_opts += f'<option value="link_only">{LINK_LABEL}</option>'
    link_help = (' "Link only" means we don\'t check that shop\'s stock, so no status is shown; the link goes to the shop\'s own page.'
                 if any(r["st"] == "link_only" for r in rows) else "")
    sizes = facet_values(prods, listing_size)
    langs = [v for v in ("English", "Japanese") if any(listing_language(p) == v for p in prods)]
    size_label = (f'<label>Size<select id="f-size"><option value="">All sizes</option>'
                  + "".join(f'<option value="{E(v)}">{E(v)}</option>' for v in sizes) + '</select></label>') if len(sizes) >= 2 else ""
    lang_label = ""
    lang_note = ""
    if show_language_filter(prods, listing_language):
        lang_label = (f'<label>Language<select id="f-lang"><option value="">All languages</option>'
                      + "".join(f'<option value="{E(v)}">{E(v)}</option>' for v in langs) + '</select></label>')
        if any(not listing_language(p) for p in prods):
            lang_note = '<p class="muted small filter-note">Language is taken from the shop\'s own title. Listings that don\'t name one stay under All languages.</p>'
    country_label = country_filter_label(sids, 'id="f-country"')
    type_label = (f'<label>Type<select id="f-type"><option value="">All types</option>{type_opts}</select></label>'
                  if type_opts.count("<option") > 1 else "")
    product_label = (f'<label>Product<select id="f-product"><option value="">All products</option>{prod_opts}{other_opt}</select></label>'
                     if prod_opts or other_opt else "")
    noscript_rows = tracker_static(rows)
    metadata = f'<p class="muted small"><span id="count" role="status"></span> · {checked_line(prods)}</p>'
    return f"""<section class="card" id="tracker">
      {listings_heading("h", metadata)}
      <form class="filters" id="filters" role="search" aria-label="Filters" onsubmit="return false">
        {filter_compact_open()}
        <label class="grow">Search<input id="f-q" type="search" placeholder="Search design or shop…" aria-label="Search design or shop, for example {E(search_hint.rstrip("…"))}" autocomplete="off"></label>
        <label class="filter-instock"><input type="checkbox" id="f-instock" value="1"> In stock only</label>
        <label class="filter-sort">Sort products<select id="f-sort">
          <option value="status">Default</option>
          <option value="restocked">Recently restocked</option>
          <option value="shops">Most shops in stock</option>
          <option value="alpha">Alphabetical</option>
          <option value="added">Recently added</option>
        </select></label>
        <details class="filter-more" open>
          <summary>Filters</summary>
          <div class="filter-fields">
            {product_label}
            {type_label}
            {size_label}
            {lang_label}
            <label>Store<select id="f-store"><option value="">All stores</option>{store_opts}</select></label>
            {country_label}
            <label>Status<select id="f-status"><option value="">Any status</option>{status_opts}</select></label>
          </div>
        </details>
        <div class="filter-chips" id="filter-chips" hidden></div>
        <button type="button" class="filter-reset" id="f-reset">Clear all</button>
        {group_toggle_html()}
        {filter_compact_close()}
      </form>
      {lang_note}
      {prefix}
      <noscript><p class="muted small">Browse all listings below. Search and filters require JavaScript.</p></noscript>
      <div id="rows" class="tracker-groups"><noscript>{noscript_rows}</noscript></div>
      <button type="button" id="more" class="btn-ghost more" hidden>Show all</button>
      <p class="muted small">Groups can be collapsed. "Not yet on sale" means the store has a preview page up but isn't taking orders yet. "Couldn't check" is a failed check, not a sold-out guess. "{GONE_LABEL}" means the shop page is missing and under review.{link_help}</p>
      {region_legend(p["store_id"] for p in prods)}
      {extra}
    </section>"""

def tracker_rows(prods, out_everywhere=None, links=()):
    canon = {c["id"]: c["label"] for c in stores["canonical"]}
    fam_index = {g["slug"]: i for i, g in enumerate(g for g in GROUPS if g_sec(g) == "hobonichi")}
    rows = []
    for p in prods:
        famn, fam = listing_family(p)
        # at/since/variant counts are not drawn (the noscript and app.js use the fields below). Leaving them
        # out keeps the tracker JSON from repeating timestamps the table does not show.
        rows.append(dict(g=product_key(p), p=p["label"], gn=canon.get(p.get("canonical") or "", p["label"]), c=p.get("canonical") or "", t=p["type"], s=p["store"], sid=p["store_id"], rg=REGION.get(p["store_id"], ""), st=p["status"],
                 u=safe_href(p["url"], p.get("store_id", "")), title=p.get("title") or "",
                 sz=listing_size(p), lg=listing_language(p), famn=famn, fam=fam, fo=fam_index.get(fam, 99),
                 ck=p.get("checked_at") or ""))
        if p.get("robots_paused"):
            rows[-1]["paused"] = True
        elif availability_observation(HOBO_TRACKER, p)[1] == "Previous observation":
            rows[-1]["previous"] = True
        if p.get("gone_confirmed"):
            rows[-1]["gc"] = True  # SDW-13: app.js shows Listing unavailable · under review
        if p.get("first_seen"):
            rows[-1]["fs"] = p["first_seen"]  # UI #8 Recently added
        ra = _LATEST_RESTOCK.get(p["url"])
        if ra:
            rows[-1]["ra"] = ra  # UI #8 Recently restocked
        rank = partner_row_rank(p["store_id"])
        if rank:
            rows[-1]["pr"] = rank  # app.js lists a higher pr first within the same status (Bosc, then Laywine's)
        note = official_note(p)
        if note:
            rows[-1]["on"] = note  # app.js shows it under the shop, like compare_product does
        cid = p.get("canonical") or ""
        started = _CANONICAL_STARTS.get(cid) or stock["run_started"]
        label = restock_badge_label(_RESTOCK_COUNTS_30D.get(cid, 0), started)
        if label:
            rows[-1]["rl"] = label  # compact 30-day restock badge text; omitted when the count is 0
    for r, p in zip(rows, prods):  # design page link (FIX-09), shown on the product's group header
        dp = design_page_for([p])
        if dp:
            r["dp"] = "/" + pretty(dp)
        elif merged_parent_link([p]):  # merged design: the row stays, its link goes to the page it folded into
            r["dp"], r["dpl"] = "/" + pretty(merged_parent_link([p])[0]), merged_parent_link([p])[1]
    for p in links:  # link-only listings: no status time, no variant counts (keys left out on purpose)
        famn, fam = listing_family(p)
        r = dict(g=product_key(p), p=p["label"], gn=canon.get(p.get("canonical") or "", p["label"]), c=p.get("canonical") or "", t=p["type"], s=p["store"], sid=p["store_id"], rg=REGION.get(p["store_id"], ""), st="link_only",
                 u=safe_href(p["url"], p.get("store_id", "")), title=p.get("title") or "", sz=listing_size(p), lg=listing_language(p), famn=famn, fam=fam, fo=fam_index.get(fam, 99))
        rank = partner_row_rank(p["store_id"])
        if rank:
            r["pr"] = rank
        dp = design_page_for([p])
        if dp:
            r["dp"] = "/" + pretty(dp)
        elif merged_parent_link([p]):
            r["dp"], r["dpl"] = "/" + pretty(merged_parent_link([p])[0]), merged_parent_link([p])[1]
        rows.append(r)
    return rows

def tracking_start(ls):
    """When we started tracking these listings: the earliest first_seen in the data (never the current run)."""
    return min((l["first_seen"] for l in ls if l.get("first_seen")), default=stock["run_started"])

def shop_sets(ls):
    """Tracked shops have a listing. Checked shops have at least one listing whose status is not unknown."""
    tracked = {l["store_id"] for l in ls}
    checked = {l["store_id"] for l in ls if l["status"] != "unknown"}
    buying = {l["store_id"] for l in ls if l["status"] in BUYABLE}
    return tracked, checked, buying

def shops_checked_phrase(tracked, checked):
    """The shop part of the hero check line. "3 of 4 shops checked"; with one shop, "1 shop checked",
    or, if that one shop's check failed, a plain sentence saying so."""
    if len(tracked) == 1:
        return "1 shop checked" if checked else "the one shop we track couldn't be checked this run"
    return f"{len(checked)} of {nshops(len(tracked))} checked"

def listing_check_summary(total, counts, tracked, checked_shops):
    gone = counts["gone_confirmed"]
    checked = total - counts["unknown"] - gone
    parts = [f"{checked} of {total} listings checked successfully"]
    if gone:
        parts.append(unavailable_count(gone))
    if gone < total:
        parts.append(shops_checked_phrase(tracked, checked_shops))
    return " · ".join(parts)


def hero_facts(ls):
    """Status tiles and the line under them, from this page's listings only.
    A zero stays on the tile. Every page shows the same five tiles."""
    s = collections.Counter(map(display_status, ls))
    tracked, checked_shops, _ = shop_sets(ls)
    return f'''<p class="listing-count-label">Shop listings by status</p>
  <div class="stats five" role="group" aria-label="Shop listings by status">
    <div><b>{s["in_stock"]}</b><span>in stock</span></div>
    <div><b>{s["preorder"]}</b><span>preorder</span></div>
    <div><b>{s["sold_out"]}</b><span>sold out</span></div>
    <div><b>{s["coming_soon"]}</b><span>not yet on sale</span></div>
    <div class="unk"><b>{s["unknown"]}</b><span>couldn't check this run</span></div>
  </div>
  <p class="muted small hero-check">{scan_completed_html()} · {listing_check_summary(len(ls), s, tracked, checked_shops)}.</p>'''

def also_tracked(here):
    """The other trackers, in the same place on every tracker hero."""
    here = here if here.endswith("/") else here + "/"
    links = []
    if here != HOBO_TRACKER:
        links.append((HOBO_TRACKER, "Hobonichi tracker"))
    for k in LIVE:
        slug = SECTIONS[k]["slug"] + "/"
        if slug != here:
            links.append((slug, SECTIONS[k]["nav"]))
    if INK_LIVE and here != INK_SLUG + "/":
        links.append((INK_SLUG + "/", INK_NAV))
    return '<p class="small section-switch">Also tracked: ' + " · ".join(f'<a href="{h}">{E(t)}</a>' for h, t in links) + "</p>"

def right_now_sentence(ls):
    """Stock sentence for a hero. Shop counts come from shop_sets, the same sets as the eyebrow."""
    if not ls:
        return "none of the shops we check list this right now."
    tracked, checked, buying = shop_sets(ls)
    unk = [l for l in ls if l["status"] == "unknown"]
    buy = [l for l in ls if l["status"] in BUYABLE]
    if not checked:
        if len(ls) == 1:
            return "we couldn't reach the shop for this listing at the last check, so its status is unknown."
        return f"we couldn't check any of these {len(ls)} listings at the last check, so their status is unknown."
    listed = len(ls) - len(unk)
    listed_word = "checked listings" if unk else "listings"
    sentence = (f"{len(buy)} of {listed} {listed_word} are in stock or on preorder "
                f"at {len(buying)} of {nshops(len(checked))} checked")
    missed = len(tracked) - len(checked)
    if missed:
        sentence += f". {missed} of {nshops(len(tracked))} couldn't be checked this run"
        if len(unk) != missed:
            word = "listing" if len(unk) == 1 else "listings"
            sentence += f" ({len(unk)} {word})"
    elif unk:
        word = "listing" if len(unk) == 1 else "listings"
        sentence += f". {len(unk)} {word} couldn't be checked this run"
    return sentence + "."

def _dict_listings(ls):
    """Stock rows only. Non-dict entries are skipped so a bad row cannot crash the build."""
    return [listing for listing in (ls or []) if isinstance(listing, dict)]


def stock_item_key(listing):
    """Product key for a tracked product. Inks group by ink_id; other rows group by canonical."""
    if not isinstance(listing, dict):
        return ""
    return listing.get("ink_id") or listing.get("canonical") or listing.get("url") or ""


def stock_answer_counts(ls):
    """Count tracked products from the listings a page already renders.
    A product is in stock when any shop reports in_stock. Preorder and coming_soon
    each have their own bucket. A product with only removed listings is under
    review. A temporary failure at an active shop is still an unknown."""
    groups = {}
    for listing in _dict_listings(ls):
        key = stock_item_key(listing)
        if not key:
            continue
        groups.setdefault(key, []).append(listing)
    in_stock = preorder = coming_soon = unchecked = unavailable = 0
    for rows in groups.values():
        statuses = {display_status(row) for row in rows}
        if "in_stock" in statuses:
            in_stock += 1
        elif "preorder" in statuses:
            preorder += 1
        elif "coming_soon" in statuses:
            coming_soon += 1
        elif "unknown" in statuses:
            unchecked += 1
        elif statuses == {"gone_confirmed"}:
            unavailable += 1
    return {"items": len(groups), "in_stock": in_stock, "preorder": preorder,
            "coming_soon": coming_soon, "unchecked": unchecked, "unavailable": unavailable}


def _parse_instant(iso):
    """Aware datetime for one stored timestamp, or None when it cannot be parsed."""
    if not isinstance(iso, str) or not iso:
        return None
    try:
        parsed = dt.datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed


def last_checked_iso(ls, fallback=None):
    """Newest checked_at on these listings, compared as instants so mixed offsets sort correctly.
    Falls back to the run stamp when no row has a parseable checked_at."""
    newest = None
    newest_iso = None
    for listing in _dict_listings(ls):
        raw = listing.get("checked_at")
        parsed = _parse_instant(raw)
        if parsed is None:
            continue
        if newest is None or parsed > newest:
            newest = parsed
            newest_iso = raw
    if newest_iso:
        return newest_iso
    return fallback if _parse_instant(fallback) else None


def availability_notice(fname):
    if fname == INK_SLUG + "/":
        return ink_delay_message()
    if "checkpoint_shops" in stock:
        return "The scan is in progress. Some shops still show the previous check."
    return ""


def availability_observation(fname, row):
    """Keep paused, previous and current observations separate, including during a checkpoint."""
    status = display_status(row)
    if status == "gone_confirmed":
        return status, "", None
    if row.get("robots_paused"):
        return "paused", "", None
    checked = _parse_instant(row.get("checked_at"))
    if status not in STATUS:
        status = "unknown"
    if not checked:
        return status, "Check time unavailable", None
    if status == "unknown":
        return status, "Attempted", checked
    ink = fname == INK_SLUG + "/"
    started = _parse_instant((INK_STOCK if ink else stock).get("run_started"))
    # A checkpoint reuses the last complete run's bounds. Individual variants
    # at one shop can fall on opposite sides of that boundary.
    prior_end = _parse_instant(stock.get("run_finished")) if not ink and "checkpoint_shops" in stock else None
    previous = ((started and checked < started) or (ink and INK_CARRIED)
                or (prior_end and checked <= prior_end))
    return status, "Previous observation" if previous else "Observed", checked


def availability_details(fname, rows):
    # Summarize each shop in ordinary HTML without duplicating the listing table.
    shops = collections.defaultdict(list)
    for row in rows:
        shops[row["store"]].append(row)
    items = []
    for shop, listings in sorted(shops.items()):
        groups = collections.defaultdict(collections.Counter)
        times = collections.defaultdict(list)
        for row in listings:
            status, kind, checked = availability_observation(fname, row)
            successful = kind in ("Observed", "Previous observation")
            group = kind if successful else ""
            groups[group][status] += 1
            if successful:
                times[group].append(checked)
        parts = []
        for group in ("Observed", "Previous observation", ""):
            counts = groups[group]
            if not counts:
                continue
            labels = [f"{counts[k]} {label.lower()}" for k, label in STATUS.items()
                      if counts[k] and k != "gone_confirmed"]
            if counts["paused"]:
                labels.append(f'Check paused ({counts["paused"]})')
            if counts["gone_confirmed"]:
                labels.append(unavailable_count(counts["gone_confirmed"]))
            parts.append(E(", ".join(labels)) + ".")
            if group:
                first, last = min(times[group]), max(times[group])
                bounds = [last] if same_display_minute(first, last) else [first, last]
                stamp = " to ".join(time_tag(t.isoformat()) for t in bounds)
                parts.append(f"{group} {stamp}.")
        items.append(f'<li><strong>{E(shop)}</strong> · {" ".join(parts)}</li>')
    notice = availability_notice(fname)
    lead = f"<p>{E(notice)}</p>" if notice else ""
    return (f'<details class="shop-observations small"><summary>Stock and check times by shop</summary>'
            f'{lead}<ul class="link-list">' + "".join(items) + "</ul></details>")


def remove_old_tracker_exports():
    """Remove only files generated by the earlier draft when reusing a build directory."""
    target = SITE / "data" / "availability"
    if not target.is_dir() or target.is_symlink():
        return
    for slug, _ in NAV_TRACKERS:
        (target / (slug.rstrip("/") + ".md")).unlink(missing_ok=True)


def _join_extras(extras):
    if not extras:
        return ""
    if len(extras) == 1:
        body = extras[0]
    elif len(extras) == 2:
        body = extras[0] + ", and " + extras[1]
    else:
        body = ", ".join(extras[:-1]) + ", and " + extras[-1]
    return body[0].upper() + body[1:] + "."


def stock_answer_html(ls, run_finished=None):
    """One or two sentences under a tracker H1. Omit the block when listings or a timestamp are missing."""
    rows = _dict_listings(ls)
    if not rows:
        return ""
    iso = last_checked_iso(rows, run_finished)
    if not iso:
        return ""
    try:
        stamp = time_tag(iso)
    except (TypeError, ValueError):
        return ""
    counts = stock_answer_counts(rows)
    total = counts["items"]
    if not total:
        return ""
    product_word = "product" if total == 1 else "products"
    if counts["unavailable"] == total:
        text = f"Last checked {stamp}, all listings for {total} tracked {product_word} are unavailable and under review."
        return f'<p class="stock-answer">{text}</p>'
    if counts["unchecked"] == total:
        if total == 1:
            text = f"Last checked {stamp}, we couldn't check the 1 tracked product."
        else:
            text = f"Last checked {stamp}, we couldn't check any of the {total} tracked products."
        return f'<p class="stock-answer">{text}</p>'
    n = counts["in_stock"]
    verb = "is" if n == 1 or total == 1 else "are"
    first = (f"Last checked {stamp}, {n} of {total} tracked {product_word} {verb} in stock "
             f"at one or more shops.")
    extras = []
    if counts["preorder"]:
        p = counts["preorder"]
        extras.append(f"{p} {'is' if p == 1 else 'are'} on preorder")
    if counts["coming_soon"]:
        c = counts["coming_soon"]
        extras.append(f"{c} {'is' if c == 1 else 'are'} not yet on sale")
    if counts["unchecked"]:
        extras.append(f"{counts['unchecked']} couldn't be checked")
    if counts["unavailable"]:
        u = counts["unavailable"]
        extras.append(f"{u} {'has' if u == 1 else 'have'} only unavailable listings under review")
    second = _join_extras(extras)
    if not second:
        return f'<p class="stock-answer">{first}</p>'
    return f'<p class="stock-answer">{first} {second}</p>'


def count_line(ls, unit="listings"):
    """'X of N in stock or on preorder', counting only listings we actually checked this run.
    Failed checks are reported as their own number; we never fold them into "not in stock"."""
    return listing_tally(ls, lambda active: _active_count_line(active, unit))


def _active_count_line(ls, unit):
    n = len(ls)
    u = sum(l["status"] == "unknown" for l in ls)
    b = sum(l["status"] in BUYABLE for l in ls)
    if not u:
        return f"{b} of {n} {unit} in stock or on preorder"
    if u == n:
        return f"couldn't check {'this listing' if n == 1 else f'these {n} {unit}'} this run"
    return f"{b} of {n - u} checked {unit} in stock or on preorder · {u} couldn't be checked this run"

def pack_rows(rows):
    """Compact form of the listing rows for the page (decoded back to the same row objects by assets/app.js):
    {"k": [keys], "d": {key: [distinct values]}, "r": [[value or dictionary index per key, null = key absent]]}.
    Repeated strings (product, shop, status, family...) are stored once. Falls back to the plain list if any value is null."""
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    if any(v is None for r in rows for v in r.values()):
        return rows
    d = {}
    for k in keys:
        vals = [r[k] for r in rows if k in r]
        distinct = []
        for v in vals:
            if v not in distinct and isinstance(v, str):
                distinct.append(v)
        if len(distinct) * 3 < len(vals) and len(distinct) == len({r[k] for r in rows if k in r}):
            d[k] = distinct
    out = []
    for r in rows:
        out.append([(d[k].index(r[k]) if k in d else r[k]) if k in r else None for k in keys])
    return {"k": keys, "d": d, "r": out}

# Listing rows for the interactive tracker live in their own file, named by content hash, so the page HTML stays
# small and the file can be cached for good (cloudflare/_headers: /data/tracker/*). Every status the page shows is
# still in the HTML (the Recent restocks card and the <noscript> table), so readers without JS and crawlers see it.
TRACKER_DATA_DIR = "data/tracker"
TRACKER_DATA_FILES = {}  # site-relative path -> JSON text; written by main()

def stock_data(rows, name="hobonichi"):
    import hashlib as _h
    payload = json.dumps(pack_rows(rows), ensure_ascii=False, separators=(",", ":"))
    path = f"{TRACKER_DATA_DIR}/{name}-{_h.sha256(payload.encode()).hexdigest()[:12]}.json"
    TRACKER_DATA_FILES[path] = payload
    return f'<script id="stock-data" type="application/json" data-src="/{path}"></script>'

def soon_block():
    """Sections we plan to track but don't have listings for yet. Disappears once every one is live."""
    soon = [k for k in SECTIONS if k not in LIVE]
    if not soon:
        return ""
    items = "".join(f'<li>{E(SECTIONS[k]["name"])}</li>' for k in soon)
    return f"""<section class="card soon">
      <p class="eyebrow">Coming to the tracker</p>
      <ul>{items}</ul>
    </section>"""

# Recent restocks are a history of flips. The status pill is the latest check, not the flip.
RESTOCK_NOW_NOTE = ("The time is when it came back. "
                    '<span class="time-zone-note">Times are labeled Eastern Time.</span> '
                    "The status is the latest check.")
# Pages with a full restock log (design dicts with restock_log=True) say outright that every time is a check time.
RESTOCK_APPROX_NOTE = ("The time is when our check saw it come back, so it is approximate. "
                       '<span class="time-zone-note">Times are labeled Eastern Time.</span> '
                       "The status is the latest check.")

def availability_now(url):
    """Latest known availability for one listing URL.

    Uses the current stock check only. The restock event's `to` value is the status at that
    moment, not availability now. A missing, conflicting, or unrecognized check is not in stock.
    Ink listings live in data/inks/stock.json, so they are checked there when the URL is not
    a planner or notebook row.
    """
    hits = [p for p in stock["products"] if p.get("url") == url]
    if not hits:
        hits = [p for p in INK_ROWS if p.get("url") == url]
    statuses = {display_status(p) for p in hits}
    if len(statuses) == 1:
        st = next(iter(statuses))
        if st in STATUS:
            return st, STATUS[st]
    return "unknown", "No current check"


def listing_now(url):
    """Current listing row and the check time for that tracker run."""
    hits = [p for p in stock["products"] if p.get("url") == url]
    if len(hits) == 1:
        return hits[0], hits[0].get("checked_at") or stock.get("run_finished")
    ihits = [p for p in INK_ROWS if p.get("url") == url]
    if len(ihits) == 1:
        return ihits[0], ihits[0].get("checked_at") or INK_STOCK.get("run_finished") or stock.get("run_finished")
    return None, stock.get("run_finished")


def ago_phrase(iso, now=None):
    """Relative age for homepage restock and check stamps. Clock times stay on tracker feeds."""
    if not iso:
        return "just now"
    now = now or dt.datetime.now(dt.timezone.utc)
    then = dt.datetime.fromisoformat(iso)
    if then.tzinfo is None:
        then = then.replace(tzinfo=dt.timezone.utc)
    secs = max(0, int((now - then.astimezone(dt.timezone.utc)).total_seconds()))
    mins = secs // 60
    if mins < 1:
        return "just now"
    if mins < 60:
        return f"{mins} min ago"
    hours = mins // 60
    if hours < 24:
        return "1 hr ago" if hours == 1 else f"{hours} hr ago"
    days = hours // 24
    return "1 day ago" if days == 1 else f"{days} days ago"

def restock_groups(events):
    """One group per listing URL, newest event first. A different shop, variant, or edition has a different URL."""
    groups, order = {}, []
    for c in events:
        key = c.get("url") or ""
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(c)
    return [groups[k] for k in order]

_FEED_COLOR_TAIL = re.compile(
    r"(?: · | \| | - )("
    r"Navy Blue|Sapphire Blue|Purple 26|Purple26|Midnight Blue|"
    r"Iris|Anise|Black|Midnight|Orange|Peacock|Poppy|Purple|Rosewood|Sage|Sapphire|Silver|Turquoise|"
    r"Raspberry|Beige|Tangerine|Yellow|Lilac|Taupe|White|Navy"
    r")\s*$",
    re.I,
)
_FEED_COLOR_IN = re.compile(r"\bin ([A-Za-z][A-Za-z0-9 ]+?)(?:\s+-\s+|$)", re.I)
_FEED_COLOR_DOTTED = re.compile(
    r"\b(Navy Blue|Sapphire Blue|Black|Navy|Sage)\b(?:\s*[·|-]\s*(?:Dotted|Dotgrid|Dot Grid))?\s*$",
    re.I,
)
_FEED_COLOR_MID = re.compile(
    r"Hardcover\s*-\s*(Navy Blue|Sapphire Blue|Black|Navy|Sage)\s*-",
    re.I,
)


def restock_variant_bits(product, label):
    """Color and size named by this listing, for feed rows that share a base product title."""
    title = product.get("title") or ""
    bits = []
    size = listing_size(product)
    if size and size.lower() not in (label or "").lower():
        bits.append(size)
    color = ""
    m = _FEED_COLOR_TAIL.search(title)
    if m:
        color = m.group(1)
    if not color:
        m = _FEED_COLOR_IN.search(title)
        if m:
            color = m.group(1).strip()
    if not color:
        m = _FEED_COLOR_MID.search(title)
        if m:
            color = m.group(1)
    if not color:
        m = _FEED_COLOR_DOTTED.search(title)
        if m:
            color = m.group(1)
    if color and color.lower() not in (label or "").lower() and color not in bits:
        bits.append(color)
    return bits


def restock_feed_label(event):
    """Feed link text. Shared base titles (Goalbook colors, Leuchtturm colors) get the variant color/size."""
    label = event.get("label") or ""
    hits = [p for p in stock["products"] if p.get("url") == event.get("url")]
    if len(hits) != 1:
        return label
    product = hits[0]
    siblings = [p for p in stock["products"]
                if p.get("store_id") == product.get("store_id") and p.get("label") == product.get("label")]
    if len(siblings) < 2:
        return label
    extra = [bit for bit in restock_variant_bits(product, label) if bit]
    return label + "".join(f" · {bit}" for bit in extra) if extra else label


def restock_feed_item(c, extra=""):
    """One listing: current availability, the newest restock, and any earlier ones in this list collapsed."""
    events = c if isinstance(c, list) else [c]
    newest = events[0]
    st, status_label = availability_now(newest["url"])
    feed_label = restock_feed_label(newest)
    ex = extra(newest) if callable(extra) else extra
    earlier = events[1:]
    history = ""
    if earlier:
        n = len(earlier)
        word = "restock" if n == 1 else "restocks"
        rows = "".join(f'<div class="feed-earlier">restocked {time_tag(old["at"])}</div>' for old in earlier)
        history = f'<details class="feed-history"><summary>Earlier {word} ({n})</summary>{rows}</details>'
    # Current status leads. A restock that has since sold out is not styled as still available.
    tone = {"in_stock": "live", "preorder": "hold", "sold_out": "sold"}.get(st, "past")
    return f"""<li class="feed-item" data-tone="{tone}" data-now="{E(st)}"><span class="feed-now">now <span class="badge {E(st)}">{E(status_label)}</span></span>
  <span class="feed-body">{listing_link(newest['url'], feed_label, st)} <span class="muted">at {E(newest['store'])}</span>
  {ex}<span class="feed-when">restocked {time_tag(newest['at'])}</span></span>{history}</li>"""

def restock_feed(events, extra="", feed_id="restocks", limit=None):
    """Grouped restocks, newest first. `limit` is how many listings to show, not how many flips.
    All shows every listing with its latest status; In stock now is CSS-only and hides the rest.
    Without :has support (or without CSS) the controls stay hidden and every row shows."""
    groups = restock_groups(events)
    if limit is not None:
        groups = groups[:limit]
    fid = E(feed_id)
    items = "".join(restock_feed_item(g, extra) for g in groups)
    return f"""<div class="restocks" id="{fid}">
  <div class="feed-controls" role="radiogroup" aria-label="Which restocks to show">
    <label><input type="radio" name="{fid}-view" class="restock-all" checked> All</label>
    <label><input type="radio" name="{fid}-view" class="restock-in"> In stock now</label>
  </div>
  <ol class="feed">{items}</ol>
  <p class="feed-empty muted small" hidden>None of these are in stock now.</p>
</div>"""


JUST_STATUS = {
    "in_stock": "In stock at last check",
    "preorder": "Preorder at last check",
    "coming_soon": "Not yet on sale",
    "sold_out": "Sold out",
    "unknown": "Couldn't check",
    "gone_confirmed": GONE_LABEL,
}


def just_restocked_item(events, category, href, now=None):
    """One homepage Just restocked card: category, live status, restock age, check age, Visit shop, watch when sold through."""
    group = events if isinstance(events, list) else [events]
    newest = group[0]
    row, checked_at = listing_now(newest["url"])
    st, _status_label = availability_now(newest["url"])
    status_label = JUST_STATUS.get(st, "Couldn't check")
    feed_label = restock_feed_label(newest)
    tone = {"in_stock": "live", "preorder": "hold", "sold_out": "sold"}.get(st, "past")
    watch = ""
    if st == "sold_out":
        cid = (row or {}).get("canonical") or ""
        if item_is_watchable(cid):
            watch = " " + item_alert_button(cid, feed_label, text="Add to watchlist")
        else:
            watch = ' <a class="just-watch" href="#alerts">Watch</a>'
    earlier = group[1:]
    history = ""
    if earlier:
        n = len(earlier)
        word = "restock" if n == 1 else "restocks"
        rows = "".join(
            f'<div class="feed-earlier">Restocked {elapsed_tag(old["at"])}</div>'
            for old in earlier)
        history = f'<details class="feed-history"><summary>Earlier {word} ({n})</summary>{rows}</details>'
    visit = "" if st == "gone_confirmed" else f'<a class="just-visit" href="{E(newest["url"])}" rel="noopener" target="_blank">Visit shop</a>'
    badge = (f'<span class="badge gone_confirmed">{GONE_LABEL}</span>' if st == "gone_confirmed"
             else f'<span class="badge {E(st)}">{E(status_label)}</span>')
    restock_iso = newest["at"]
    check_iso = checked_at or newest["at"]
    return f"""<li class="feed-item just-item" data-tone="{tone}" data-now="{E(st)}">
  <span class="just-cat"><a class="hub-tag" href="{E(href)}">{E(category)}</a></span>
  <span class="feed-now">{badge}</span>
  <span class="feed-body">{listing_link(newest['url'], feed_label, st, "just-title")}
  <span class="muted just-store">at {E(newest['store'])}</span>
  <span class="feed-when"><span class="just-restock-label">Restocked</span> {elapsed_tag(restock_iso)}</span>
  <span class="feed-checked"><span class="just-check-label">Checked</span> {elapsed_tag(check_iso)}</span>
  <span class="just-actions">{visit}{watch}</span></span>{history}</li>"""


def just_restocked_feed(groups, limit=12, now=None):
    """Homepage Just restocked list. Wide screens show three rows; See all reveals the rest."""
    shown = groups[:limit]
    items = "".join(just_restocked_item(g["events"], g["category"], g["href"], now) for g in shown)
    more = ""
    if len(shown) > 3:
        more = '<p class="just-more"><a href="#restocked-all">See all →</a></p>'
    elif shown:
        more = '<p class="just-more"><a href="#restocked">See all →</a></p>'
    return f"""<div class="restocks just-restocks" id="hub-restocks">
  <div class="feed-controls" role="radiogroup" aria-label="Which restocks to show">
    <label><input type="radio" name="hub-restocks-view" class="restock-all" checked> All</label>
    <label><input type="radio" name="hub-restocks-view" class="restock-in"> In stock now</label>
  </div>
  <ol class="feed" id="restocked-all">{items}</ol>
  <p class="feed-empty muted small" hidden>None of these are in stock now.</p>
  {more}
</div>"""

def build_hobo_tracker():
    """The full Hobonichi tracker (the old homepage), now at HOBO_TRACKER. Copy, FAQ and FAQ schema unchanged."""
    prods = hobo_products()  # Hobonichi section only; dot grid shops live on their own page
    s = collections.Counter(map(display_status, prods))
    urls = {p["url"] for p in prods}
    restocks = [c for c in changes if c["url"] in urls and is_restock_event(c)]
    restocks.sort(key=lambda c: c["at"], reverse=True)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=14)
    recent = [c for c in restocks if dt.datetime.fromisoformat(c["at"]) >= cutoff]
    if recent:
        feed_html = f'<p class="muted small">{RESTOCK_NOW_NOTE}</p>' + restock_feed(recent, feed_id="hobo-restocks", limit=12)
    else:
        start = tracking_start(prods)
        lead = "No restocks spotted yet." if not restocks else "No restocks in the last 14 days."
        feed_html = f"""<div class="empty"><p><strong>{lead}</strong> Tracking started {time_tag(start)}.
  A restock shows up here the moment a sold-out item flips back to in stock or preorder between two checks.</p>
  <p class="muted">Right now: {s['sold_out']} tracked listings are sold out and {s['coming_soon']} aren't on sale yet. Those are the ones we're watching.{f" {s['unknown']} couldn't be checked this run." if s['unknown'] else ""}</p></div>"""

    # table data (embedded so the page works without fetch)
    rows = tracker_rows(prods, links=[r for r in LINK_ROWS if section_of(r) == "hobonichi"])
    unchecked = listed_unchecked() + listed_link_only()
    not_checked = "".join(f'<li><a href="{E(n["url"])}" rel="noopener" target="_blank">{E(n["name"])}</a>: <span class="muted">{E(n["reason"] or "")}</span></li>' for n in unchecked)
    unchecked_summary = "Store we list but don't check automatically" if len(unchecked) == 1 else "Stores we list but don't check automatically"

    faq_html, faq_ld = tracker_good_to_know(HOBO_NOTE_Q, HOBO_NOTE)
    more = "".join(f'<li><a href="{g["slug"]}/">{E(g["short"])}</a></li>' for g in GROUPS if g_sec(g) == "hobonichi")
    more += explore_items()
    tracker_html = tracker_block(prods, rows, "Moomin, Cousin, Midnight Blue…", '<option value="__other">Other 2027 items</option>',
        f'<details class="muted small"><summary>{unchecked_summary}</summary><ul>{not_checked}</ul></details>',
        prefix=hobo_design_nav())
    body = f"""
{crumbs((HOBO_TRACKER, "Hobonichi tracker"))}
<section class="hero">
  {eyebrow("Hobonichi Techo 2027", f"{len({p['store_id'] for p in prods})} Hobonichi shops", f"{N_STORES} across all trackers", f"checked {CHECK_FREQ}")}
  <h1>Hobonichi 2027 restock tracker</h1>
  {stock_answer_html(prods, stock.get("run_finished"))}
  {LISTINGS_JUMP}
  <p class="lede">We check the official Hobonichi store and independent shops for sold-out Hobonichi planners and covers, and tell you when they come back.</p>
  {christmas_order_line()}
  {signup_for(section="hobonichi", compact=True)}
  {hero_facts(prods)}
  {unchecked_detail(prods)}
  {also_tracked(HOBO_TRACKER)}
  {availability_details(HOBO_TRACKER, prods)}
</section>

<div class="layout solo">
  <div class="main-col">
    <section class="card" id="restocked">
      <h2>Recent restocks</h2>
      {feed_html}
    </section>
    {tracker_html}{print_drop_tracker_card()}
    {faq_html}
    <section class="card"><p class="eyebrow">More restock pages</p><ul class="link-list">{more}</ul></section>
    {guides_block()}
    {soon_block()}
  </div>
</div>
{stock_data(rows)}
"""
    n_shops = len({p['store_id'] for p in prods if p['store_id'] in HOBO_SHOPS} | ({r['store_id'] for r in LINK_ROWS if section_of(r) == "hobonichi"} if COUNT_LINK_ONLY_IN_SHOP_TOTALS else set()))
    hobo_products_seen, hobo_item_rows = set(), []
    for p in sorted(prods, key=lambda p: (p.get("canonical") or "~", p["store"])):
        key = p.get("canonical") or p["url"]
        # Skip a gone URL before deduplication so another shop can represent the design.
        if listing_gone(p) or key in hobo_products_seen:
            continue
        hobo_products_seen.add(key)
        hobo_item_rows.append(p)
    hobo_items = {"@context": "https://schema.org", "@type": "ItemList",
                  "name": "Hobonichi Techo 2027 restock tracker: listings we track",
                  "numberOfItems": len(hobo_item_rows), "itemListElement": [
                      {"@type": "ListItem", "position": i + 1, "name": p.get("label") or p.get("title") or "", "url": p["url"]}
                      for i, p in enumerate(hobo_item_rows)]}
    return page(HOBO_TRACKER, "Hobonichi Techo 2027 restock tracker",
                f"Is your Hobonichi Techo 2027 back in stock? Live restock status for Original A6, Cousin A5, Weeks and covers at {n_shops} shops, checked {CHECK_FREQ}.",
                body, ld=(tracker_page_ld("Hobonichi Techo 2027 restock tracker", HOBO_TRACKER, stock.get("run_finished")),
                          faq_ld, crumbs_ld((HOBO_TRACKER, "Hobonichi tracker")), hobo_items))

HUB_TRACKERS = {  # one line per tracker card on the hub homepage
    "hobonichi": ("Hobonichi Techo 2027", "Original A6, Cousin A5, the English Planner A6, HON, Weeks, Weeks Mega and covers, at the official store and independent shops."),
    "dotgrid": ("Dot grid journals", ""),  # short homepage blurb is filled in below; official-store detail stays on the hub
    "everyday": ("Everyday notebooks", "Leuchtturm1917, Rhodia, Archer and Olive, Hobonichi, Stalogy, Mnemosyne, Tomoe River, Sterling Ink, Aura Estelle, Wonderland 222, Yu-Sari, Iroful and LIFE notebooks, plus Leuchtturm1917 2027 planners."),
    "fieldnotes": ("Field Notes", "Quarterly and limited editions, special series and core memo books, pack by pack, at independent shops."),
    "tomoe": ("Indie Tomoe River planners", "2027 planners on Tomoe River paper from Sterling Ink, TAKE A NOTE, Aura Estelle and Wonderland 222."),
}
HUB_FAQ = ("How often do you check the shops?", "What do you track?",
           'What do "Not yet on sale" and "Couldn\'t check" mean?',
           "How do restock alerts work?", "Which shops do you check?", "Do you sell planners?",
           "Can I use alerts for reselling?")

def hub_art(kind):
    """Small inline drawing in the existing palette. Not a retailer or manufacturer photo."""
    common = 'viewBox="0 0 160 64" width="160" height="64" aria-hidden="true" focusable="false"'
    ink, paper, accent, sage = "#2d2a32", "#fffdf8", "#c1553b", "#5f8a6b"
    if kind == "hobonichi":
        body = f'<rect x="52" y="6" width="56" height="52" rx="3" fill="{paper}" stroke="{ink}" stroke-width="2"/><path d="M52 16 h56" stroke="{accent}" stroke-width="8"/><path d="M96 6 v16 l5-3 5 3 V6" fill="{accent}"/><path d="M64 30 h32 M64 38 h32 M64 46 h18" stroke="{sage}" stroke-width="2" stroke-linecap="round"/>'
    elif kind == "dotgrid":
        # Portrait journal on the same center as the other icons (80, 32).
        # The terracotta band clears the corner radius; the sage bookmark sits in that band.
        # The square 7×5 grid is centered in the page below the band.
        dots = "".join(f'<circle cx="{x}" cy="{y}" r="1.5" fill="{ink}"/>'
                       for x in range(59, 102, 7) for y in range(23, 52, 7))
        body = (f'<rect x="51" y="6" width="58" height="52" rx="3" fill="#f4ecdc" stroke="{ink}" stroke-width="2"/>'
                f'<path d="M51 14 h58" stroke="{accent}" stroke-width="6"/>'
                f'<path d="M75 6 v11 l5-3 5 3 V6" fill="{sage}"/>{dots}')
    elif kind == "everyday":
        # A ruled notebook on the same center (80, 32): sage band, terracotta margin line, ink rules.
        rules = "".join(f'<path d="M58 {y} h44" stroke="{ink}" stroke-width="1.4" stroke-linecap="round"/>' for y in range(24, 54, 6))
        body = (f'<rect x="51" y="6" width="58" height="52" rx="3" fill="{paper}" stroke="{ink}" stroke-width="2"/>'
                f'<path d="M51 14 h58" stroke="{sage}" stroke-width="6"/>'
                f'<path d="M64 18 v36" stroke="{accent}" stroke-width="1.6"/>{rules}')
    elif kind == "fieldnotes":
        # A kraft memo book on the same center (80, 32): two staples on the spine, an ink title band, sage rules.
        rules = "".join(f'<path d="M64 {y} h32" stroke="{sage}" stroke-width="1.6" stroke-linecap="round"/>' for y in (38, 44, 50))
        body = (f'<rect x="56" y="4" width="48" height="56" rx="3" fill="#e9d6b4" stroke="{ink}" stroke-width="2"/>'
                f'<path d="M60 14 v6 M60 44 v6" stroke="{ink}" stroke-width="2.4" stroke-linecap="round"/>'
                f'<rect x="64" y="14" width="32" height="12" rx="1.5" fill="{ink}"/>'
                f'<path d="M68 20 h24" stroke="{paper}" stroke-width="2" stroke-linecap="round"/>'
                f'<path d="M100 4 v14 l-4 -3 -4 3 V4" fill="{accent}"/>{rules}')
    elif kind == "tomoe":
        # A dated planner on the same center (80, 32): terracotta week band, sage day columns.
        cols = "".join(f'<path d="M{x} 28 v22" stroke="{sage}" stroke-width="1.6" stroke-linecap="round"/>' for x in (66, 80, 94))
        body = (f'<rect x="52" y="6" width="56" height="52" rx="3" fill="{paper}" stroke="{ink}" stroke-width="2"/>'
                f'<path d="M52 16 h56" stroke="{accent}" stroke-width="8"/>'
                f'<path d="M96 6 v16 l5-3 5 3 V6" fill="{accent}"/>{cols}'
                f'<path d="M60 34 h40 M60 42 h40" stroke="{ink}" stroke-width="1.4" stroke-linecap="round"/>')
    elif kind == "inks":
        # An ink bottle on the same center (80, 32): terracotta cap, sage ink line.
        body = (f'<rect x="72" y="6" width="16" height="10" rx="2" fill="{accent}" stroke="{ink}" stroke-width="2"/>'
                f'<path d="M66 20 h28 l4 6 v26 a4 4 0 0 1 -4 4 h-28 a4 4 0 0 1 -4 -4 v-26 z" fill="{paper}" stroke="{ink}" stroke-width="2" stroke-linejoin="round"/>'
                f'<path d="M66 16 h28 v4 h-28 z" fill="{ink}"/>'
                f'<path d="M64 38 h32 v14 a2 2 0 0 1 -2 2 h-28 a2 2 0 0 1 -2 -2 z" fill="{sage}"/>')
    elif kind == "notice":
        # A letter on the same center (80, 32): envelope flap in terracotta, two sage lines.
        body = (f'<rect x="50" y="12" width="60" height="42" rx="3" fill="{paper}" stroke="{ink}" stroke-width="2"/>'
                f'<path d="M51 13 L80 36 L109 13" fill="none" stroke="{accent}" stroke-width="3" stroke-linejoin="round"/>'
                f'<path d="M60 46 h18 M60 50 h12" stroke="{sage}" stroke-width="2" stroke-linecap="round"/>')
    else:
        body = f'<rect x="54" y="8" width="52" height="48" rx="2" fill="{paper}" stroke="{ink}" stroke-width="2"/><path d="M54 20 h52" stroke="{sage}" stroke-width="6"/><path d="M66 32 h28 M66 40 h28" stroke="{ink}" stroke-width="1.6" stroke-linecap="round"/>'
    return f'<svg {common}>{body}</svg>'

def unchecked_detail(rows):
    """Explain exactly the unresolved listing count without printing raw errors."""
    categories = {
        "checks paused": 0,
        "options with different stock levels": 0, "shop data unavailable": 0,
        "other unverified listings": 0,
    }
    for row in rows:
        if display_status(row) != "unknown":
            continue
        error = str(row.get("error") or "")
        if row.get("robots_paused"):
            reason = "checks paused"
        elif error.startswith("named variants do not share one availability"):
            reason = "options with different stock levels"
        elif error.startswith("HTTP 404 on .js"):
            reason = "shop data unavailable"
        else:
            reason = "other unverified listings"
        categories[reason] += 1
    count = sum(categories.values())
    if not count:
        return ""
    items = "".join(f"<li>{reason.capitalize()} ({amount})</li>"
                    for reason, amount in categories.items() if amount)
    unit = "listing" if count == 1 else "listings"
    return (f'<details class="check-reasons small"><summary>Why we couldn’t check {count} {unit}</summary>'
            f'<ul>{items}</ul><p>Missing shop data alone doesn’t mean a product is sold out '
            'or that the shop removed the listing.</p></details>')


def tracker_extra(promo):
    return f'<details class="tracker-extra"><summary>Printable planner pages</summary>{promo}</details>'


def trust_strip(prods):
    """Shops, cadence, last check, and the honest checked-successfully count. No availability bar."""
    counts = collections.Counter(map(display_status, prods))
    unknown, gone = counts["unknown"], counts["gone_confirmed"]
    checked = len(prods) - unknown - gone
    missed = (f' <span class="trust-miss">{unknown} couldn\'t be checked this run.</span>'
              if unknown else "")
    if gone:
        missed += f' <span class="trust-miss">{nshops(gone, "listing")} unavailable and under review.</span>'
    # One pattern on every card: the figure first, the short label after it in the text.
    # "Every 30 min" is the same half-hour check; other pages still say CHECK_FREQ.
    facts = f'''<ul class="trust" aria-label="Inventory monitoring">
  <li><b>{N_STORES}</b> <span>shops checked</span></li>
  <li><b>Every 30 min</b> <span>check interval</span></li>
  <li><b class="trust-when">{elapsed_tag(stock["run_finished"])}</b> <span>last check</span></li>
  <li><b>{checked} of {len(prods)}</b> <span>listings checked successfully</span>{missed}</li>
</ul>'''
    # Clip sits beside the cards, about their height on a wide screen. Decorative only (UI #13): hide from screen readers.
    return f'''<div class="trust-with-clip">
  {facts}
  <img class="clip" src="assets/brand/clip.webp" width="360" height="539" sizes="(max-width:700px) 84px, 67px" alt="" role="presentation" aria-hidden="true" loading="lazy" decoding="async">
</div>'''


def scan_warning(prods):
    """Visible banner when a significant share of this scan could not be checked."""
    total = len(prods)
    unknown = sum(display_status(p) == "unknown" for p in prods)
    if not total or unknown / total < 0.10:
        return ""
    return (f'<p class="scan-warn" role="status">{unknown} of {total} listings couldn\'t be checked this run. '
            f'Some statuses may be older than the last scan.</p>')


def how_we_check(prods):
    """Coverage detail sits behind a disclosure so the homepage intro stays short."""
    return f'''<details class="how-check" id="how-we-check">
  <summary>How we check stock</summary>
  <p>We read each shop's public product data {CHECK_FREQ}. A listing we could not check stays marked unresolved instead of guessed as in stock or sold out. <span class="time-zone-note">Times are labeled Eastern Time.</span></p>
  {trust_strip(prods)}
  {unchecked_detail(prods)}
</details>'''


def find_bar():
    """Compact homepage search. Without JavaScript the form opens the Hobonichi tracker search.
    With JavaScript, app.js loads the search index on focus and shows matches under the field."""
    return """<div class="find-bar">
  <form class="find-form" id="find-form" action="/hobonichi-restock-tracker/" method="get" role="search" aria-label="Find my item">
    <label id="find-label" for="find-q">Find my item</label>
    <div class="find-row">
      <span class="find-field"><input id="find-q" type="search" name="q" placeholder="Planner, dot grid, ink, pen…" autocomplete="off" enterkeyhint="search" spellcheck="false" role="combobox" aria-expanded="false" aria-controls="find-list" aria-autocomplete="list" aria-haspopup="listbox" aria-keyshortcuts="/ Control+K Meta+K"><kbd class="find-kbd" aria-hidden="true">/</kbd></span>
      <button type="submit">Search</button>
    </div>
    <p id="find-count" class="find-count" role="status" aria-live="polite"></p>
    <div id="find-actions" hidden>
      <button type="button" id="find-clear" class="filter-reset">Clear search</button>
      <a href="#trackers">Browse trackers</a>
    </div>
    <ul id="find-list" class="find-list" role="listbox" aria-label="Matching items" hidden></ul>
  </form>
</div>"""


def category_quick_links():
    """Six tracker shortcuts under homepage search. Text links wrap on a narrow screen."""
    labels = {"dotgrid": "Dot grid", "everyday": "Notebooks", "fieldnotes": "Field Notes", "tomoe": "Planners"}
    links = [(HOBO_TRACKER, "Hobonichi")]
    for key in LIVE:
        if key in labels:
            links.append((SECTIONS[key]["slug"] + "/", labels[key]))
    if INK_LIVE:
        links.append((INK_SLUG + "/", "Inks"))
    items = "".join(f'<a href="{href}">{E(label)}</a>' for href, label in links)
    return f'<nav class="quick-cats" aria-label="Tracker categories">{items}</nav>'

def build_index():
    """Hub homepage: search, tracker shortcuts, recent restocks, tracker cards, signup, guides, FAQ.
    Our own products are not on this page. The header and footer Shop links go to /shop."""
    prods = stock["products"]
    s = {k: sum(p["status"] == k for p in prods) for k in STATUS}
    keys = ["hobonichi", *LIVE]
    href = {"hobonichi": HOBO_TRACKER, **{k: SECTIONS[k]["slug"] + "/" for k in LIVE}}
    cards = []
    for k in keys:
        ps = section_products(k)
        st = collections.Counter(map(display_status, ps))
        name, line = HUB_TRACKERS[k]
        if k == "dotgrid":
            # Short homepage blurb only. Official-store / independent-shop detail stays on the hub.
            line = f"Flagship notebooks from {dotgrid_checked_brand_names()}, plus Archer and Olive refills."
        bits = [f"{N_SEC[k]} shops"]
        if st["preorder"]:
            bits.append(f'{st["preorder"]} on preorder')
        if st["gone_confirmed"]:
            bits.append(unavailable_count(st["gone_confirmed"]))
        if st["unknown"]:
            bits.append(f'{st["unknown"]} couldn\'t be checked')
        # in_stock is status == "in_stock" only. unknown is not counted as in stock.
        cards.append(f"""<li class="hub-card"><a href="{href[k]}">
  <span class="hub-art">{hub_art(k)}</span>
  <h3 id="hub-h-{k}">{E(name)}</h3><p>{E(line)}</p>
  <p class="hub-count" id="hub-c-{k}"><b>{st["in_stock"]}</b> of {len(ps)} listings in stock <span class="muted small">{E(" · ".join(bits))}</span></p>
  <span class="hub-go">View tracker</span></a></li>""")
    if INK_LIVE:
        ist = collections.Counter(map(display_status, INK_ROWS))
        ibits = [nshops(N_INK)]
        if ist["preorder"]:
            ibits.append(f'{ist["preorder"]} on preorder')
        if ist["coming_soon"]:
            ibits.append(f'{ist["coming_soon"]} not yet on sale')
        if ist["gone_confirmed"]:
            ibits.append(unavailable_count(ist["gone_confirmed"]))
        if ist["unknown"]:
            ibits.append(f'{ist["unknown"]} couldn\'t be checked')
        cards.append(f"""<li class="hub-card"><a href="{INK_SLUG}/">
  <span class="hub-art">{hub_art("inks")}</span>
  <h3 id="hub-h-inks">Limited-edition inks</h3><p>{E(INK_HUB_LINE)}</p>
  <p class="hub-count" id="hub-c-inks"><b>{ist["in_stock"]}</b> of {len(INK_ROWS)} listings in stock <span class="muted small">{E(" · ".join(ibits))}</span></p>
  <span class="hub-go">View tracker</span></a></li>""")
    # The takedown notice card left the homepage on Nov 23, 2026 (owner t1797u). The notice page itself stays live at
    # /{TN_SLUG}/, in the sitemap, and linked from the gift guide.
    sec_of_url = {p["url"]: section_of(p) for p in prods}
    restocks = [c for c in changes if c["url"] in sec_of_url and is_restock_event(c)]
    ink_urls = {r["url"] for r in INK_ROWS} if INK_LIVE else set()
    restocks += [c for c in INK_CHANGES if c.get("url") in ink_urls and is_restock_event(c)]
    restocks.sort(key=lambda c: c["at"], reverse=True)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=14)
    recent = [c for c in restocks if dt.datetime.fromisoformat(c["at"]) >= cutoff]
    short = {"hobonichi": "Hobonichi", "dotgrid": "Dot grid", "everyday": "Notebooks",
             "fieldnotes": "Field Notes", "tomoe": "Planners", "inks": "Inks"}
    grouped = []
    for events in restock_groups(recent):
        url = events[0]["url"]
        if url in ink_urls:
            grouped.append({"events": events, "category": "Inks", "href": "/" + INK_SLUG + "/"})
        else:
            sec = sec_of_url.get(url, "hobonichi")
            grouped.append({"events": events, "category": short.get(sec, "Hobonichi"),
                            "href": "/" + href.get(sec, HOBO_TRACKER)})
    scan_rows = prods + (INK_ROWS if INK_LIVE else [])
    if grouped:
        feed_html = just_restocked_feed(grouped, limit=12)
    else:
        start = tracking_start(prods)
        lead = "Nothing new has appeared yet." if not restocks else "Nothing new in the last 14 days."
        feed_html = f"""<div class="empty"><p><strong>{lead}</strong> Tracking started {time_tag(start)}.
  A restock shows up here the moment a sold-out item flips back to in stock or preorder between two checks.</p>
  <p class="muted">Right now: {s['sold_out']} tracked listings are sold out and {s['coming_soon']} aren't on sale yet.</p></div>"""
    guides = "".join(f'<li><a href="{h}">{E(t)}</a>{f"<p class=\"muted small\">{E(guide_blurb(h))}</p>" if h in GUIDE_BLURBS else ""}</li>' for h, t in GUIDES)
    faq_html, faq_ld = faq_block(only=HUB_FAQ, sid="good-to-know")
    stock_run = stock.get("run_finished")
    ink_run = INK_STOCK.get("run_finished") if INK_LIVE else None
    if stock_run and ink_run and ink_run != stock_run:
        scan_html = f'Last scan · stock {elapsed_tag(stock_run)} · ink {elapsed_tag(ink_run)}'
    elif stock_run:
        scan_html = f'Last scan {elapsed_tag(stock_run)}'
    else:
        scan_html = "Last scan"
    body = f"""
<section class="hero">
  <div class="studio" aria-hidden="true"></div>
  <h1>Never miss a stationery <em>restock.</em></h1>
  <p class="lede">Search live stock for Hobonichi, dot grid journals, notebooks, Field Notes, planners and inks.</p>
  {find_bar()}
  {category_quick_links()}
  <div class="scan-ribbon">
    <p class="stat-strip">{tracker_count_label()} · {N_STORES} shops · Checked {CHECK_FREQ} · {scan_html}</p>
    {how_we_check(scan_rows)}
  </div>
  {ink_delay_notice()}
  {scan_warning(scan_rows)}
</section>

<section class="card just-restocked" id="restocked" aria-labelledby="just-restocked-h">
  <div class="section-head">
    <h2 id="just-restocked-h">Just restocked</h2>
  </div>
  <p class="muted small">Newest first. Last 14 days. Restock time and the latest availability check are labeled separately.</p>
  {feed_html}
</section>

<p class="small section-switch">More on the site: <a href="hobonichi-2027/">2027 calendar</a> · {f'<a href="{LAMY_SLUG}/">Lamy release calendar</a> · ' if LAMY_LIVE else ""}<a href="guides/">Guides</a> · <a href="shop/">Shop</a> · <a class="nobr" href="sold-out-everywhere/">Sold out everywhere</a>.</p>

<section class="hub-trackers" id="trackers" aria-labelledby="trackers-h">
  <h2 id="trackers-h" tabindex="-1">Pick a tracker</h2>
  <ul class="hub-grid{' five' if len(cards) == 5 else ''}">{"".join(cards)}</ul>
</section>

<p class="alerts-cta"><a href="#alerts">Still looking? Set up restock alerts</a></p>
<span id="signup" class="sr">Restock alerts</span>
{signup(kicker=None)}

<section class="card" id="guides">
  <h2>Guides</h2>
  <ul class="link-list hub-guides">{guides}</ul>
  <p class="small"><a href="guides/">All guides →</a></p>
</section>

{print_drop_card()}

{faq_html}
"""
    site_ld = {"@context": "https://schema.org", "@type": "WebSite", "name": "Stationery Drop Watch", "url": BASE,
               "description": f"Restock checks {CHECK_FREQ} for Hobonichi Techo 2027 planners and covers across the official store and independent shops, and, in separate sections, {non_hobonichi_phrase()}.",
               "publisher": organization()}
    return page("index.html", "Hobonichi, dot grid and ink restock tracker",
                f"Live stock at {N_STORES} shops: Hobonichi Techo 2027, dot grid journals, everyday notebooks, Field Notes, Tomoe River planners and inks.",
                body, ld=(site_ld, faq_ld))

def build_hobonichi():
    body = """
<article class="prose guide">
""" + crumbs(("guides/", "Guides"), ("hobonichi-2027/", "2027 calendar")) + eyebrow("Guide", "Hobonichi Techo 2027", guide_updated(build_hobonichi)) + """
<h1>Hobonichi Techo 2027 release dates &amp; restock calendar</h1>
<p class="lede">Hobonichi sells its planners in two big drops a year, and popular covers can sell out within minutes. Here's how the 2027 season has gone so far and when stock usually comes back.</p>
""" + spring_signup() + """
<h2 class="sr">2027 timeline</h2>
<ol class="timeline">
  <li><time>Aug 25, 2026</time><div><h3 class="tl">Previews go up</h3><p>Shops post the 2027 lineup as "out of stock" or "coming soon" pages. They aren't sold out; they're just not on sale yet. <a href="#s-papermouse">[Paper Mouse]</a></p></div></li>
  <li><time>Aug 31, 2026 · 10 PM ET</time><div><h3 class="tl">Official online launch (January-start planners)</h3><p>September 1, 2026 at 11:00 AM Japan time (August 31, 2026 at 10:00 PM ET / 9:00 PM CT) is the official Hobonichi Store's online launch time <a href="#s-1101">[Hobonichi]</a> <a href="#s-faq-release">[Hobonichi, release time]</a>. Indie shops split online and in-store times. Hobonichi's FAQ says each retail store opens at its own store hours <a href="#s-faq-schedule">[Hobonichi, sale schedule]</a>.<br>Paper Mouse opened online Aug 31 at 10 PM ET and in-store Sep 1 at 11 AM ET <a href="#s-papermouse">[Paper Mouse]</a>.<br>Atlas opened online Aug 31 at 9 PM CT, with retail expected the week of September 7. Atlas warned that popular styles and collaborations "often sell out within minutes." <a href="#s-atlas">[Atlas]</a></p></div></li>
  <li><time>Sep 30 – Oct 1, 2026</time><div><h3 class="tl">Second fall wave</h3><p>Hobonichi notes that some products begin sales on October 1 <a href="#s-1101">[Hobonichi]</a>.<br>One Piece sales began October 1, 2026 at 11:00 AM Japan time (September 30, 2026 at 10:00 PM ET). One Piece 2027 editions are January-start and Monday-start only <a href="#s-hon">[Hobonichi]</a>.<br>Paper Mouse, a US shop, listed the Weeksdays 2027 desk calendar in this wave, plus a large restock of earlier sell-outs (as preorders at some shops) <a href="#s-papermouse">[Paper Mouse]</a>.</p></div></li>
  <li><time>Early–mid Oct 2026</time><div><h3 class="tl">First restocks land at indie shops</h3><p>Atlas expected its first restock in early October. Paper Mouse's shipment arrived October 15 and preorders began shipping. <a href="#s-atlas">[Atlas]</a> <a href="#s-papermouse">[Paper Mouse]</a></p></div></li>
  <li><time>Feb 1, 2027</time><div><h3 class="tl">Spring launch (April-start planners)</h3><p>The official Hobonichi Store launches April-start planners on February 1, 2027 at 11:00 AM Japan time (January 31, 2027 at 9:00 PM ET) <a href="#s-1101">[Hobonichi]</a>. Other shops start at their own opening hours. Hobonichi has not published the Spring 2027 cover and book lineup yet. Hobonichi says Spring 2027 paper products, including Techo books, cannot be shipped to the EU and won't be sold through Amazon or retailers there <a href="#s-eu">[Hobonichi]</a>.</p></div></li>
  <li><time>Aug 1, 2027</time><div><h3 class="tl">Planned launch: Hobonichi Techo 2028</h3><p>Hobonichi says it plans to move its sales date from September 1 to August 1, starting with the Hobonichi Techo 2028 lineup going on sale in 2027. It hasn't announced the 2028 lineup or the launch time yet. <a href="#s-2028-date">[Hobonichi]</a></p></div></li>
</ol>

<h2>Which 2027 books have an April-start</h2>
<p>April-start is only available for the Japanese Original (A6), the Japanese Cousin (A5), and the Japanese Weeks <a href="#s-faq-april">[Hobonichi]</a> <a href="#s-hon">[Hobonichi]</a>.</p>
<p>These do not come in an April-start edition:</p>
<ul>
  <li>English Original, Cousin, and Weeks</li>
  <li>the Planner</li>
  <li>Avec</li>
  <li>Weeks Mega (English and Japanese)</li>
  <li>HON (Japanese and English, A6 and A5)</li>
  <li>One Piece Original</li>
  <li>Moomin Weeks Japanese Special Edition</li>
  <li>Day-Free</li>
  <li>5-Year and Large 5-Year</li>
</ul>
<p>Many January-start products return for April-start. Sold-out January-start items may be restocked for the April-start launch, some items are April-only, and fabric availability can change the lineup <a href="#s-faq-spring">[Hobonichi]</a>. Choosing between the two: <a href="hobonichi-january-start-vs-april-start/">January-start vs April-start</a>.</p>

<h2>When will Hobonichi 2027 restock?</h2>
<p>There’s no single date for the next Hobonichi restock. A release date doesn’t guarantee that a sold-out design will return. Check availability by shop for the <a href="hobonichi-techo-2027-original-a6/">Original A6</a>, <a href="hobonichi-techo-2027-cousin-a5/">Cousin A5</a> or <a href="hobonichi-weeks-2027/">Weeks</a>. Each listing shows when the shop was checked.</p>
<p>While some standard planners and accessories may be replenished, special or limited collaborations may only be available during the initial launch <a href="#s-atlas">[Atlas]</a>. Paper Mouse says almost every item has been restocked at least once after launch in past years <a href="#s-papermouse">[Paper Mouse]</a>.</p>
<p>Hobonichi posts restock decisions on each product page. "If there is no notice, a restock has not been decided or is under consideration" <a href="#s-faq-restock">[Hobonichi]</a>. Restock notification emails apply only to Techo books and Drawer Pouches, not accessories or stationery, and they do not guarantee a purchase <a href="#s-faq-restock">[Hobonichi]</a>.</p>
<p>Sold-out official Hobonichi Store rows on our <a href=\"""" + HOBO_TRACKER + """#tracker">tracker</a> show that product-page note directly: "Official store notes a restock is planned," "Restock undecided at official store," or "Sales ended at official store."</p>

<section class="card" id="ordering-direct">
  <h2>Ordering direct from Hobonichi (1101.com)</h2>
  <ul>
    <li>Normal dispatch is 1–3 business days, and up to 10 business days after a new release. Restocked items may take longer. Check the product page <a href="#s-1101">[Hobonichi]</a>.</li>
    <li>New Year holidays: from December 26, 2026 to January 5, 2027 Japan time, the Hobonichi Store is closed. Orders for items in stock are still accepted while the Hobonichi Online Store is closed. Orders received during the closure are shipped in the order they were received. If items with different shipping dates are ordered together, nothing is shipped until all items in the order are available. For international orders and domestic (Japan) orders, the final shipment of the year is December 29 (for orders placed by December 27), and shipments after the holidays are from January 4 onward. Email inquiries sent after 5:00 PM on December 25 Japan time are answered starting January 6th, in the order they were received <a href="#s-new-year">[Hobonichi]</a>.</li>
    <li>Combined orders ship together once the latest item is ready <a href="#s-1101">[Hobonichi]</a>.</li>
    <li>International orders ship from Japan via FedEx. Customs and import fees vary by country, and Hobonichi cannot estimate them in advance <a href="#s-1101">[Hobonichi]</a>.</li>
    <li>EU customers: Hobonichi says it will temporarily suspend sales of 2027 paper products (Techo books, HON, Weeks, notebooks, memo pads, sticky notes, stickers) to the EU, including Northern Ireland, on its official site starting 11:00 AM JST on December 15, 2026 (9:00 PM ET on December 14). The suspension is scheduled to last until early to mid-January 2027, and the resumption date may change. Standalone covers are not affected <a href="#s-eu">[Hobonichi]</a>.</li>
    <li>Hobonichi's January-start store-exclusive bonus (a Plain Old Acorn Charm and a 3-Color Jetstream Ballpoint Pen) has ended at the Hobonichi Online Store. On Sept 29, 2026 Hobonichi said both items 'have both reached the prepared quantity for the January-start version and are no longer available through the Hobonichi Online Store' <a href="#s-exclusive-end">[Hobonichi]</a>. Its notice doesn't say whether its physical stores still have them.</li>
  </ul>
</section>

<h2>How to not miss it</h2>
<ul>
  <li>Check several shops. When one store sells out, another often still has stock. That's the whole point of the <a href=\"""" + HOBO_TRACKER + """#tracker">tracker</a>.</li>
  <li>Live stock by product: """ + " · ".join(f'<a href="{g["slug"]}/">{E(g["short"])}</a>' for g in GROUPS if not g.get("aux")) + """.</li>
  <li>Shipping times and customs notes are in <a href="#ordering-direct">Ordering direct from Hobonichi</a> above.</li>
  <li>Which shops have it right now: <a href="where-to-buy-hobonichi-2027/">where to buy the Hobonichi Techo 2027</a>. Choosing a size: <a href="hobonichi-techo-vs-cousin-vs-weeks/">Techo vs Cousin vs Weeks</a>.</li>
  <li><a href="#alerts">Sign up for alerts</a> (above) for free restock emails for Hobonichi, dot grid journals, limited-edition inks, everyday notebooks, Field Notes and Tomoe River planners. You can unsubscribe anytime.</li>
</ul>

<h2>Sources</h2>
<ol class="sources">
  <li id="s-1101"><a href="https://www.1101.com/store/techo/en/2027/pc/shopping_guide/" rel="noopener" target="_blank">Hobonichi Techo 2027 shopping guide</a>, Hobonichi (official). Official online launch time, the February 1, 2027 Spring launch, and shipping.</li>
  <li id="s-2028-date"><a href="https://www.1101.com/store/techo/en/information/#JUw3PAxKW2" rel="noopener" target="_blank">Notice Regarding a Change in Release Date of the Hobonichi Techo 2028</a>, Hobonichi (official, updated October 20, 2026). The planned August 1 sales date, starting with the 2028 lineup.</li>
  <li id="s-hon"><a href="https://www.1101.com/store/techo/en/magazine/hon/" rel="noopener" target="_blank">Hobonichi 2027 lineup page</a>, Hobonichi (official). One Piece sale time and which books have an April-start.</li>
  <li id="s-exclusive-end"><a href="https://www.1101.com/store/techo/en/information/#wQD2SxMBpY" rel="noopener" target="_blank">Notice Regarding the End of the 2027 Hobonichi Store Exclusive</a>, Hobonichi (official, September 29, 2026). The January-start bonus items are no longer available through the Hobonichi Online Store.</li>
  <li id="s-eu"><a href="https://www.1101.com/store/techo/en/information/#JvVidWHMnG" rel="noopener" target="_blank">Important Notice for Customers Shipping to the EU: Regarding the Purchase of Paper Products</a>, Hobonichi (official, December 1, 2026). The EU sales suspension for 2027 paper products and the Spring 2027 EU shipping limits.</li>
  <li id="s-new-year"><a href="https://www.1101.com/store/techo/en/information/#Ob5V6v0Hrm" rel="noopener" target="_blank">Notice of shipping and inquiries during the New Year Holidays</a>, Hobonichi (official, December 16, 2026). Store closure from December 26, 2026 to January 5, 2027 Japan time, and the year-end shipping and inquiry schedule.</li>
  <li id="s-faq-april"><a href="https://www.1101.com/store/techo/en/faq/articles/4889929315230.html" rel="noopener" target="_blank">April-start editions</a>, Hobonichi FAQ (official). Which 2027 books come in April-start.</li>
  <li id="s-faq-spring"><a href="https://www.1101.com/store/techo/en/faq/articles/4889951964190.html" rel="noopener" target="_blank">Spring lineup guidance</a>, Hobonichi FAQ (official). How April-start overlaps with sold-out January-start items.</li>
  <li id="s-faq-restock"><a href="https://www.1101.com/store/techo/en/faq/articles/4889935437854.html" rel="noopener" target="_blank">Restock notices</a>, Hobonichi FAQ (official). Product-page restock decisions, and which items restock emails cover.</li>
  <li id="s-faq-release"><a href="https://www.1101.com/store/techo/en/faq/articles/4889938317854.html" rel="noopener" target="_blank">Official store release time</a>, Hobonichi FAQ (official). The 11:00 AM Japan time official Hobonichi Store online release time.</li>
  <li id="s-faq-schedule"><a href="https://www.1101.com/store/techo/en/faq/articles/4889935445534.html" rel="noopener" target="_blank">Sale schedule</a>, Hobonichi FAQ (official). The annual February 1 April-start schedule, and each retail store opening at its own hours.</li>
  <li id="s-papermouse"><a href="https://www.thepapermouse.com/pages/hobonichi-faq" rel="noopener" target="_blank">Hobonichi FAQ</a>, The Paper Mouse. Online and in-store launch times, the Weeksdays 2027 desk calendar, the October 15 arrival, and restock history.</li>
  <li id="s-atlas"><a href="https://www.atlasstationers.com/blogs/news/hobonichi-faq-2027" rel="noopener" target="_blank">Hobonichi FAQ – 2027</a>, Atlas Stationers. Online launch time, retail expected the week of September 7, sell-out warning, the early-October restock, and which standard planners and accessories may be replenished.</li>
</ol>
""" + design_links_block() + related_block("hobonichi-2027/") + """
</article>"""
    return page("hobonichi-2027/", "Hobonichi 2027 release dates & restock calendar · Stationery Drop Watch",
                "Hobonichi 2027 release dates and restocks: when the Spring April-start books go on sale on February 1, launch dates so far, and how stock usually returns.",
                body, ld=(crumbs_ld(("guides/", "Guides"), ("hobonichi-2027/", "2027 calendar")),
                          {"@context": "https://schema.org", "@type": "Article", "headline": "Hobonichi Techo 2027 release dates & restock calendar",  # the visible H1
                           "datePublished": "2026-10-25", "dateModified": guide_modified(build_hobonichi), "url": url_for("hobonichi-2027/"), "image": OG_IMAGE,  # published: first commit of the page
                           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
                           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}),
                og_type="article")

def related_block(current):
    """Same closing card on every guide: the other guides, then the live restock pages."""
    others = "".join(f'<li><a href="{h}">{E(t)}</a></li>' for h, t in GUIDES if h != current)
    pages = " · ".join(f'<a href="{g["slug"]}/">{E(g["short"])}</a>' for g in GROUPS if not g.get("aux"))
    return f"""<section class="card related" aria-label="More guides and restock pages">
  <h2>More guides</h2>
  <ul>{others}</ul>
  <p class="small">Live stock: <a href="{HOBO_TRACKER}">Hobonichi tracker</a> · {pages}</p>
  <p class="small">Our own planners and journals: <a href="shop/">the shop</a>.</p>
</section>"""

def build_privacy():
    fname = "privacy/"
    body = f"""
<article class="prose">
{crumbs((fname, "Privacy"))}
{eyebrow("Privacy", updated_on(STATIC_LASTMOD["privacy/"]))}
<h1>Privacy</h1>
<p class="lede">What this site collects, who handles it, and how to reach us. In short: your email address if you sign up for alerts, plus page-view and performance statistics from Cloudflare Web Analytics. The site sets no cookies and runs no ad trackers.</p>
<h2>Email alerts (Kit)</h2>
<p>If you sign up for restock alerts, your email address and the trackers you pick (Hobonichi, dot grid journals, limited-edition inks, everyday notebooks, Field Notes, Tomoe River planners) go to <a href="https://kit.com" target="_blank" rel="noopener">Kit</a>, the service that stores the list and sends the emails. Kit sends a confirmation email first; we only add the address to the list after you click the link. We use it only to send restock alerts for the trackers you chose, management links you request, and occasional site updates. Every restock alert and site update includes an unsubscribe link, and you can also email us to be removed. Kit's own privacy policy is at <a href="https://kit.com/privacy" target="_blank" rel="noopener">kit.com/privacy</a>.</p>
<p>If you pick specific items (up to 10) instead of a full tracker, we store those items' tags in Kit so we only email you when those items restock.</p>
<p>When you sign up you choose how often we email you. Instant alerts send every restock right away, which can mean multiple emails per day when items drop. Daily roundup is one evening email at 8:30 PM ET covering only the trackers you picked, with what's still in stock and what's already sold out. You can switch later from a link in a restock email, or use Manage existing alerts on the signup box. Both open a form at stationerydropwatch.com/api/email-prefs. The link in our current restock emails is the same for everyone and doesn't contain your email address or a personal code. Enter your email address on that form and pass a Cloudflare Turnstile check. If the address is subscribed, we email it a management link through Cloudflare Email Sending. That link carries a random token rather than your email address. Our server temporarily keeps a record in Cloudflare KV storage that matches the token to your address. Opening the management link doesn't change anything. Choose your preferences, press Save, and pass another Turnstile check, and we update Kit only after that. Each management link works once and expires after 1 day.</p>
<p>Some earlier restock emails had a preference link that included the subscriber's email address. That continued for a short time after Dec 28, 2026, when this notice began saying those links used a random token instead. If you open one of those older links, Cloudflare and our server still receive it, but our server doesn't use or save the address. It takes you to the form described above and changes nothing.</p>
<p>Kit tracks basic email opens and link clicks, for example through Kit tracking links such as click.kit-mail3.com and a standard open pixel, so we can see whether restock alerts are read and clean out inactive addresses. Those are email delivery stats, separate from this website, which sets no cookies and runs no ad trackers.</p>
<p>Clicking unsubscribe stops future alerts by placing your address on a suppression list so we don't re-email you, whereas emailing {mailto_email()} permanently deletes your record from Kit.</p>
<p>We never sell, rent, or share subscriber emails. Alerts run on your consent, and you can email {mailto_email()} anytime to request access, export, or permanent deletion. Data is processed in the United States. The site and alerts are for people 13 and older. If a child under 13 signed up, email {mailto_email()} and we will delete it.</p>
<p>The signup form and the email-preference pages are protected from bots by <a href="https://www.cloudflare.com/application-services/products/turnstile/" target="_blank" rel="noopener">Cloudflare Turnstile</a>, an anti-spam check. On those pages, your browser loads a script from Cloudflare (challenges.cloudflare.com) and, when you submit, sends Cloudflare a token that we verify on our server. Cloudflare may look at things like your IP address and browser details to tell people from bots, and may use browser storage for that, under <a href="https://www.cloudflare.com/privacypolicy/" target="_blank" rel="noopener">its privacy policy</a>. The signup form goes through our own server at stationerydropwatch.com/api/subscribe, which passes your email address, chosen trackers, and Instant or Daily choice to Kit and doesn't store them itself. Management-link requests and preference changes go through stationerydropwatch.com/api/email-prefs. When you request a link, our server checks with Kit whether the address you entered is subscribed. If it is, our server creates a temporary token record in Cloudflare KV storage and passes your address and the link to Cloudflare Email Sending for delivery. When you save a change, our server looks up the token in that storage to find your address, uses up the token, and updates Kit. A token record lasts no more than 1 day. To slow automated abuse, those two endpoints keep a short-lived salted hash of the visitor's IP address for the current ten-minute window. The raw IP address is not written into that abuse-protection store.</p>
<h2 id="email-you-send-us">Email you send us</h2>
<p>Email sent to {mailto_email()} is received in a <a href="https://proton.me" target="_blank" rel="noopener">Proton Mail</a> inbox run by Proton AG, our email provider for that address. Your message, your email address and the name your email account shows are stored there under <a href="https://proton.me/legal/privacy" target="_blank" rel="noopener">Proton's privacy policy</a>. We use them to answer you, to carry out a removal or deletion request, and to keep a record of what we said. Writing to us does not add you to the alert list.</p>
<h2>Hosting</h2>
<p>The site is hosted on Cloudflare Pages. Cloudflare handles standard request data, such as your IP address, to deliver and protect the site. See <a href="https://www.cloudflare.com/privacypolicy/" target="_blank" rel="noopener">Cloudflare's privacy policy</a>.</p>
<p>The site uses <a href="https://www.cloudflare.com/web-analytics/" target="_blank" rel="noopener">Cloudflare Web Analytics</a>, a cookie-free analytics service from our host, Cloudflare. It loads a small script (beacon.min.js from static.cloudflareinsights.com) that counts page views and measures how pages perform, and sends those counts to this site at /cdn-cgi/rum. The statistics we can see include pages visited, referrer, browser and device type, country, and load times. Cloudflare says Web Analytics collects the minimum information needed to show how a site performs and does not track individual end users across its customers' Internet properties.</p>
<p>This site doesn't set its own cookies and doesn't run ad trackers.</p>
<h2 id="browser-storage">Browser storage on this device</h2>
<p>If you click Add to watchlist, this site keeps a draft list in your browser's local storage under the name <code>sdw-draft-watchlist</code>. The draft holds the product ids and labels you picked, not your email address. A second local-storage name, <code>sdw-draft-cadence</code>, remembers whether you had Instant or Daily selected before the draft switched the form to Instant. Even after a successful signup, the draft stays on this device. When you use Manage existing alerts on this browser, a verified save removes only the items confirmed on your watchlist. You can also discard the draft, clear the list or clear this site's stored data in your browser. We receive your item choices when you submit them through signup or Manage existing alerts. Closing the tab does not erase the draft. We do not use session storage for the draft.</p>
<h2 id="how-long-we-keep-it">How long we keep it</h2>
<ul>
<li><strong>Alert signups (Kit):</strong> until you unsubscribe. After you unsubscribe, Kit keeps your address marked as unsubscribed so we don't re-email you. If you email {mailto_email()}, we delete your record from Kit completely. The short-lived management-link and delivery records described below expire on their own schedules, and we'll remove a Cloudflare suppression entry for your address if you ask.</li>
<li><strong>Email you send us:</strong> for as long as it helps us answer you and keep a record of our reply. We delete it sooner if you ask.</li>
<li><strong>Page-view statistics:</strong> Cloudflare Web Analytics keeps the full beacon data for 7 days, then rolls it into combined figures (about a tenth of the original volume). Its dashboard shows the previous six months, per <a href="https://developers.cloudflare.com/web-analytics/faq/" target="_blank" rel="noopener">Cloudflare's Web Analytics FAQ</a>. We see totals such as pages visited, not individual people.</li>
<li><strong>Hosting and anti-spam check:</strong> Cloudflare keeps standard request data and Turnstile check data under its own policies. The code behind our signup form doesn't save your email address—it only passes your signup to Kit. For alert management links, our server keeps the records described below. It does keep a salted hash of the visitor's IP address for up to ten minutes, only to count signup and preference posts from the same network. The raw IP address is not stored in that abuse-protection cache. After the window ends, the hash expires. The form still passes the email address, chosen trackers, watched items, and Instant or Daily cadence to Kit.</li>
<li><strong>Alert management links:</strong> our server stores a record in Cloudflare KV containing your email address, the link type, and the expiration time, so your address doesn't have to go in the link. The link stops working once you press Save or after 1 day, whichever comes first. Our server deletes the record when the link is used. Otherwise it's deleted automatically after 1 day, including when the email couldn't be sent. When a link is used, we also keep a separate marker in Cloudflare storage so it can't be used again. The marker doesn't include your email address, the link itself, or your IP address, and it's removed automatically by about the time the link would have expired.</li>
<li><strong>Saving alert preferences:</strong> to stop two saves from interfering with each other, we briefly lock saving for your address in Cloudflare storage. The lock is found using a keyed hash of your address, and it holds only a random save ID, a keyed hash of a random link identifier, and an expiration time. It never contains your email address or your management link. The lock expires after one minute. It's removed when your save finishes, or soon after it expires if the save doesn't finish.</li>
<li><strong>Failed management-link requests:</strong> if we can't complete a request, we keep a record in Cloudflare KV with a short reason code, the status code (if any), and the time. It has no email address, link, token, or IP address, and it's deleted automatically after 30 days.</li>
<li><strong>Cloudflare delivery of management links:</strong> Cloudflare keeps its own delivery records for these emails, including your email address, the subject, delivery status and times, and any error details, for 31 days. If an email bounces or is reported as spam, Cloudflare may keep the address on a suppression list so it isn't sent to again. Some of those entries expire and others stay until they're removed.</li>
<li><strong>Management-link request limit:</strong> to prevent too many requests for the same address, we allow 3 per hour. Requests count whether or not the address is subscribed. We turn the address into a scrambled code (a keyed hash) and use that code to identify a temporary counter in Cloudflare storage. The counter holds a timestamp for each counted request, not the address itself. Each entry is removed automatically after about 1 hour.</li>
<li><strong>Draft watchlist on this device:</strong> kept in local storage, even after signup, until you discard it, clear the list, or clear this site's data in your browser. When a save in Manage existing alerts on this browser is confirmed, the saved items are removed from the draft. The draft itself isn't stored on our servers. Only the items you submit are sent to us.</li>
</ul>
<h2 id="eu-uk">If you are in the EU, UK or similar places</h2>
<p>Stationery Drop Watch LLC, a Michigan limited liability company, decides how the information in this notice is used. We rely on:</p>
<ul>
<li><strong>Your consent</strong> to email you restock alerts. You pick the trackers, then click the confirmation link in Kit's email. You can withdraw consent at any time by clicking unsubscribe in any alert or emailing {mailto_email()}.</li>
<li><strong>Our legitimate interests</strong> in running, securing and improving the site (hosting, the Turnstile anti-spam check, short-lived hashed IP counts that slow automated signup and preference abuse, delivering and fixing problems with management links you request, limits on repeated management-link requests for the same address, briefly locking alert preferences to prevent simultaneous saves, Cloudflare Web Analytics page-view statistics, and Kit's open and click counts that show whether alerts are read), and in answering the emails you send us. We keep this light: the site sets no cookies and runs no ad trackers.</li>
</ul>
<p>You have the right to access your personal data, correct it, have it deleted, restrict or object to how we use it, receive a copy of it, and withdraw your consent. You can also complain to your local data protection authority, such as the <a href="https://ico.org.uk/make-a-complaint/" target="_blank" rel="noopener">UK Information Commissioner's Office</a> or one on the <a href="https://www.edpb.europa.eu/about-edpb/about-edpb/members_en" target="_blank" rel="noopener">EU list</a>. To use these rights, email {mailto_email()}. We may need to confirm the request comes from you, and we'll reply within 30 days. We don't make decisions about you by automated means or build profiles of you.</p>
<p>We are based in the United States. Our providers (Kit, Cloudflare and Proton) may process information in the United States and other countries where they operate, under their own privacy policies and agreements with us.</p>
<h2 id="california">California residents</h2>
<p>If you live in California, you have the right to know what personal information we collect and how we use it, to ask us to delete or correct it, and to opt out of its sale or sharing. We collect your email address, the trackers you pick, any individual items you watch, and whether you want Instant alerts or the Daily roundup (from you, when you sign up or change that preference), the email address entered to request a management link, delivery details for those links (from Cloudflare), short-lived records used to limit repeated requests to the same address, a temporary save lock identified by a keyed hash of your address, a short-lived salted hash of your IP address to limit automated signup and preference posts, email open and click counts (from Kit), and what you write to us if you email us. We use it for the purposes described above. We do not sell personal information, we do not share it for cross-context behavioral advertising, and we do not use or disclose sensitive personal information. We only share it with the service providers named in this notice, so they can run the site, send alerts and management links, and handle email for us. To make a request, email {mailto_email()}. We may need to confirm the request comes from you, and we won't treat you differently for using your rights.</p>
<h2 id="children">Children</h2>
<p>The site and alerts are for people 13 and older. We don't knowingly collect personal information from children under 13, in line with the U.S. Children's Online Privacy Protection Act (COPPA). If you believe a child under 13 has signed up for alerts or emailed us, email {mailto_email()} and we will delete it.</p>
<h2 id="changes">Changes to this notice</h2>
<p>If we start collecting something new or change who handles your information, we'll update this page and the date at the top.</p>
<h2>Links to other sites</h2>
<p>When you follow a link to a shop we track, or to Amazon, Etsy, or Teachers Pay Teachers for our own planners, journals, and printables, that site has its own privacy policy. This site doesn't set cookies to credit those visits.</p>
<p>{AFFILIATE_POLICY}</p>
<h2>Contact</h2>
<p>This site is operated by Stationery Drop Watch LLC. Our mailing address is {mailing_address_inline()}.</p>
<p>Questions, or want your email address removed? Email {mailto_email()}.</p>
<p>How the site may be used, including our ban on reselling, is covered in our <a href="terms/">Terms of Use</a>.</p>
</article>"""
    return page(fname, "Privacy", "How Stationery Drop Watch handles email signups, plus page-view stats from Cloudflare Web Analytics. No cookies set by the site, no ad trackers.", body, ld=(crumbs_ld((fname, "Privacy")),))

# Readable anchors for the 21 Terms headings. The jump menu and the h2 ids share this list.
TERMS_SECTIONS = (
    ("agreeing-to-these-terms", "Agreeing to these terms"),
    ("who-may-use-the-service", "Who may use the Service"),
    ("what-the-service-is", "What the Service is, and what it isn't"),
    ("no-guarantee-of-stock", "No guarantee of stock, prices, or accuracy"),
    ("third-party-sites", "Third-party sites and purchases"),
    ("prohibited-uses", "Prohibited uses"),
    ("restrict-or-end-access", "Our right to restrict or end access"),
    ("email-restock-alerts", "Email restock alerts"),
    ("our-content", "Our content"),
    ("feedback-and-suggestions", "Feedback and suggestions"),
    ("copyright-and-dmca", "Copyright and DMCA"),
    ("for-shops-and-brands", "For shops and brands"),
    ("disclaimer-of-warranties", "Disclaimer of warranties"),
    ("limitation-of-liability", "Limitation of liability"),
    ("indemnification", "Indemnification and hold harmless"),
    ("changes-to-these-terms", "Changes to these terms"),
    ("events-beyond-our-control", "Events beyond our control"),
    ("governing-law", "Governing law and venue"),
    ("outside-the-united-states", "Users outside the United States"),
    ("general-terms", "General terms"),
    ("contact", "Contact"),
)

def terms_heading(n):
    slug, title = TERMS_SECTIONS[n - 1]
    return f'<h2 id="{slug}">{n}. {title}</h2>'

def terms_jump_menu():
    """Collapsed list of the 21 sections. No open attribute, so phones are not pushed down."""
    items = "".join(
        f'<li><a href="#{slug}">{title}</a></li>'
        for n, (slug, title) in enumerate(TERMS_SECTIONS, 1))
    return ('<details class="terms-jump"><summary>Jump to a section</summary>'
            f'<ol>{items}</ol></details>')

TERMS_UPDATED_ISO = "2026-12-29"
TERMS_UPDATED = updated_on(TERMS_UPDATED_ISO).removeprefix("updated ")

def build_terms():
    """Terms of Use: same template as Privacy. Owner-approved text (Nov 23, 2026), plus DMCA agent block (Dec 1, 2026). Not legal advice."""
    fname = "terms/"
    body = f"""
<article class="prose">
{crumbs((fname, "Terms of Use"))}
{eyebrow("Terms", "updated " + TERMS_UPDATED)}
<h1>Terms of Use</h1>
<p class="lede">These terms explain how you may use Stationery Drop Watch, what we do and don't promise, and what we ask of you in return. They are written to be read, so please take a few minutes with them.</p>
{terms_jump_menu()}
{terms_heading(1)}
<p>Stationery Drop Watch LLC, a Michigan limited liability company ("Stationery Drop Watch", "we", "us" or "our"), runs the website at stationerydropwatch.com, its restock trackers, its guides, and its email restock alerts (together, the "Service"). By visiting the site, signing up for alerts, or otherwise using the Service, you agree to these Terms of Use and to our <a href="privacy/">Privacy</a> page. If you do not agree, please do not use the Service.</p>
{terms_heading(2)}
<p>You must be at least 13 years old to use the Service or sign up for email alerts. If you are under 18, or under the age of majority where you live, please use the Service only with the involvement of a parent or guardian, who agrees to these terms on your behalf. The Service does not require or offer user accounts.</p>
{terms_heading(3)}
<p>Stationery Drop Watch is a free, independent restock tracker. About every 30 minutes, an automated checker reads the public product data of most of the shops we list and records whether each listing can be bought at that time. Some shops are listed as "Link only", which means we link to them but don't check their stock, so no status is shown. We show those results on our trackers, link each listing to the shop's own product page, and, if you sign up, email you when something on the trackers you chose comes back in stock.</p>
<p>We are an information service, not a store. We do not sell, hold, reserve, or ship any of the stationery we track, and we do not take orders or payments for it. Every purchase of a tracked item happens on the shop's own website.</p>
<p>We separately sell planners, journals, and printables that we make ourselves. Those are listed on our <a href="shop/">Shop</a> page and are sold through Amazon, Etsy, and Teachers Pay Teachers, under those platforms' own terms.</p>
<p>Stationery Drop Watch is not affiliated with, sponsored by, or endorsed by any brand or shop we track, unless we clearly say otherwise. Brand names, product names, logos, and trademarks shown on the site belong to their owners and are used only to identify the products we track.</p>
{terms_heading(4)}
<p>Stock changes quickly, and our information reflects only what a shop reported at the time of our last check. It may already be out of date when you see it, and it may be wrong. A check can also fail, in which case we show "Couldn't check" rather than guess. "Not yet on sale" means a shop has a preview page up but is not yet taking orders.</p>
<p>We do not guarantee that any item is in stock, that any price, edition, color, or size is correct, that any alert will arrive promptly or at all, or that you will be able to buy an item before it sells out. Always confirm availability, price, shipping, and other details on the shop's own page before you buy or make plans around it.</p>
{terms_heading(5)}
<p>Our links take you to websites we do not own or control, including the shops we track and Amazon, Etsy, and Teachers Pay Teachers. Those sites have their own terms and privacy policies, and we are not responsible for their content, products, pricing, availability, shipping, customer service, or conduct.</p>
<p>Any purchase you make from a shop is a transaction between you and that shop. Questions about orders, payments, delivery, returns, refunds, or product quality should go to the shop you bought from.</p>
{terms_heading(6)}
<p>Stationery Drop Watch exists to help individual people find planners, journals, and inks for their own use, and to give everyone a fair chance at a restock. <strong>We prohibit anyone from using the Service to engage in reselling activities.</strong></p>
<p>Specifically, you may not use the site, its trackers, its alerts, its data, or its emails to:</p>
<ul>
<li>Buy tracked items for the purpose of reselling them, including scalping, flipping, or reselling at a markup on any marketplace or platform.</li>
<li>Make bulk, automated, or bot-assisted purchases, including auto-checkout tools, purchasing scripts, or running many accounts or payment methods to get around a shop's purchase limits.</li>
<li>Trigger, feed, or power any bot, script, or automated buying service.</li>
<li>Sell, rent, share, or otherwise provide access to our alerts, stock information, or data, whether as a paid service, a "cook group", a private channel, or any other arrangement.</li>
</ul>
<p>You also may not:</p>
<ul>
<li>Scrape, crawl, or otherwise access the Service with automated tools, other than standard search engine indexing and ordinary web browsers used by a person.</li>
<li>Copy, republish, redistribute, mirror, or build a product or service on our stock data, alerts, or content without our prior written permission.</li>
</ul>
<p>Exception: Stationery Drop Watch's published monthly restock summary datasets and original data charts under <a href="/reports/">/reports/</a>, and their accompanying open dataset releases, are licensed under <a href="https://creativecommons.org/licenses/by/4.0/">Creative Commons Attribution 4.0 International (CC BY 4.0)</a>. You may share and adapt those materials if you attribute Stationery Drop Watch LLC and link to the report page. This exception is narrow: it does not cover general site content or live stock feeds, which still require our prior written permission.</p>
<ul>
<li>Interfere with or disrupt the Service, including by overloading it, probing or bypassing its security or anti-spam protections, or introducing malicious code.</li>
<li>Abuse the email alerts, including signing up addresses you do not own or control, using fake or disposable addresses at scale, or attempting to automate signups.</li>
<li>Use the Service in any way that is unlawful, misleading, or harmful to us, the shops we track, or other readers.</li>
</ul>
{terms_heading(7)}
<p>We may, at our discretion and without notice, block access to the Service, remove an email address from our alerts, cancel alerts, or refuse service to anyone we reasonably believe has broken these terms, is reselling, or is using the Service in a way that harms others. We may also change, pause, or discontinue any part of the Service, including any tracker, shop, or alert, at any time. You may stop using the Service at any time, and you can unsubscribe from alerts whenever you like.</p>
{terms_heading(8)}
<p>Alerts are free. When you sign up, we send a confirmation link, and you are not added to the list until you click it. You will then receive restock emails for the trackers you choose, plus occasional updates when we add a tracker or release something new. Every restock alert and site update includes an unsubscribe link, and you can also ask to be removed by emailing {mailto_email()}.</p>
<p>Alerts are a convenience. Delivery depends on our checker, our email provider, and your own email service, and alerts can be delayed, filtered as spam, or missed. How we handle your email address is explained on our <a href="privacy/">Privacy</a> page.</p>
{terms_heading(9)}
<p>The site's text, guides, design, graphics, mascot, compiled stock data, and other original material are owned by Stationery Drop Watch LLC or used with permission, and are protected by copyright and other laws. You may view and share links to our pages for your own personal, non-commercial use. Any other use, including copying or republishing our content or data, requires our prior written permission.</p>
<p>Exception: Stationery Drop Watch's published monthly restock summary datasets and original data charts under <a href="/reports/">/reports/</a>, and their accompanying open dataset releases, are licensed under Creative Commons Attribution 4.0 International (CC BY 4.0, <a href="https://creativecommons.org/licenses/by/4.0/">https://creativecommons.org/licenses/by/4.0/</a>). Attribution must name Stationery Drop Watch LLC and include a link to the report page. General site content and live stock feeds remain under the prior-written-permission rule above.</p>
{terms_heading(10)}
<p>We welcome questions, corrections, and suggestions for shops to track. If you send us feedback or ideas, you agree that we may use them to improve the Service without any obligation or payment to you. Please do not send anything confidential.</p>
{terms_heading(11)}
<p>If you believe something on the site uses your trademark without permission, email {mailto_email()} with a description of the mark, where it appears on our site, and how to reach you. We review every request in good faith.</p>
<p>If you believe material on this site infringes your copyright, send a written notice to our designated agent below. Under 17 U.S.C. 512(c)(3), that notice must substantially include: a physical or electronic signature of a person authorized to act for the copyright owner; identification of the copyrighted work claimed to have been infringed, or a representative list if more than one work on this site is covered; identification of the material claimed to be infringing, and information reasonably sufficient to let us find it; information reasonably sufficient to contact you, such as your address, telephone number, and email address; a statement that you have a good faith belief that use of the material in the manner complained of is not authorized by the copyright owner, its agent, or the law; and a statement that the information in the notice is accurate, and under penalty of perjury, that you are authorized to act on behalf of the owner of an exclusive right that is allegedly infringed.</p>
{dmca_agent_block()}
{terms_heading(12)}
<p>Any shop or brand can ask us at any time to remove its products or shop from our trackers, or to switch to link only, by emailing {mailto_email()}. We will honor every such request as promptly as possible.</p>
<p>When a brand asks us to stop listing its products, we record that request on <a href="/transparency/">Transparency</a>. The notice for that removal is on the <a href="/{TN_SLUG}/">notice page</a>.</p>
<section class="terms-callout">
{terms_heading(13)}
<p><strong>The Service is provided "as is" and "as available".</strong> To the fullest extent permitted by law, we make no warranties of any kind, express or implied, including warranties of accuracy, availability, merchantability, fitness for a particular purpose, and non-infringement. We do not warrant that the Service will be uninterrupted, timely, secure, or error-free.</p>
</section>
<section class="terms-callout">
{terms_heading(14)}
<p>To the fullest extent permitted by law, Stationery Drop Watch LLC and its members and managers <strong>will not be liable for any indirect, incidental, special, consequential, or punitive damages, or for any lost profits, lost purchases, missed restocks, or lost data</strong>, arising from or related to your use of, or inability to use, the Service, even if we were told such damages were possible.</p>
<p>Because the Service is free, <strong>our total liability for any claim arising from or related to the Service is limited to fifty US dollars (US$50)</strong>. Some jurisdictions do not allow certain of these limits, so some of them may not apply to you.</p>
</section>
{terms_heading(15)}
<p>You agree to defend, indemnify, and hold harmless Stationery Drop Watch LLC and its members and managers from and against any claims, demands, losses, liabilities, damages, costs, and expenses, including reasonable attorneys' fees, arising from or related to:</p>
<ul>
<li>your use or misuse of the Service;</li>
<li>your violation of these terms or of any law or the rights of any third party;</li>
<li>any purchase you make from, or dispute you have with, a shop or other third-party site; and</li>
<li>any resale, attempted resale, or other reselling activity connected to items, alerts, or data you obtained through the Service.</li>
</ul>
{terms_heading(16)}
<p>We may update these terms from time to time. When we do, we will change the "updated" date at the top of this page. If you keep using the Service after an update is posted, you accept the updated terms.</p>
{terms_heading(17)}
<p>We are not responsible for any delay or failure in the Service caused by events beyond our reasonable control, including outages at our hosting, email, or other service providers, changes or outages at the shops we track, internet failures, or natural disasters.</p>
{terms_heading(18)}
<p>These terms are governed by the laws of the State of Michigan, United States, without regard to its conflict-of-laws rules. Any dispute arising from or related to these terms or the Service will be brought only in the state courts located in Wayne County, Michigan, or the United States District Court for the Eastern District of Michigan, and you consent to the jurisdiction of those courts.</p>
{terms_heading(19)}
<p>Stationery Drop Watch is run from Michigan, in the United States, and some of the shops we track are in other countries. If you use the Service from outside the United States, you do so on your own initiative and are responsible for following your local laws.</p>
{terms_heading(20)}
<ul>
<li><strong>Severability.</strong> If any part of these terms is found unenforceable, that part will be enforced to the fullest extent possible and the rest will remain in full effect.</li>
<li><strong>No waiver.</strong> Our failure to enforce any provision is not a waiver of our right to enforce it later.</li>
<li><strong>Assignment.</strong> You may not transfer your rights under these terms. We may transfer ours, for example to a company that operates the Service in the future.</li>
<li><strong>Survival.</strong> The sections on prohibited uses, our content, disclaimers, limitation of liability, indemnification, and governing law continue to apply after your use of the Service ends.</li>
<li><strong>Entire agreement.</strong> These terms, together with our <a href="privacy/">Privacy</a> page, are the entire agreement between you and us about the Service.</li>
</ul>
{terms_heading(21)}
<p>Questions about these terms? Email {mailto_email()}, or visit our <a href="contact/">Contact</a> page. Mail can be sent to {mailing_address_inline()}.</p>
</article>"""
    return page(fname, "Terms of Use", "The terms for using Stationery Drop Watch, a free restock tracker: information only, no reselling or bot buying, no guarantee of stock, and Michigan law.", body, ld=(crumbs_ld((fname, "Terms of Use")),))

def shop_order_note():
    """Transparency: how shops are ordered in tracker and shop tables (partner shops, Dec 12, 2026, owner t3019u)."""
    if not PRIORITY_SHOPS:
        return ""
    names = names_and([x["name"] for x in shops_led(list(stores["stores"])) if x["id"] in PRIORITY_SHOPS])
    return (f'<h2 id="shop-order">How shops are ordered</h2>\n'
            f'<p>In tracker and shop tables, listings are sorted by stock status first: in stock, then preorder, not yet on sale, '
            f'sold out, couldn&rsquo;t check, and link only. Within the same status, shops that reached out to work with us '
            f'directly are listed first: {E(names)}. We don&rsquo;t charge for this, and in-stock shops always '
            f'appear ahead of sold-out ones.</p>')

TRANSPARENCY_LASTMOD = "2026-12-25"  # Dec 25 ET: affiliate-link policy for our own KDP Amazon books

def build_transparency():
    """Transparency page: businesses that asked us to remove or change information, and what we did.
    Owner-approved mockup (Nov 23, 2026). Dates are US Eastern Time."""
    fname = "transparency/"
    def row(name, sub, asked, requested, done, stays, complied):
        subhtml = f'<span class="sub">{sub}</span>' if sub else ""
        return (f'<tr><th scope="row">{name}{subhtml}</th>\n'
                f'<td data-label="What they asked for">{asked}</td>\n'
                f'<td class="date" data-label="Date requested">{requested}</td>\n'
                f'<td data-label="What we removed (and what stayed)">{done}<span class="stays"><b>Stayed:</b> {stays}</span></td>\n'
                f'<td class="date" data-label="Date we complied">{complied}</td></tr>')
    notice = (f'<a href="/{TN_SLUG}/">a notice page</a> explaining why these brands are no longer tracked.')
    rows = "\n".join([
        row("MIDORI*", "(a division of Designphil)", "Removal of all MIDORI products from the site.", "Nov 19, 2026",
            "Every MIDORI listing, stock tracker row, restock alert and restock email.",
            notice, "Nov 19, 2026"),
        row("Traveler&rsquo;s Company*", "(a division of Designphil)", "Removal of all Traveler&rsquo;s Company products from the site.", "Nov 19, 2026",
            "Every Traveler&rsquo;s Company listing, stock tracker row, restock alert and restock email.",
            notice, "Nov 19, 2026"),
        row("Kinokuniya Singapore", "", "Declined our request to check their stock.", "Nov 23, 2026",
            "All stock checking and stock status for this shop.",
            "a link to the shop, marked &ldquo;link only&rdquo;.", "Nov 23, 2026"),
    ])
    # Outstanding requests: permission emails to link-only shops (sent by the owner from admin@, Proton).
    # Records: drop-watch-drafts/permission-emails/ and STATUS. Update a row when a shop replies.
    ASK = "Written permission to check their stock."
    def orow(name, sent, status):
        return (f'<tr><th scope="row">{name}</th>\n'
                f'<td data-label="What we asked">{ASK}</td>\n'
                f'<td class="date" data-label="Sent">{sent}</td>\n'
                f'<td data-label="Status">{status}</td></tr>')
    outstanding = "\n".join([
        orow("Blesket Canada", "Nov 23, 2026", "Waiting for reply"),
        orow("Kinokuniya USA", "Nov 23, 2026", "Waiting for reply"),
        orow("Milligram", "Nov 23, 2026", "Waiting for reply"),
        orow("Notebook Therapy", "Nov 23, 2026", "Waiting for reply"),
    ])
    body = f"""
<article class="prose">
{crumbs((fname, "Transparency"))}
{eyebrow("Transparency", updated_on(TRANSPARENCY_LASTMOD))}
<h1>Transparency</h1>
<p class="lede">We value transparency, and we believe you have a right to know what is and is not on this site so you can make your own decisions. The businesses below have asked us to remove or change information on Stationery Drop Watch. We have listed each one here, with what they asked for, what we removed or changed, what remains, and when.</p>
<div class="table-wrap"><table class="tp-table">
<thead><tr><th scope="col">Brand or shop</th><th scope="col">What they asked for</th><th scope="col">Date requested</th><th scope="col">What we removed (and what stayed)</th><th scope="col">Date we complied</th></tr></thead>
<tbody>
{rows}
</tbody></table></div>
<p class="tp-foot">* Both requests came in a single email from Traveler&rsquo;s Company.</p>
<h2 id="outstanding-requests">Outstanding requests</h2>
<p>These shops are listed as link only. We do not check their stock until they give us written permission. We emailed each one to ask, and this table shows where each request stands.</p>
<div class="table-wrap"><table class="tp-table">
<thead><tr><th scope="col">Brand/Shop</th><th scope="col">What we asked</th><th scope="col">Sent</th><th scope="col">Status</th></tr></thead>
<tbody>
{outstanding}
</tbody></table></div>
{shop_order_note()}
<h2 id="affiliate-links">Affiliate links</h2>
<p>{AFFILIATE_POLICY}</p>
<p>Dates are US Eastern Time. If you run a shop or brand and would like something removed, write to {mailto_email()}.</p>
</article>"""
    desc = "Businesses that asked Stationery Drop Watch to remove or change information, what we removed, and our open permission requests to link-only shops."
    return page(fname, "Transparency", desc, body, ld=(crumbs_ld((fname, "Transparency")),))

# For shops page (/for-shops/): what our checker does on a shop's site, in plain words, for shop owners
# deciding whether to let us check their stock. Every claim is read from the code at build time or is a
# standing site rule: the User-Agent and per-shop delay come from scripts/checker.py, the check frequency is
# CHECK_FREQ, link-only shops are never requested (checker LINK_ONLY_HOSTS), and tracked shop links carry no affiliate tag.
FOR_SHOPS_SLUG = "for-shops"
FOR_SHOPS_DATE = "2026-12-25"
_CHECKER_SRC = (ROOT / "scripts/checker.py").read_text()
CHECKER_UA = re.search(r'^UA = "([^"]+)"', _CHECKER_SRC, re.M).group(1)
CHECKER_DELAY = re.search(r'^DELAY = ([0-9.]+)', _CHECKER_SRC, re.M).group(1)
CHECKER_TOKEN = re.search(r'^ROBOTS_TOKEN = "([^"]+)"', _CHECKER_SRC, re.M).group(1)

def build_for_shops():
    fname = FOR_SHOPS_SLUG + "/"
    title = "For shops and brands"
    robots_name = "StationeryDropWatch"
    assert robots_name.lower() == CHECKER_TOKEN, "robots.txt example must match checker ROBOTS_TOKEN"
    body = f"""
<article class="prose">
{crumbs((fname, title))}
{eyebrow("For shops and brands", updated_on(FOR_SHOPS_DATE))}
<h1>For shops and brands</h1>
<p class="lede">Stationery Drop Watch is a free restock tracker for people who buy planners, journals and inks for themselves. If you run a shop, this page explains exactly what our checker does on your site, what it doesn't do, and how you stay in control.</p>

<h2>What we do</h2>
<ul>
<li>We check {CHECK_FREQ}. Each check reads the same public product information your shop already shows every visitor: whether a product or option is available, and the product title.</li>
<li>Every listing links straight to your own product page, so readers buy from you, on your site, at your price.</li>
<li>Links to tracked stationery shops carry no affiliate tag and no referral code. We don't charge shops anything, and we don't take a cut of any sale of a tracked shop's products.</li>
</ul>

<h2>How our checker behaves on your site</h2>
<ul>
<li><strong>It says who it is.</strong> Every request identifies itself with this User-Agent, including a link back to us and an email address:<br><!--email_off--><code>{E(CHECKER_UA)}</code><!--/email_off--></li>
<li><strong>It follows your robots.txt.</strong> It reads your robots.txt before checking. If you add a group for <code>{robots_name}</code>, that group is followed ahead of the general <code>*</code> rules.</li>
<li><strong>It goes slowly.</strong> It makes one request at a time to your shop and waits at least {CHECKER_DELAY} seconds between requests.</li>
<li><strong>It asks only for what we track.</strong> In each check that's about one request per product page we track, plus a small request for your store's currency setting. Two listings on the same product page share one request. For limited inks we also read your shop's own pre-order and coming-soon lists, and once a day your public product list, to spot new limited inks.</li>
<li><strong>It never shops.</strong> It doesn't log in, add to cart, reserve stock or check out.</li>
</ul>

<h2>Why this can't power checkout bots</h2>
<p>A status on our site is only as fresh as our last check, which is often half an hour old, sometimes more. Checkout bots work in seconds, so a page that updates {CHECK_FREQ} is no use to them. Our <a href="terms/#prohibited-uses">Terms</a> also forbid using the site, its alerts or its data for reselling, bulk or automated buying, or to feed any bot or buying service.</p>

<h2>You're in control</h2>
<ul>
<li><strong>Link only.</strong> We can list your shop as a plain link with no stock checks. Once your shop is link only, our checker sends your site no requests at all.</li>
<li><strong>Removal.</strong> We'll remove your products or your whole shop from our trackers on request (see section 12 of our <a href="terms/#for-shops-and-brands">Terms</a>). Our <a href="transparency/">Transparency</a> page lists every request like this, and what we changed.</li>
<li><strong>Block us yourself.</strong> Adding these two lines to your robots.txt stops our checks from the next check on:<br><code>User-agent: {robots_name}</code><br><code>Disallow: /</code></li>
</ul>

<h2>Want to be tracked, or have a question?</h2>
<p>If you'd like us to check your stock, or you'd like to talk about how we do it, email {mailto_email()}.</p>
</article>"""
    desc = "How our checker treats your shop: a named User-Agent, robots.txt respected, slow requests, no affiliate tags, and link only or removal on request."
    return fname, page(fname, title, desc, body, ld=(crumbs_ld((fname, title)),))

# Teachers Pay Teachers products page (/shop/teachers-pay-teachers/). Titles, grades, formats, page counts and
# bundle membership are copied from each product's own TpT page (checked Dec 5, 2026, 23 products;
# Dec 7, 2026: added the Level Up! 2027-2028 School Year Planner, checked on its TpT page, 24 products).
# Page counts are the ones the TpT Pages field and description state. On Dec 5 the Complete Classroom Bundle
# grew to 12 resources and 273 pages (Pages field, description and cover agree), and four Cute Pastel sets were added.
# No prices or availability anywhere on the page.
TPT_PAGE_PATH = "shop/teachers-pay-teachers/"
TPT_PAGE_DATE = "2026-12-07"
TPT_PRODUCTS = [
    dict(line='cp', bundle=False, slug='cute-pastel-birthday-display',
         title='Cute Pastel Birthday Display & Student of the Week | Month Cards, Crowns',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Birthday-Display-Student-of-the-Week-Month-Cards-Crowns-18645360',
         grades='PreK-2', fmt='PDF and PNG images', count='24 pages',
         desc='A birthday board and Student of the Week set: 2 header banners, 12 month cards with pictures, 30 write-on name pieces, birthday crowns, badges and certificates, plus Student of the Week banners, a poster, All About Me pages and 12 classmate compliment cards.',
         member_of=['Cute Pastel Complete Classroom Bundle']),
    dict(line='cp', bundle=False, slug='cute-pastel-calm-down-corner-kit',
         title='Cute Pastel Calm Down Corner Kit | Kawaii Breathing Cards + Calm Choices SEL',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Calm-Down-Corner-Kit-Kawaii-Breathing-Cards-Calm-Choices-SEL-18381516',
         grades='PreK-2', fmt='PDF', count='16 pages',
         desc='A calm corner kit: corner signs, breathing cards, a My Calm Choices board, break passes, a timer card and a Body Check poster. Learners notice the feeling, choose a tool, set the timer, check the body and head back to learning.',
         member_of=['Cute Pastel Complete Classroom Bundle', 'Cute Pastel Feelings & Behavior Mini Bundle']),
    dict(line='cp', bundle=False, slug='cute-pastel-classroom-jobs-chart',
         title='Cute Pastel Classroom Jobs Chart | Editable Job Cards with Pictures + Name Clips',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Classroom-Jobs-Chart-Editable-Job-Cards-with-Pictures-Name-Clips-18536234',
         grades='PreK-2', fmt='PDF and editable PowerPoint', count='19 pages',
         desc='24 classroom jobs, each with a picture, in two sizes, plus matching How to Do My Job cards, name cards and clips, two header banners and an editable PowerPoint.',
         member_of=['Cute Pastel Complete Classroom Bundle']),
    dict(line='cp', bundle=False, slug='cute-pastel-classroom-labels',
         title='Cute Pastel Classroom Labels | Editable Kawaii Supply Bin Labels with Pictures',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Classroom-Labels-Editable-Kawaii-Supply-Bin-Labels-with-Pictures-18381372',
         grades='PreK-2', fmt='PDF and editable PowerPoint', count='27 pages',
         desc='Picture-and-word labels for supply bins, centers, cubbies and teacher toolboxes, with 45 supply labels, 14 center signs and 16 cubby and name labels. Every label page comes as a print-ready PDF and as an editable file.',
         member_of=['Cute Pastel Complete Classroom Bundle', 'Cute Pastel Routines & Visuals Mini Bundle']),
    dict(line='cp', bundle=False, slug='cute-pastel-classroom-rules-voice-levels',
         title='Cute Pastel Classroom Rules & Voice Level Posters | Editable Chart + Pointers',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Classroom-Rules-Voice-Level-Posters-Editable-Chart-Pointers-18645314',
         grades='PreK-2', fmt='PDF, PNG images and editable PowerPoint', count='25 pages',
         desc='Class rules and voice levels in one matching set: 4 class rules posters, a write-in poster with rule picture cards, 6 single-rule posters, and a Voice Level Chart from 0 (Silent) to 4 (Outside Voice) with arrow and clothespin pointers.',
         member_of=['Cute Pastel Complete Classroom Bundle']),
    dict(line='cp', bundle=True, slug='cute-pastel-complete-classroom-bundle',
         title='Cute Pastel Complete Classroom Bundle | Visual Schedule, Labels, SEL & Behavior',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Complete-Classroom-Bundle-Visual-Schedule-Labels-SEL-Behavior-18381628',
         grades='PreK-2', fmt='', count='273 pages across 12 resources',
         desc='Twelve matching Cute Pastel sets for a PreK-2 classroom: Visual Schedule Cards, First / Then & Now / Next Boards, Classroom Labels, Emotions & Feelings Check-In, Token Boards & Reward Charts, the Calm-Down Corner Kit, Classroom Jobs Chart, Morning Meeting Kit, Classroom Rules & Voice Level Posters, Desk Name Plates & Name Tags, Birthday Display & Student of the Week and Hall Passes & Bathroom Sign-Out.',
         member_of=[]),
    dict(line='cp', bundle=False, slug='cute-pastel-desk-name-plates',
         title='Cute Pastel Desk Name Plates & Name Tags | Editable + Fillable, Cubby Tags',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Desk-Name-Plates-Name-Tags-Editable-Fillable-Cubby-Tags-18645342',
         grades='PreK-2', fmt='PDF, fillable PDF, PNG images and editable PowerPoint', count='18 pages',
         desc='Matching desk name plates, name tags and cubby tags, each with a picture and a roomy name box: 21 desk plates (including primary-lines and alphabet and number line styles), 24 name tags and 36 cubby and locker tags.',
         member_of=['Cute Pastel Complete Classroom Bundle']),
    dict(line='cp', bundle=True, slug='cute-pastel-feelings-behavior-mini-bundle',
         title='Cute Pastel Feelings & Behavior Mini Bundle | Emotions, Calm Corner & Tokens',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Feelings-Behavior-Mini-Bundle-Emotions-Calm-Corner-Tokens-18381659',
         grades='PreK-2', fmt='', count='70 pages across 3 resources',
         desc='Three matching Cute Pastel sets to help learners notice feelings, calm their bodies and celebrate good choices: Emotions & Feelings Check-In, Calm-Down Corner Kit and Token Boards & Reward Charts.',
         member_of=[]),
    dict(line='cp', bundle=False, slug='cute-pastel-feelings-check-in',
         title='Cute Pastel Feelings Check-In Cards & Posters | Kawaii Emotions + Calm Down SEL',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Feelings-Check-In-Cards-Posters-Kawaii-Emotions-Calm-Down-SEL-18381465',
         grades='PreK-2', fmt='PDF', count='16 pages',
         desc='Helps little learners name their feelings and choose a calm-down strategy, with 24 feelings cards, 8 coping cards, a class check-in poster, a desk mat and a Calm Down Choices poster.',
         member_of=['Cute Pastel Complete Classroom Bundle', 'Cute Pastel Feelings & Behavior Mini Bundle']),
    dict(line='cp', bundle=False, slug='cute-pastel-first-then-now-next',
         title='Cute Pastel First Then & Now Next Boards | Kawaii Visual Supports + Reward Cards',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-First-Then-Now-Next-Boards-Kawaii-Visual-Supports-Reward-Cards-18381421',
         grades='PreK-2', fmt='PDF', count='37 pages',
         desc='First / Then and Now / Next boards with bold labels, a clear arrow and drop zones that show what comes next. Includes 12 boards, 3 reward boards, desk strips and 32 reward and behavior cards.',
         member_of=['Cute Pastel Complete Classroom Bundle', 'Cute Pastel Routines & Visuals Mini Bundle']),
    dict(line='cp', bundle=False, slug='cute-pastel-hall-passes',
         title='Cute Pastel Hall Passes & Bathroom Sign-Out | Lanyard Passes, Logs, Hand Signals',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Hall-Passes-Bathroom-Sign-Out-Lanyard-Passes-Logs-Hand-Signals-18645384',
         grades='K-3', fmt='PDF, PNG images and editable PowerPoint', count='15 pages',
         desc='Picture passes and sign-out tools: 8 lanyard passes and 9 mini passes with matching backs, bathroom and hall pass sign-out logs where students circle where they went, an Out of the Room sign, and hand signal and Using the Hall Pass posters.',
         member_of=['Cute Pastel Complete Classroom Bundle']),
    dict(line='cp', bundle=False, slug='cute-pastel-morning-meeting-kit',
         title='Cute Pastel Morning Meeting Kit | Calendar, Weather, Feelings + Greeting Cards',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Morning-Meeting-Kit-Calendar-Weather-Feelings-Greeting-Cards-18536267',
         grades='PreK-2', fmt='PDF', count='24 pages',
         desc='A matching morning meeting set: calendar and weather pieces, feelings and greeting cards, a days-in-school tracker and a 4-step morning meeting poster.',
         member_of=['Cute Pastel Complete Classroom Bundle']),
    dict(line='cp', bundle=True, slug='cute-pastel-routines-visuals-mini-bundle',
         title='Cute Pastel Routines & Visuals Mini Bundle | Visual Schedule, First Then, Labels',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Routines-Visuals-Mini-Bundle-Visual-Schedule-First-Then-Labels-18381644',
         grades='PreK-2', fmt='', count='78 pages across 3 resources',
         desc='Three matching Cute Pastel sets to build clear, calm routines: Visual Schedule Cards, First / Then & Now / Next Boards and Classroom Labels.',
         member_of=[]),
    dict(line='cp', bundle=False, slug='cute-pastel-token-boards',
         title='Cute Pastel Token Boards & Reward Charts | Kawaii Token Economy + Sticker Charts',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Token-Boards-Reward-Charts-Kawaii-Token-Economy-Sticker-Charts-18381481',
         grades='PreK-2', fmt='PDF', count='38 pages',
         desc='Token boards that start with 3 tokens and move up to 5 and 10, with sticker charts and punch cards that can fade the board or go home. Includes 18 token boards, 24 reward choice cards, 216 tokens, 6 sticker charts and 8 mini punch cards.',
         member_of=['Cute Pastel Complete Classroom Bundle', 'Cute Pastel Feelings & Behavior Mini Bundle']),
    dict(line='cp', bundle=False, slug='cute-pastel-visual-schedule-cards',
         title='Cute Pastel Visual Schedule Cards | 43 Kawaii Daily Routine Cards PreK–2 & SpEd',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Visual-Schedule-Cards-43-Kawaii-Daily-Routine-Cards-PreK2-SpEd-18381500',
         grades='PreK-2', fmt='PDF', count='14 pages',
         desc='43 visual schedule cards from Arrival to Dismissal, each pairing a clear picture with a bold label and a color-coded border. Cards are 3.75 x 5 in, 4 per page, with a bonus blank card.',
         member_of=['Cute Pastel Complete Classroom Bundle', 'Cute Pastel Routines & Visuals Mini Bundle']),
    dict(line='cp', bundle=False, slug='cute-pastel-visual-schedule-free-starter',
         title='Cute Pastel Visual Schedule Cards FREE Starter Pack | 6 Kawaii Routine Cards',
         url='https://www.teacherspayteachers.com/Product/Cute-Pastel-Visual-Schedule-Cards-FREE-Starter-Pack-6-Kawaii-Routine-Cards-18381694',
         grades='PreK-2', fmt='PDF', count='4 pages',
         desc='Six Cute Pastel visual schedule cards (Lunch, Art, Music, Reading, Recess and Bathroom) plus a blank card, in the same size, style and print quality as the full Visual Schedule Cards set.',
         member_of=[]),
    dict(line='lu', bundle=False, slug='level-up-2027-student-planner',
         title='Level Up! 2027 Student Planner | Video Game Theme Printable Planner Grades 2-5',
         url='https://www.teacherspayteachers.com/Product/Level-Up-2027-Student-Planner-Video-Game-Theme-Printable-Planner-Grades-2-5-18365192',
         grades='2-5', fmt='PDF', count='170 pages',
         desc='A printable planner for 2027 where every month is a new Level with its own world, Main Quests, Side Quests and a Boss Battle. Dated 2027, Monday start; students plan their week, color their habits and earn XP up to Level 12.',
         member_of=['Level Up! Bundle']),
    # Added Dec 7, 2026 (lead from Slate, the TpT bot; title, grades, PDF, 215 pages, dates and the
    # not-in-the-bundle status checked on the live TpT page Dec 7, 8:20 PM ET). Not in the Level Up! Bundle,
    # which stays 6 resources. v= busts caches for the new cover files.
    dict(line='lu', bundle=False, slug='level-up-2027-2028-school-year-planner', v=1,
         title='Level Up! 2027-2028 School Year Planner | Video Game Theme Planner Grades 2-5',
         url='https://www.teacherspayteachers.com/Product/Level-Up-2027-2028-School-Year-Planner-Video-Game-Theme-Planner-Grades-2-5-18677931',
         grades='2-5', fmt='PDF', count='215 pages',
         desc='A dated school-year planner where every month is a Level with its own world. 70 weeks from Mon May 31, 2027 to Sun Oct 1, 2028, Monday start: summer 2027, the 2027-2028 school year and summer 2028. Students plan their school week, keep track of homework, train for tests with Boss Battle Prep, color one square on the XP Map each week and earn a badge as each level is finished.',
         member_of=[]),
    dict(line='lu', bundle=False, slug='level-up-behavior-reward-system',
         title='Level Up! Behavior & Reward System | Video Game XP Chart, Badges & Coupons',
         url='https://www.teacherspayteachers.com/Product/Level-Up-Behavior-Reward-System-Video-Game-XP-Chart-Badges-Coupons-18536327',
         grades='2-5', fmt='PDF', count='24 pages, plus a low-ink version',
         desc='Students earn XP for kind choices, teamwork and trying their best, climb a 10-level ladder, collect badges and trade XP for power-up coupons. Includes an XP Menu, posters, class and player trackers, 18 badges and 24 coupons.',
         member_of=['Level Up! Bundle']),
    dict(line='lu', bundle=True, slug='level-up-bundle',
         title='Level Up! Bundle | Video Game Planner, Goals, Review, Behavior & Reading Log',
         url='https://www.teacherspayteachers.com/Product/Level-Up-Bundle-Video-Game-Planner-Goals-Review-Behavior-Reading-Log-18365866',
         grades='2-5', fmt='PDF', count='284 pages across 6 resources',
         desc='Six Level Up! resources in one download: the 2027 Student Planner, Goal Setting Quest Pack, End of Year & Summer Review Packet, Classroom Quest Kit, Behavior & Reward System and XP Reading Log, all in the same original pixel-art video game world.',
         member_of=[]),
    dict(line='lu', bundle=False, slug='level-up-classroom-quest-kit',
         title='Level Up! Classroom Quest Kit | Video Game Reading Log, XP Chart & Brag Tags',
         url='https://www.teacherspayteachers.com/Product/Level-Up-Classroom-Quest-Kit-Video-Game-Reading-Log-XP-Chart-Brag-Tags-18365332',
         grades='2-5', fmt='PDF', count='21 pages',
         desc='Students earn XP for reading, homework, kindness and teamwork and climb the rank ladder from Rookie to Legend. Includes a reading quest log and map, brag tags, certificates and a pennant banner.',
         member_of=['Level Up! Bundle']),
    dict(line='lu', bundle=False, slug='level-up-end-of-year-review',
         title='Level Up! End of Year Review Packet | Video Game Theme Summer Review Puzzles',
         url='https://www.teacherspayteachers.com/Product/Level-Up-End-of-Year-Review-Packet-Video-Game-Theme-Summer-Review-Puzzles-18365295',
         grades='2-5', fmt='PDF', count='31 pages',
         desc='A review packet where students travel through 5 worlds of 4 challenges each: a word search, a math power-up, a maze and a logic grid. Includes a Level Map progress tracker and a 4-page answer key.',
         member_of=['Level Up! Bundle']),
    dict(line='lu', bundle=False, slug='level-up-goal-setting-quest-pack',
         title='Level Up! Goal Setting Quest Pack | Video Game Theme Goal & Habit Trackers',
         url='https://www.teacherspayteachers.com/Product/Level-Up-Goal-Setting-Quest-Pack-Video-Game-Theme-Goal-Habit-Trackers-18365256',
         grades='2-5', fmt='PDF', count='18 pages, plus a low-ink version',
         desc='Students pick a big goal (their Boss Challenge), break it into quest steps, earn XP as they practice and level up when they reach it. Includes habit trackers, a Quest Map, XP trackers and 12 achievement badges.',
         member_of=['Level Up! Bundle']),
    dict(line='lu', bundle=False, slug='level-up-xp-reading-log',
         title='Level Up! XP Reading Log | Video Game Reading Challenge, Quest Map & Bookmarks',
         url='https://www.teacherspayteachers.com/Product/Level-Up-XP-Reading-Log-Video-Game-Reading-Challenge-Quest-Map-Bookmarks-18536356',
         grades='2-5', fmt='PDF', count='20 pages, plus a low-ink version',
         desc='Readers earn XP for minutes or pages, explore genres on a quest map, write a Boss Battle book review and level up from Book Rookie to Super Reader. Includes weekly and monthly logs, a streak tracker, 16 bookmarks, a certificate and awards.',
         member_of=['Level Up! Bundle']),
]
TPT_LINES = (("lu", "Level Up!", "Pixel-art, video-game classroom printables for grades 2-5. Original pixel art, no characters from real games."),
             ("cp", "Cute Pastel", "Kawaii picture supports for PreK-2 and special education: visual schedules, First / Then boards, labels, classroom jobs, morning meeting, feelings and calm-down tools, token boards, class rules and voice levels, name plates, birthday displays and hall passes."))



def build_tpt_page():
    """Low-prominence index of every product in our Teachers Pay Teachers store, with cover cards and plain TpT links."""
    fname = TPT_PAGE_PATH
    def asset(slug, w, v=None):
        return f"assets/tpt/{slug}-{w}.webp" + (f"?v={v}" if v else "")
    def card(p):
        facts = [f"Grades {p['grades']}"]
        if p["fmt"]:
            facts.append(p["fmt"])
        if p["count"]:
            facts.append(p["count"])
        fl = "".join(f"<li>{E(f)}</li>" for f in facts)
        mem = ""
        if p["member_of"]:
            mem = '<p class="small"><b>Part of:</b> ' + "; ".join(E(m) for m in p["member_of"]) + ".</p>"
        kind = "Bundle" if p["bundle"] else "Resource"
        return (f'<li><article class="shop-card" id="{p["slug"]}">'
                f'<div class="shop-img"><img src="{asset(p["slug"], 600, p.get("v"))}" srcset="/{asset(p["slug"], 300, p.get("v"))} 300w, /{asset(p["slug"], 600, p.get("v"))} 600w" sizes="(max-width:600px) 240px, 150px" '
                f'width="600" height="600" alt="Cover image of {E(p["title"])}" loading="lazy" decoding="async"></div>'
                f'<div><p class="eyebrow">{kind}</p><h3>{E(p["title"])}</h3><ul>{fl}</ul>'
                f'<p>{E(p["desc"])}</p>{mem}'
                f'<a class="btn" href="{E(p["url"])}" rel="noopener" target="_blank">View on Teachers Pay Teachers</a></div></article></li>')
    sections = ""
    for key, name, blurb in TPT_LINES:
        items = [p for p in TPT_PRODUCTS if p["line"] == key]
        bundles = [p for p in items if p["bundle"]]
        singles = [p for p in items if not p["bundle"]]
        sections += f'<h2 id="{key}">{E(name)}</h2><p class="muted">{E(blurb)}</p>'
        if bundles:
            sections += '<h3 class="tpt-sub">Bundles</h3><ul class="shop-list">' + "".join(card(p) for p in bundles) + "</ul>"
        sections += '<h3 class="tpt-sub">Individual resources</h3><ul class="shop-list">' + "".join(card(p) for p in singles) + "</ul>"
    n = len(TPT_PRODUCTS)
    body = f"""
<article class="prose shop shop-wide">
{crumbs(("shop/", "Shop"), (fname, "Teachers Pay Teachers"))}
{eyebrow("Shop", "Teachers Pay Teachers")}
<h1>Our Teachers Pay Teachers resources</h1>
<p class="lede">All {n} printable classroom resources in the Stationery Drop Watch store on Teachers Pay Teachers, in two lines: Level Up! (video-game theme, grades 2-5) and Cute Pastel (PreK-2 and special education).</p>
<p class="muted">Each card links to the product's own Teachers Pay Teachers page. Titles, grades, formats and page counts are copied from those pages. For current price and availability, check the Teachers Pay Teachers page. You can also <a href="{E(TPT_STORE)}" rel="noopener" target="_blank">see the whole store on Teachers Pay Teachers</a>, or go back to <a href="shop/">our shop</a>.</p>
{sections}
{shop_more_strip(fname)}
</article>"""
    # Plain ListItems, not Product: the page shows no prices (see TPT_PRODUCTS), and a Product without
    # offers/review/aggregateRating is an "invalid item" in Google Search Console (audit Nov 29, 2026).
    # Prices are not copied into markup that the visible page does not show.
    def item_ld(i, p):
        return {"@type": "ListItem", "position": i + 1, "name": p["title"], "url": p["url"],
                "image": BASE + asset(p["slug"], 600, p.get("v")), "description": p["desc"]}
    items_ld = {"@context": "https://schema.org", "@type": "ItemList", "name": "Stationery Drop Watch on Teachers Pay Teachers",
                "numberOfItems": n,
                "itemListElement": [item_ld(i, p) for i, p in enumerate(TPT_PRODUCTS)]}
    title = "Teachers Pay Teachers Resources"  # seo_title adds " · Stationery Drop Watch"
    desc = f"All {n} classroom printables in our Teachers Pay Teachers store: Level Up! planners and sets for grades 2-5, and Cute Pastel visual supports for PreK-2."
    return fname, page(fname, title, desc, body, ld=(crumbs_ld(("shop/", "Shop"), (fname, "Teachers Pay Teachers")), items_ld))

# Detail pages for our undated printed books. Visible copy is the owner's approved text
# (Dec 16-17, 2026). Do not reword the approved body copy or add a price.
BOOK_PAGE_DATE = PRINT_DROP_LASTMOD
BOOK_PAGES = [
    {
        "path": "shop/raised-bed-garden-planner/",
        "asin": "B0HWCRKFQS",
        "crumb": "The Raised-Bed Garden Planner",
        "h1": "The Raised-Bed Garden Planner",
        "title": "Raised-Bed Garden Planner Journal",
        "desc": "An undated 7 x 10 in garden planner for three seasons of raised beds: bed maps, seed-starting logs, weekly pages and free printable tip-in pages.",
        "lede": "An undated planner for home gardeners who grow in raised beds, start seeds indoors and plan around their frost or heat dates. Three full seasons fit in one book, so last season's notes are right there when you plan the next one.",
        "amazon_end": "View The Raised-Bed Garden Planner on Amazon",
        "tip_url": "https://theprintdrop.com/tip-ins/raised-bed-garden-planner",
        "pages": 200,
        "published": "2026-12-16",
        "schema_name": "The Raised-Bed Garden Planner: Seed Starting, Bed Maps & Harvest Notes for Three Seasons",
        "schema_desc": "An undated 7 x 10 inch planner for home gardeners who grow in raised beds, start seeds indoors and plan around their frost or heat dates. It holds three full garden seasons in one book.",
        "schema_image": "B0HWCRKFQS-my-garden-and-garden-layout-spread-p4-5.jpg",
        "shots": [
            ("my-garden-and-garden-layout-spread-p4-5", "My Garden and Garden Layout, pages 4-5",
             "My Garden and Garden Layout, pages 4-5 of The Raised-Bed Garden Planner: growing zone, frost dates, hottest weeks and a list of beds beside a dot grid page to sketch the whole garden"),
            ("soil-calculator-and-spacing-chart-spread-p6-7", "Soil and compost calculator and spacing chart, pages 6-7",
             "Soil and compost calculator and spacing chart, pages 6-7 of The Raised-Bed Garden Planner: a quick-lookup table of common bed sizes beside a plants-per-square-foot and seed depth chart for 28 common crops"),
            ("garden-week-spread-p40-41", "Garden week spread, pages 40-41",
             "Garden week spread, pages 40-41 of The Raised-Bed Garden Planner: weekly pages with a weather, watering and feeding grid, a to-do list and notes"),
        ],
        "faq": [
            ("Is The Raised-Bed Garden Planner dated?",
             "No. It's undated, with write-in dates, so you can start it in any year and any season."),
            ("What size is The Raised-Bed Garden Planner?",
             "It's a 7 x 10 inch paperback with 200 pages of cream paper and a black and white interior."),
            ("How many seasons does it cover?",
             "Three full garden seasons. Each season gets the same 60 pages, including 8 bed maps, seed-starting and transplanting logs and 30 weekly pages, and a rotation chart at the back covers every bed across all three seasons."),
            ("Does it work for mild-winter gardens?",
             "Yes. Each season runs from your first seeds to your off-season, whether that's winter cold or summer heat, and the frost pages include a line for your hottest weeks."),
            ("What if I have more than 8 beds?",
             "Print the free Bed Map tip-in from The Print Drop, our tool for making custom planner pages. Each sheet holds one bed with a first and a later planting, and it trims to fit inside the book."),
            ("Where can I buy it?",
             "It's sold as a paperback on Amazon."),
        ],
        "blocks": [
            ("amazon", "View on Amazon"),
            ("h2", "What it is"),
            ("p", "A roomy 7 x 10 inch paperback garden planner. It's undated, with write-in dates, so you can start in any year. It's built for cold-winter and mild-winter gardens alike: each season runs from your first seeds to your off-season, whether that's winter cold or summer heat."),
            ("h2", "What's inside"),
            ("h3", "At the front (shared by all three seasons)"),
            ("ul", [
                "How to use the planner, with short, practical tips",
                "My Garden: growing zone, frost dates, your hottest weeks and a list of your beds",
                "A dot grid page to sketch your whole garden layout",
                "Soil and compost calculator with a quick-lookup table of common bed sizes",
                "Plants-per-square-foot and seed depth chart for 28 common crops, compiled from university extension guides",
                "Crop families reference for rotation",
                "Crop timing chart (4 pages, 75 rows) to copy timing from your seed packets once",
                "Germination check log for testing older seed",
                "Seed inventory (5 pages, 94 rows), with boxes to tick each season you sow from a packet",
            ]),
            ("h3", "The same 60 pages for each season"),
            ("ul", [
                "Season opener with goals and the crops you most want to grow",
                "Frost or heat dates page, with a log of cold snaps and heat spikes",
                "Spring countdown (weeks before and after your spring frost or warm-up date) and fall countdown (back from your first fall frost or cool-season start)",
                "Bed plan: what grew in each bed last season and what goes there now",
                "8 dot grid bed maps, one bed per page, with room for a first planting and a later succession or fall planting",
                "Seed-starting log, hardening off and transplanting log with day-by-day boxes, and sowing and succession log",
                "30 weekly pages with a weather, watering and feeding grid, a to-do list and notes",
                "Pest and problem log, harvest notes, and a harvest totals and variety verdict page",
                "Two-page season review: what thrived, what struggled, standout varieties, lessons learned, off-season bed prep and seeds to buy",
                "2 dot grid notes pages",
            ]),
            ("h3", "At the back"),
            ("ul", [
                "Three-season rotation chart for every bed",
                "A look back over all three seasons",
            ]),
            ("h2", "See inside"),
            ("inside",),
            ("h2", "Format and size"),
            ("ul", [
                "Paperback, 7 x 10 in",
                "200 pages, cream paper",
                "Black and white interior with pencil-style garden illustrations",
                "Undated, write-in dates",
            ]),
            ("h2", "Who it's for"),
            ("p", "Home gardeners who grow in raised beds, start seeds indoors, and want one place to keep three seasons of plans, plantings and harvest notes. It suits anyone who plans around a frost date, and gardeners whose off-season is summer heat rather than winter cold."),
            ("h2", "Free companion pages"),
            ("p", "Run out of room? The Print Drop, our tool for making custom planner pages, has four free tip-in pages made to fit this planner:"),
            ("ul", [
                ("Bed Map:", "for more than the 8 beds the planner holds each season"),
                ("Garden Layout:", "a fresh sketch when beds, paths or trellises change"),
                ("Garden Week:", "extra weeks for mild-winter, early-start or long autumn seasons"),
                ("Harvest Notes:", "twenty more rows when a season's harvest rows fill up"),
            ]),
            ("p", "Print at 100% on US Letter or A4, in cream (the book's page tone) or ink-saver white. Trim to 6.75 x 9.75 in and tape the hinge strip into your book. You can also open the Bed Map in the free studio, fill it in on screen and print it. No account needed."),
            ("tip", "Get the free garden tip-ins"),
        ],
    },
    {
        "path": "shop/dump-first-sort-later/",
        "asin": "B0HV12KYY5",
        "crumb": "Dump First, Sort Later",
        "h1": "Dump First, Sort Later",
        "title": "Dump First, Sort Later: ADHD Brain Dump Journal",
        "desc": "An undated, neurodivergent-friendly A5 brain dump and task journal: 64 dump-and-triage spreads, task slicers and free printable add-on pages.",
        "lede": "A low-friction place to set down what your brain is carrying. Most planners ask you to capture and organize at the same time. This one splits the jobs: get it all out of your head now, and sort it later, or not at all.",
        "amazon_end": "View Dump First, Sort Later on Amazon",
        "tip_url": "https://theprintdrop.com/tip-ins/dump-first-sort-later",
        "pages": 194,
        "published": "2026-12-06",
        "schema_name": "Dump First, Sort Later: Undated Neurodivergent-Friendly Brain Dump and Task Journal for ADHD and AuDHD Brains",
        "schema_desc": "An undated, neurodivergent-friendly brain dump and task journal. Every core spread puts a fast, messy brain dump on the left page and an optional, energy-based triage on the right.",
        "schema_image": "B0HV12KYY5-brain-dump-and-triage-spread-p6-7.jpg",
        "shots": [
            ("brain-dump-and-triage-spread-p6-7", "Brain dump and gentle triage, pages 6-7",
             "Brain dump and gentle triage, pages 6-7 of Dump First, Sort Later: an open 5 mm dot grid dump page facing an optional energy-based triage"),
            ("sensory-check-and-idea-parking-spread-p166-167", "Sensory check and idea parking lot, pages 166-167",
             "Sensory check and idea parking lot, pages 166-167 of Dump First, Sort Later: a tick-box sensory check with a gentle reset menu, facing parking stalls for ideas"),
        ],
        "faq": [
            ("Is Dump First, Sort Later dated?",
             "No. Nothing is dated, so you can start any day of the year, skip weeks or months, and pick up again on any blank spread."),
            ("How does a brain dump and triage spread work?",
             "The left page is an open 5 mm dot grid page for a fast, messy brain dump. The right page is an optional, energy-based triage with up to 3 focus moves, 4 low-battery wins and a compost bin for things you're letting go."),
            ("What size is Dump First, Sort Later?",
             "It's an A5 paperback, 5.83 x 8.27 inches, with 194 pages of black and white interior on cream paper."),
            ("Who is it designed for?",
             "It's a neurodivergent-friendly journal for ADHD and AuDHD brains, autistic adults, and anyone whose head feels like 47 open browser tabs. Every prompt is optional, and one word counts as an entry."),
            ("Are there free add-on pages?",
             "Yes. The Print Drop, our tool for making custom planner pages, has four free printables made to fit it: a bookmark card, a Waiting On flap, a Stuck Decoder card and refill pages."),
            ("Where can I buy it?",
             "It's sold as a paperback on Amazon."),
        ],
        "blocks": [
            ("amazon", "View on Amazon"),
            ("h2", "What it is"),
            ("p", "An undated, neurodivergent-friendly brain dump and task journal in A5. Every core spread puts a fast, messy brain dump on the left page and an optional, energy-based triage on the right. Nothing is dated, so you can start on a random Tuesday, skip a month, and pick up again on any blank spread."),
            ("h2", "What's inside"),
            ("ul", [
                ("Quick-start pages:", "a permission slip with a 3-symbol key, a \"where should I flip?\" page and a filled-in sample spread"),
                ("64 brain dump and triage spreads:", "an open 5 mm dot grid dump page with a battery check and timer prompt, facing a triage page with up to 3 focus moves, 4 low-battery wins and a compost bin for things you're letting go"),
                ("64 micro-step task slicers", "(2 per page): name the big task, tick why you're stuck, write a 2-minute first step, list 3 tiny next slices and note when it's good enough"),
                ("12 sensory check and idea parking spreads:", "a tick-box sensory check with a gentle reset menu, facing 6 parking stalls for shiny ideas and rabbit holes"),
                ("Clean-slate reset pages", "for a no-guilt fresh start whenever old pages pile up"),
                "A pen test page plus two spare dot grid pages",
            ]),
            ("h2", "Easy on busy brains"),
            ("ul", [
                "Simple shapes carry the meaning: square for action, circle for let it go, arrow for park it, plus battery bars for energy",
                "Clear sans-serif type (body text 10 pt and up), left-aligned, with no all-caps headers",
                "Low-demand wording. Every prompt is optional, and one word counts as an entry",
                "Soft gray lines and dots on cream paper",
            ]),
            ("h2", "See inside"),
            ("inside",),
            ("h2", "Format and size"),
            ("ul", [
                "Paperback, A5 (5.83 x 8.27 in)",
                "194 pages, black and white interior on cream paper",
                "Matte cover",
                "Undated, so you can start any day of the year",
            ]),
            ("h2", "Who it's for"),
            ("p", "ADHD and AuDHD brains, autistic adults, and anyone whose head feels like 47 open browser tabs."),
            ("h2", "Free companion pages"),
            ("p", "The Print Drop, our tool for making custom planner pages, has four free printables made to fit this journal:"),
            ("ul", [
                ("Hold My Place:", "a bookmark card with a Quick Flip index of the journal's pages on the front and Day Horizon on the back"),
                ("Waiting On:", "a fold-out flap for things in someone else's hands, with nudge lines on the back"),
                ("Stuck Decoder:", "a fold-out card with four ready first moves for each \"Stuck because\" box on the Task Slicer"),
                ("Refill pages:", "spare Sensory Check and Clean-Slate Reset sheets"),
            ]),
            ("p", "Print at 100% on US Letter or A4, in cream (tinted to match the journal's pages) or ink-saver white. Cut along the lines and glue the hinge strip into place. Every piece fits inside the closed book. You can also design your own A5 pages in the free studio. No account needed."),
            ("tip", "Get the free Dump First, Sort Later printables"),
            ("em", "These pages are a self-help and organizing tool. They are not medical or mental health advice."),
        ],
    },
    {
        "path": "shop/5-minute-shutdown/",
        "asin": "B0HW2G7T4F",
        "crumb": "5-Minute Shutdown",
        "h1": "5-Minute Shutdown",
        "title": "5-Minute Shutdown Evening Journal",
        "desc": "An undated A5 evening journal: 120 one-page nights with three short prompts to close the day in five minutes, plus free printable refill pages.",
        "lede": "Close the day in five minutes. An undated, guided evening journal for the stretch between \"work is over\" and \"my brain is still running.\" Each night is one calm page with three short prompts and nothing to get right.",
        "amazon_end": "View 5-Minute Shutdown on Amazon",
        "tip_url": "https://theprintdrop.com/tip-ins/5-minute-shutdown",
        "img_v": "1",
        "pages": 128,
        "published": "2026-12-13",
        "schema_name": "5-Minute Shutdown: An End-of-Day Unwind Journal",
        "schema_desc": "An undated, guided evening journal for closing the day in five minutes. Each night is one calm page with three short prompts: On my mind, Tomorrow's one thing and One small win.",
        "schema_image": "B0HW2G7T4F-evening-unwind-menu-and-night-001-spread-p4-5.jpg",
        "shots": [
            ("evening-unwind-menu-and-night-001-spread-p4-5", "Evening Unwind Menu and Night 001, pages 4-5",
             "Evening Unwind Menu and Night 001, pages 4-5 of 5-Minute Shutdown: the unwind menu beside Night 001, one page with On my mind, Tomorrow's one thing and One small win"),
            ("night-spread-p6-7", "Night 002 and Night 003, pages 6-7",
             "Night 002 and Night 003, pages 6-7 of 5-Minute Shutdown: two nightly pages, each with the three short prompts"),
        ],
        "faq": [
            ("Is 5-Minute Shutdown dated?",
             "No. It has 120 undated nights, so you can start any day and skip nights without guilt. There are no streaks to keep."),
            ("What are the three nightly prompts?",
             "On my mind, Tomorrow's one thing and One small win. Each night is one page."),
            ("What size is 5-Minute Shutdown?",
             "It's an A5 paperback, 5.83 x 8.27 inches, with 128 pages."),
            ("How long does each night take?",
             "It's designed to close the day in about five minutes. The prompts are short and there's nothing to get right."),
            ("What happens after Night 120?",
             "Print the free Night Refills from The Print Drop, our tool for making custom planner pages. They match the nightly page and are headed \"Night ___\" so you can write your own number."),
            ("Where can I buy it?",
             "It's sold as a paperback on Amazon."),
        ],
        "blocks": [
            ("amazon", "View on Amazon"),
            ("h2", "What it is"),
            ("p", "A compact A5 paperback with 120 undated nights, one page per night. Start any day, skip nights without guilt, and there are no streaks to keep."),
            ("h2", "What's on every night's page"),
            ("ul", [
                ("On my mind:", "empty your head onto the page, with a small arrow circle beside each line to mark anything that should come with you into tomorrow"),
                ("Tomorrow's one thing:", "pick one small thing and leave it at that"),
                ("One small win:", "end on something that went okay"),
            ]),
            ("p", "Each page also has a date line with weekday letters to circle, a small round night illustration (five designs rotate through the book) and a short closing line at the bottom."),
            ("h2", "What's inside"),
            ("ul", [
                "120 undated nights",
                "A short How This Works page",
                "An Evening Unwind Menu to pick from on low-energy nights",
                "Two Small Wins Worth Keeping pages for copying over the wins you want to remember",
                "A What Helped Me Unwind Most page to look back on",
                "An Open Notes dot grid page",
            ]),
            ("h2", "See inside"),
            ("inside",),
            ("h2", "Format and size"),
            ("ul", [
                "Paperback, A5 (5.83 x 8.27 in)",
                "128 pages",
                "Undated, guided, one page per night",
            ]),
            ("h2", "Who it's for"),
            ("p", "Overextended professionals, neurodivergent thinkers, and anyone whose evenings get crowded by bedtime thoughts or a to-do list that won't go quiet. The prompts are short and low-pressure, so it's easy to pick up when you're tired or can't decide where to start."),
            ("h2", "Free companion pages"),
            ("p", "The Print Drop, our tool for making custom planner pages, has four free printables made to match this journal:"),
            ("ul", [
                ("Night Refills:", "the same nightly page, headed \"Night ___\" so you can keep going after Night 120 (5 sheets, 10 nights)"),
                ("Brain-Dump Overflow:", "extra On my mind pages for heavy nights, 16 lines a side"),
                ("Monthly Sleep & Mood Log:", "one row a night for bedtime, how rested you felt and your mood"),
                ("Weekly Wind-Down Tracker:", "a loose card that doubles as a bookmark, one week per side"),
            ]),
            ("p", "Print at 100% on US Letter or A4, in cream (tinted to match the journal's pages) or ink-saver white. Cut along the lines and tape the hinge strip into your book. Every piece fits inside the closed book. You can also design your own A5 pages in the free studio. No account needed."),
            ("tip", "Get the free 5-Minute Shutdown printables"),
            ("em", "This journal is for personal reflection and organizing. It is not medical or mental health advice, diagnosis or treatment."),
        ],
    },
    {
        "path": "shop/reading-journal/",
        "asin": "B0HQ5X3C7D",
        "card": "Reading Journal",
        "crumb": "Reading Journal",
        "h1": "Reading Journal: A Record of Books Read",
        "title": "Undated Reading Journal for 100 Books",
        "desc": "An undated 7 x 10 in reading journal: 100 one-page book reviews, a monthly reading log, a genre tracker, TBR lists and a 100-book shelf to color in.",
        "lede": "Keep a record of everything you read, one book at a time. An undated reading journal with 100 one-page book reviews, a monthly reading log, a genre tracker and a 100-book shelf to color in as you finish each book. Start it any time of year.",
        "amazon_end": "View the Reading Journal on Amazon",
        "pages": 152,
        "published": "2026-11-03",
        "schema_name": "Reading Journal: A Record of Books Read",
        "schema_desc": "An undated reading journal with 100 one-page book reviews, a monthly reading log, a genre tracker and a 100-book shelf to color in as you finish each book.",
        "schema_image": "B0HQ5X3C7D-book-review-spread-p24-25.jpg",
        "shots": [
            ("genre-tracker-books-read-log-spread-p12-13", "Genre tracker and books-read log, pages 12-13",
             "Genre tracker and books-read log, pages 12-13 of the Reading Journal: a genre tracker beside the numbered Books I've Read index"),
            ("book-review-spread-p24-25", "Book review pages, pages 24-25",
             "Book review pages, pages 24-25 of the Reading Journal: two numbered one-page reviews with book details, a rating, thoughts and favorite quotes"),
        ],
        "faq": [
            ("Is the Reading Journal dated?",
             "No. It's undated, so you can start it any time of year."),
            ("How many books can I review in it?",
             "100. There are 100 numbered one-page reviews, and a Books I've Read index numbered 1 to 100 to match."),
            ("What size is the Reading Journal?",
             "It's a 7 x 10 inch paperback with 152 pages on white paper."),
            ("Can I log audiobooks and ebooks?",
             "Yes. Every review page has a format line for print, ebook or audio."),
            ("Does it have a TBR list?",
             "Yes. There are 4 To Be Read pages and 2 Books to Buy pages, plus a series tracker and pages for books borrowed and lent."),
            ("Is it good for book clubs?",
             "It has 6 pages of book club notes, 6 pages of quotes to keep, and a recommend line on every review page for who to pass a book on to."),
            ("Where can I buy it?",
             "It's sold as a paperback on Amazon."),
        ],
        "blocks": [
            ("amazon", "View on Amazon"),
            ("h2", "What it is"),
            ("p", "A roomy 7 x 10 inch paperback with 152 pages on white paper. Nothing is dated, so you can start in January, in July or the day you finish your next book."),
            ("h2", "What's on every review page"),
            ("p", "Each of the 100 review pages is numbered to match the Books I've Read index, and has room for:"),
            ("ul", [
                ("The basics:", "title, author, genre, page count, format (print, ebook or audio), start and finish dates and a rating"),
                ("Your take:", "why you picked it up, your thoughts, favorite characters and favorite quotes"),
                ("Pass it on:", "would I recommend it? Yes, maybe or no, and who to pass it on to"),
            ]),
            ("h2", "What's inside"),
            ("h3", "Before you start"),
            ("ul", [
                "A nameplate page and a short how-to-use guide",
                "My reading goals: why reading matters to you this year, routines to build, and check-ins at 3, 6, 9 and 12 months",
                "24 reading prompts to try",
                "My 100-book shelf: color in a spine for every book you finish",
            ]),
            ("h3", "Logs and trackers"),
            ("ul", [
                "Monthly reading log (6 pages, two months to a page) for books and pages read",
                "Genre tracker, from literary fiction and mystery to poetry, memoir and science",
                "Books I've Read index, numbered 1 to 100 to match the review pages",
                "To Be Read (4 pages) and Books to Buy (2 pages)",
            ]),
            ("h3", "At the back"),
            ("ul", [
                "Series tracker (2 pages)",
                "Books borrowed and books lent",
                "Book club notes (6 pages)",
                "Quotes to keep (6 pages)",
                "Words I looked up, authors to explore, and set aside (books you didn't finish, no guilt)",
                "Page to screen, bookshops and libraries to visit, and reading sessions",
                "My year in books: your top five, your own book awards, and goals for the year ahead",
            ]),
            ("h2", "See inside"),
            ("inside",),
            ("h2", "Format and size"),
            ("ul", [
                "Paperback, 7 x 10 in",
                "152 pages, white paper",
                "Undated, 100 numbered one-page reviews",
            ]),
            ("h2", "Who it's for"),
            ("p", "Readers who want to remember what they read: book club members, readers working toward a yearly reading goal, anyone who keeps a long TBR list, and people who like to look back on a year in books. It covers print, ebooks and audiobooks, and there's a no-guilt page for the books you set aside."),
            ("h2", "More from our shop"),
            ("shopmore", "For extra pages in other sizes,"),
        ],
    },
    {
        "path": "shop/habit-and-mood-tracker-journal/",
        "asin": "B0HSTYDQ8K",
        "also_asins": ("B0HQ5TLDK3",),
        "crumb": "Habit & Mood Tracker Journal",
        "h1": "Habit & Mood Tracker Journal",
        "title": "Undated Habit & Mood Tracker Journal",
        "desc": "An undated 12-month habit and mood tracker journal in A5 or 6 x 9: a 10-habit tracker, 31-day mood log, monthly review and 52 weekly check-ins.",
        "lede": "Keep track of your habits, your moods and your energy, one day at a time. An undated 12-month journal with a habit tracker, a mood tracker and a month review for every month, plus a two-page weekly check-in for all 52 weeks. Start any month you like.",
        "amazon_end": [
            ("View the A5 edition on Amazon", "B0HSTYDQ8K"),
            ("View the 6 x 9 edition on Amazon", "B0HQ5TLDK3"),
        ],
        "schema_name": "Habit & Mood Tracker Journal: Undated - 12 Months",
        "schema_desc": "An undated 12-month journal for your habits, moods and energy. Each month has a 10-habit tracker, a 31-day mood tracker and a month review, plus a two-page weekly check-in for all 52 weeks.",
        "schema_image": "B0HSTYDQ8K-habit-and-mood-tracker-spread-p6-7.jpg",
        "editions": [
            {"name": "Habit & Mood Tracker Journal: Undated - 12 Months, A5 Size",
             "pages": 168, "published": "2026-11-25", "asin": "B0HSTYDQ8K"},
            {"name": "Habit & Mood Tracker Journal: Undated - 12 Months",
             "pages": 166, "published": "2026-11-03", "asin": "B0HQ5TLDK3"},
        ],
        "shots": [
            ("habit-and-mood-tracker-spread-p6-7", "Habit tracker and mood tracker, pages 6-7",
             "Habit tracker and mood tracker, pages 6-7 of the Habit & Mood Tracker Journal: a 10-habit, 31-day tracker beside a 31-day mood, energy and sleep log"),
            ("weekly-checkin-spread-p8-9", "Weekly check-in, pages 8-9",
             "Weekly check-in, pages 8-9 of the Habit & Mood Tracker Journal: daily mood, energy, sleep, water and movement beside wins, gratitude and next-week notes"),
        ],
        "faq": [
            ("Is the Habit & Mood Tracker Journal dated?",
             "No. It's undated and covers 12 months. You write in your own dates, so you can start any month and your week can start on any day."),
            ("What sizes does it come in?",
             "Two paperback sizes: A5 (5.83 x 8.27 inches, 168 pages) and 6 x 9 inches (166 pages)."),
            ("How many habits can I track?",
             "Each month has a habit tracker with room for 10 habits across 31 days."),
            ("What does the mood tracker include?",
             "For each of 31 days you log mood, energy, sleep hours and a short note. There's also a year in pixels page to color one square a day for the whole year."),
            ("Is there a weekly section?",
             "Yes. All 52 weeks have a two-page check-in spread with daily mood, energy, sleep, water and movement, plus wins, gratitude and one thing to carry into next week."),
            ("What's the difference between the A5 and 6 x 9 editions?",
             "The contents are the same trackers and reviews. The A5 edition is slightly smaller, has 168 pages and 4 notes pages (3 dot grid, 1 lined). The 6 x 9 edition has 166 pages and 3 notes pages."),
            ("Where can I buy it?",
             "Both editions are sold as paperbacks on Amazon."),
        ],
        "blocks": [
            ("amazons", [
                ("View the A5 edition on Amazon", "B0HSTYDQ8K"),
                ("View the 6 x 9 edition on Amazon", "B0HQ5TLDK3"),
            ]),
            ("h2", "What it is"),
            ("p", "An undated paperback journal in two sizes, both with a soft blush arch cover: a compact A5 edition and a 6 x 9 inch edition. You write in your own dates, so your year can start in any month and your week can start on any day."),
            ("h2", "Set up once"),
            ("ul", [
                ("Nameplate", "and a how-to-use page"),
                ("My key:", "choose your mood colors, define a 1 to 5 energy scale, set habit marks (done, partly done, planned rest, not today) and your daily sleep, water and movement goals"),
                ("Year in pixels:", "color one square a day for a whole year"),
                ("What I want to build:", "how you want to feel, the habits you want and why, the smallest version of each, and what you want to let go of"),
            ]),
            ("h2", "Every month (12 in all)"),
            ("ul", [
                ["A ", ("b", "habit tracker"), " with room for 10 habits across 31 days"],
                ["A ", ("b", "mood tracker"), " for 31 days: mood, energy, sleep hours and a short note"],
                ["A ", ("b", "month review:"), " what went well, what was hard, what to change, a moment to remember, and what you're proud of"],
                ["A ", ("b", "month in numbers"), " page: habit totals with keep, tweak or drop, a mood count, average sleep, and one thing to try next month"],
            ]),
            ("h2", "Every week (52 in all)"),
            ("ul", [
                ["A two-page ", ("b", "weekly check-in"), " spread: each day has mood, energy, sleep, water, movement and a note"],
                "The facing page holds your wins, what lifted your mood, what drained you, three things you're grateful for, and one thing to carry into next week",
            ]),
            ("h2", "At the back"),
            ("ul", [
                ("Habit ideas", "to tick off and try"),
                ("Make it stick:", "plan one habit at a time, with when, where, the smallest version and a small reward"),
                ("Triggers and patterns:", "what happened, how you felt and what helped"),
                ("My feel-better list", "for when you need calm or energy"),
                [("b", "My year in review"), " and ", ("b", "Looking ahead")],
                "Notes pages",
            ]),
            ("h2", "See inside"),
            ("inside",),
            ("h2", "Format and size"),
            ("table", ["", "A5 edition", "6 x 9 edition"], [
                ["Format", "Paperback", "Paperback"],
                ["Size", "5.83 x 8.27 in (A5)", "6 x 9 in"],
                ["Pages", "168", "166"],
                ["Interior", "Black and white on white paper", ""],
                ["Notes pages", "4 (3 dot grid, 1 lined)", "3"],
            ]),
            ("p", "Both editions are undated and cover 12 months and 52 weeks."),
            ("h2", "Who it's for"),
            ("p", "Anyone building new habits, keeping an eye on their moods and energy, or looking for patterns between sleep, movement and how they feel. It's a good fit if you like the trackers from dot grid journaling but would rather not draw the layouts yourself. Because it's undated, you can start in any month and pick it back up after a break without wasted pages."),
            ("em", "This journal is for personal reflection and tracking. It is not medical or mental health advice, diagnosis or treatment."),
            ("h2", "More from our shop"),
            ("shopmore", "For extra tracker pages,"),
        ],
    },
]

def book_page_path(asin):
    """Path of a book's detail page, or "" when that book has no page of its own."""
    for book in BOOK_PAGES:
        if book["asin"] == asin or asin in book.get("also_asins", ()):
            return book["path"]
    return ""

def _book_inline(parts):
    bits = []
    for part in parts:
        if isinstance(part, tuple):
            bits.append(f"<strong>{E(part[1])}</strong>")
        else:
            bits.append(E(part))
    return "".join(bits)

def _book_li(item):
    if isinstance(item, list):
        return f"<li>{_book_inline(item)}</li>"
    if isinstance(item, tuple):
        label, rest = item
        return f"<li><strong>{E(label)}</strong> {E(rest)}</li>"
    return f"<li>{E(item)}</li>"

def _book_inside(book):
    """See-inside spreads. Shutdown's files keep the ?v=1 already used on /shop."""
    ver = f"?v={book['img_v']}" if book.get("img_v") else ""
    figs = []
    for n, (stem, caption, alt) in enumerate(book["shots"]):
        path = ROOT / "site/assets/shop/inside" / f"{book['asin']}-{stem}.jpg"
        if not path.is_file():
            raise SystemExit(f"missing inside image {path}")
        w, h = _inside_dim(book["asin"], stem)
        src = f"/assets/shop/inside/{book['asin']}-{stem}.jpg{ver}"
        img = (f'<img src="{src}" alt="{E(alt)}" width="{w}" height="{h}" '
               f'sizes="{inside_sizes("inside-grid spreads", n)}" loading="lazy" decoding="async">')
        figs.append(f'<figure>{inside_zoom(src, img)}<figcaption>{E(caption)}</figcaption></figure>')
    return f'<div class="inside-grid spreads">{"".join(figs)}</div>'

def _book_amazon_link(label, asin):
    url = own_amazon_link(f"https://www.amazon.com/dp/{asin}")
    return (f'<a class="btn" href="{E(url)}" data-own-product rel="noopener" target="_blank">'
            f'{E(label)}</a>')

def _book_amazon(book, label):
    return f"<p>{_book_amazon_link(label, book['asin'])}</p>"

def _book_amazon_links(links):
    return "<p>" + " · ".join(_book_amazon_link(label, asin) for label, asin in links) + "</p>"

def _book_table(headers, rows):
    head = "".join(
        '<th scope="col"><span class="sr-only">Spec</span></th>' if not header else f'<th scope="col">{E(header)}</th>'
        for header in headers)
    body = ""
    for row in rows:
        cells = f'<th scope="row">{E(row[0])}</th>'
        for i, cell in enumerate(row[1:], start=1):
            cells += f'<td data-label="{E(headers[i] or row[0])}">{E(cell)}</td>'
        body += f"<tr>{cells}</tr>\n"
    return (f'<div class="table-wrap"><table class="tp-table"><thead><tr>{head}</tr></thead>'
            f'<tbody>\n{body}</tbody></table></div>')

def shop_more_strip(here=""):
    """Compact cross-links among our shop detail pages so none of them sits on a single inbound link."""
    items = [(b["path"], b["crumb"]) for b in BOOK_PAGES] + [(TPT_PAGE_PATH, "Teachers Pay Teachers")]
    links = []
    for path, label in items:
        if path.rstrip("/") == here.rstrip("/"):
            continue
        links.append(f'<a href="/{path}">{E(label)}</a>')
    return ('<nav class="shop-more" aria-label="More planners and printables">'
            '<p class="eyebrow">More planners &amp; printables</p>'
            f'<p>{" · ".join(links)}</p></nav>')

def _book_shopmore(lead):
    return ("<p>See all of our printed planners and journals on the "
            '<a href="shop/">shop page</a>. '
            f'{E(lead)} '
            f'<a href="{E(PRINT_DROP_URL)}" rel="noopener" target="_blank">The Print Drop</a> '
            "is our tool for making custom planner pages.</p>")

def _book_closing(book):
    end = book["amazon_end"]
    if isinstance(end, list):
        return _book_amazon_links(end)
    return _book_amazon(book, end)

def _book_blocks(book):
    parts = []
    for block in book["blocks"]:
        kind = block[0]
        if kind == "h2":
            parts.append(f"<h2>{E(block[1])}</h2>")
        elif kind == "h3":
            parts.append(f"<h3>{E(block[1])}</h3>")
        elif kind == "p":
            parts.append(f"<p>{E(block[1])}</p>")
        elif kind == "ul":
            parts.append("<ul>" + "".join(_book_li(item) for item in block[1]) + "</ul>")
        elif kind == "em":
            parts.append(f"<p><em>{E(block[1])}</em></p>")
        elif kind == "amazon":
            parts.append(_book_amazon(book, block[1]))
        elif kind == "amazons":
            parts.append(_book_amazon_links(block[1]))
        elif kind == "tip":
            parts.append(f'<p><a class="btn" href="{E(book["tip_url"])}" rel="noopener" target="_blank">{E(block[1])}</a></p>')
        elif kind == "inside":
            parts.append(_book_inside(book))
        elif kind == "table":
            parts.append(_book_table(block[1], block[2]))
        elif kind == "shopmore":
            parts.append(_book_shopmore(block[1]))
        else:
            raise SystemExit(f"{book['path']}: unknown block {kind}")
    return "\n".join(parts)

def _book_faq_html(book):
    items = "".join(
        f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a)}</p></details>'
        for q, a in book["faq"])
    return f'<section class="card faq" id="book-faq"><h2>FAQ</h2>{items}</section>'

def _book_jsonld(book):
    """Book markup from the approved draft. No price and no offers."""
    data = {
        "@context": "https://schema.org",
        "@type": "Book",
        "name": book["schema_name"],
        "author": {"@type": "Organization", "name": "Stationery Drop Watch"},
        "publisher": {"@type": "Organization", "name": "Stationery Drop Watch LLC"},
    }
    if book.get("editions"):
        # One work with an edition for each size. The draft leaves format, page count and
        # date off the parent and puts them on workExample.
        data["inLanguage"] = "en"
        data["description"] = book["schema_desc"]
        data["image"] = BASE + "assets/shop/inside/" + book["schema_image"]
        data["url"] = url_for(book["path"])
        data["workExample"] = [
            {"@type": "Book", "name": edition["name"], "bookFormat": "https://schema.org/Paperback",
             "numberOfPages": edition["pages"], "datePublished": edition["published"],
             "sameAs": f"https://www.amazon.com/dp/{edition['asin']}"}
            for edition in book["editions"]]
        return data
    data["bookFormat"] = "https://schema.org/Paperback"
    data["numberOfPages"] = book["pages"]
    data["inLanguage"] = "en"
    data["datePublished"] = book["published"]
    data["description"] = book["schema_desc"]
    data["image"] = BASE + "assets/shop/inside/" + book["schema_image"]
    data["url"] = url_for(book["path"])
    data["sameAs"] = f"https://www.amazon.com/dp/{book['asin']}"
    return data

def _book_faq_ld(book):
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
            for q, a in book["faq"]],
    }

def build_book_page(book):
    """One book page, in the same shell as /shop/teachers-pay-teachers/."""
    fname = book["path"]
    body = f"""
<article class="prose shop shop-wide">
{crumbs(("shop/", "Shop"), (fname, book["crumb"]))}
{eyebrow("Shop")}
<h1>{E(book["h1"])}</h1>
<p class="lede">{E(book["lede"])}</p>
{amazon_associate_note()}
{_book_blocks(book)}
{_book_faq_html(book)}
{_book_closing(book)}
{shop_more_strip(fname)}
</article>"""
    return fname, page(
        fname, book["title"], book["desc"], body,
        ld=(crumbs_ld(("shop/", "Shop"), (fname, book["crumb"])), _book_jsonld(book), _book_faq_ld(book)))

def build_about():
    alert_trackers = names_and(["Hobonichi"] + [SECTIONS[k]["name"] for k in LIVE] + (["limited-edition inks"] if INK_LIVE else []))
    n_checked = N_STORES  # same count as the FAQ and footer: shops the checker actually checks
    body = f"""
<article class="prose">
{crumbs(("about/", "About"))}
{eyebrow("About", "how we check stock")}
<h1>About Stationery Drop Watch</h1>
<p class="lede">Limited planners sell out fast, and every shop only posts its own restocks. This site checks them all in one place.</p>
<p>{independent_note()}</p>
{signup()}
<p>New here? Start with <a href="where-to-buy-hobonichi-2027/">where to buy the Techo 2027</a> or the <a href="best-dot-grid-journals/">best dot grid journals compared</a>. Our own planners, journals and printables are in the <a href="shop/">shop</a>.</p>
<section class="couple" aria-labelledby="couple-h">
<h2 id="couple-h">The couple behind Drop Watch</h2>
<p>Drop Watch is run by Andrew Robinson. He built the tracker after seeing how frustrating it was for his partner, Arden, to keep up with planner restocks, and now they run it together. Stationery Drop Watch is built in Hamtramck, Michigan.</p>
<p>We also make <a href="{PRINT_DROP_URL}" rel="noopener" target="_blank">The Print Drop, a tool for making custom planner pages</a> you print at home.</p>
<p>Stationery Drop Watch is operated by Stationery Drop Watch LLC, a Michigan limited liability company.</p>
</section>
<h2>How it works</h2>
<p>A small script visits the public product pages of {n_checked} stores {CHECK_FREQ}, at a polite pace and following each store's robots.txt. It reads whether each listing can be bought right now. On a sold-out Hobonichi Store row, a short note passes on what Hobonichi's own store data says: a restock is planned, a restock is undecided, or sales have ended. Each brand family has its own section, never mixed: the <a href="{HOBO_TRACKER}">Hobonichi tracker</a> (the official store and independent shops){"".join(f', <a href="{SECTIONS[k]["slug"]}/">{E(SECTIONS[k]["name"])}</a> ({E(shop_names(k))})' for k in LIVE)}{f', and <a href="{INK_SLUG}/">limited-edition and anniversary fountain pen inks</a> (Diamine, Sailor, Robert Oster, Wearingeul and Ferris Wheel Press, only at shops on each brand\'s own dealer list)' if INK_LIVE else ''}.{f' Separately, our <a href="{LAMY_SLUG}/">Lamy release calendar</a> lists Lamy&#x27;s special and limited edition pens, when each was first listed, and the authorized shops that sell them. It is not a tracker, and we don&#x27;t check stock on those links.' if LAMY_LIVE else ''} When a sold-out listing becomes available again, check <a href="index.html#restocked">Recent restocks</a> or the inks page for ink restocks. Restock emails cover {E(alert_trackers)}. You choose which trackers to follow.</p>
<p>We only show what the stores report. If a check fails, we say so instead of guessing.</p>
<p>Clip, the paper clip with the magnifying glass on our <a href="index.html">home page</a>, is the site's mascot.</p>
{TIP_ABOUT}
<h2>Contact</h2>
<p>Questions, corrections, or a shop we should track? Email {mailto_email()}. The <a href="contact/">contact page</a> is there too.</p>
</article>"""
    org_ld = {"@context": "https://schema.org", **organization()}
    return page("about/", "About Stationery Drop Watch: how we check stock", f"How we check {n_checked} shops for Hobonichi, dot grid, everyday notebook, Field Notes, Tomoe River planner and ink restocks.", body, ld=(crumbs_ld(("about/", "About")), org_ld))

def build_contact():
    """Visible contact page. The address is a mailto link, wrapped so Cloudflare Email Obfuscation leaves it alone.
    The independent-site note is in the footer, so the body doesn't repeat it."""
    fname = "contact/"
    shown = mailto_email()
    body = f"""
<article class="prose">
{crumbs((fname, "Contact"))}
{eyebrow("Contact", "Stationery Drop Watch")}
<h1>Contact</h1>
<p class="lede">Stationery Drop Watch checks planner, journal and limited-edition ink stock at official stores and independent shops, and writes down what each shop last reported.</p>
<p>Stationery Drop Watch LLC is run by Andrew Robinson and can be reached at {shown}. Questions, corrections, or a shop we should track are welcome.</p>
<p>Mail can be sent to:<br>{mailing_address_block()}</p>
<p class="small"><a href="about/">About</a> explains how the checks work. <a href="privacy/">Privacy</a> explains the email list.</p>
</article>"""
    desc = ("How to reach Stationery Drop Watch with questions, corrections, or a shop to add to the stock trackers. "
            "Email us at the address on this page.")
    return fname, page(fname, "Contact", desc, body, ld=(crumbs_ld((fname, "Contact")),))

# --- Product restock pages (one indexable page per tracked product group) ---------------------
# Every status on these pages comes from data/stock.json exactly as the checker wrote it.
def _is_a6_book(p):
    return p.get("canonical") in ("original-a6-en", "original-a6-jp", "original-a6-jp-one-piece", "original-a6-avec-jp") or (
        p["type"] == "Book" and not p.get("canonical") and "a6" in p["label"].lower()
        and "planner book" not in p["label"].lower())

GROUPS = [
    dict(slug="hobonichi-techo-2027-original-a6", short="Original A6", product="Hobonichi Techo 2027 Original (A6)",
         match=_is_a6_book,
         desc="Is the Hobonichi Original A6 in stock? Live status for the English and Japanese books at {shops} shops, with a link to each shop's listing.",
         intro="The Original is Hobonichi's A6 one-page-a-day book, sold in an English and a Japanese edition. "
               "The Japanese Avec is the same Original split into two books, January to June and July to December. "
               "Below is what each shop we track reported at its last check: in stock, on preorder, sold out, or not on sale yet. "
               "If a check failed we say \"Couldn't check\" rather than guess."),
    dict(slug="hobonichi-techo-2027-planner-a6", short="Planner A6", product="Hobonichi Techo 2027 Planner (A6)",
         match=lambda p: p.get("canonical") == "planner-a6-en",
         desc="Is the Hobonichi Planner A6 in stock? Live status for the English Planner Book at {nshops}, with a link to each shop's listing. See each shop's page.",
         intro="The Planner is Hobonichi's English-language A6 one-page-a-day book, with a January start and Monday-start weeks. "
               "Hobonichi lists it as a separate line from the Original book (English Planner Book on the official store). "
               "Below is what each shop we track reported at its last check: in stock, on preorder, sold out, or not on sale yet. "
               "If a check failed we say \"Couldn't check\" rather than guess."),
    dict(slug="hobonichi-techo-2027-cousin-a5", short="Cousin A5", product="Hobonichi Techo 2027 Cousin (A5)",
         match=lambda p: p.get("canonical") in ("cousin-a5-en", "cousin-avec-a5-jp"),
         desc="Is the Hobonichi Cousin A5 in stock? Live status for the English Cousin and the Japanese Avec set at {shops} shops, with every restock we spot.",
         intro="The Cousin is the A5 version of the Techo, with a page a day and more room to write. "
               "Here's what each shop we track reported for the English Cousin and for the Japanese Cousin Avec, the two-book set with January to June and July to December, at its last check."),
    dict(slug="hobonichi-weeks-2027", short="Weeks", product="Hobonichi Weeks 2027",
         match=lambda p: p["type"] == "Weeks",
         desc="Is Hobonichi Weeks 2027 in stock? Live status for Midnight Blue, Canaria Yellow, tanakadaisuke: Starlight and more at {shops} shops. Check each shop's page.",
         intro="Weeks is Hobonichi's slim, wallet-size weekly planner, and the popular covers sell out fast. "
               "These are the 2027 Weeks listings we track, grouped by design, with the status each shop reported at its last check."),
    dict(slug="hobonichi-weeks-mega-2027", short="Weeks Mega", product="Hobonichi Weeks Mega 2027",
         match=lambda p: p["type"] == "Weeks Mega",
         desc="Is Hobonichi Weeks Mega 2027 in stock? Live status for each tracked design at {shops} shops, with a link to every shop's listing. Check each shop's page.",
         intro="Weeks Mega is the Weeks planner with extra blank pages at the back. "
               "Here's what each shop we track reported for the 2027 Weeks Mega listings at its last check."),
    dict(slug="hobonichi-techo-2027-hon", short="HON", product="Hobonichi Techo 2027 HON",
         match=lambda p: p["type"] == "HON",
         desc="Is the Hobonichi Techo 2027 HON in stock? Live status for each tracked A5 and A6 HON book at {shops} shops, with a link to each listing. Check each shop's page.",
         intro="The HON is Hobonichi's book with the cover attached. Slash (Navy), Bow & Tie: Sheep Sheep Sheep, Yumi Kitagishi: White Cat and Rabbit’s Tea Room, "
               "Hiroko Kubota: String Telephone Until the Moon is Full and V&A Series: Vine are tracked here in A5 and in A6. "
               "Hobonichi's own page for each size sells the English and Japanese books, so the Hobonichi Store has a separate English edition line and Japanese edition line for each. "
               "A shop row names the language that shop sells."),
    dict(slug="hobonichi-techo-2027-covers", short="Covers", product="Hobonichi Techo 2027 cover",
         match=lambda p: p["type"] == "Cover",
         desc="Are Hobonichi Techo 2027 covers in stock? Live status for the tracked A6 and A5 covers at {shops} shops, with a link to each listing. Check each shop's page.",
         intro="Popular Hobonichi covers can sell out within minutes of a drop. "
               "We track the covers that sold best in Hobonichi's first-week overseas ranking, plus more: A6 covers for the Original, A5 covers for the Cousin, and 5-year techo covers in both sizes. Weeks covers are on the Weeks page. "
               "Here's what each shop reported at its last check."),
    dict(slug=DOTGRID_SLUG, short="Dot grid journals", product="Dot grid journal", section="dotgrid", featured=True,
         search_hint="Ice Castle, 8x8, kraft…",
         match=is_dotgrid,
         eyebrow="Dot grid journaling", unit="listings",
         open_hint="Open a row to go straight to that exact size and color on the shop's site",
         guide_q="Do sizes, papers and colors sell out on their own?",
         guide="Dot grid journals come in several sizes, papers and colors, and each one sells out on its own. "
               "We check the exact variant named in each row, so \"In stock\" means that size and color, not just some version of the journal. "
               "To compare paper weight, pages and size across the four brands, see <a href=\"best-dot-grid-journals/\">best dot grid journals compared</a>.",
         # The Archer and Olive page keeps the old URL (AO_SLUG) and links back here.
         # The title, heading, nav, and breadcrumb name every maker we check.
         title=f"Dot grid journal restock tracker: {dotgrid_checked_brand_names()}",
         desc=dotgrid_meta_desc(),
         og_image=OG_DOTGRID, og_alt=OG_DOTGRID_ALT,
         after_lede=lambda: everyday_see_also(),
         intro="Popular dot grid journals and limited editions sell out, and every brand only posts its own restocks. "
               f"We track a focused set of flagship dot grid notebooks from {dotgrid_checked_brand_names()}, size by size and color by color, plus Archer and Olive's dot grid refills. {dotgrid_where_checked()} "
               + (dotgrid_link_only_clause() + " " if dotgrid_link_only_clause() else "") +
               "This page covers those dot grid notebooks and refills, not pens or other paper, and Hobonichi and our other sections have their own pages."),
    # Archer and Olive only. Keeps the old tracker URL, links to the four-brand tracker (DOTGRID_SLUG).
    dict(slug=AO_SLUG, short="Archer and Olive", product="Archer and Olive dot grid journal", section="dotgrid", aux=True,
         parent=DOTGRID_SLUG, seo_title="Archer and Olive dot grid journal restock tracker",
         match=lambda p: is_dotgrid(p) and (p["store_id"] == "archerolive" or (p.get("canonical") or "").startswith("ao-")),
         search_hint="Ice Castle, Stag, refill…",
         eyebrow="Archer and Olive", unit="listings",
         open_hint="Open a row to go straight to that exact size and color on the Archer and Olive store",
         guide_q="Do Archer and Olive sizes and colors sell out on their own?",
         guide="Archer and Olive notebooks, including the A5 dot grid, come in several sizes and colors, and each one sells out on its own. "
               "We check the exact variant named in each row, so \"In stock\" means that size and color, not just some version of the design. "
               "To compare paper weight, pages and size across the four brands, see <a href=\"best-dot-grid-journals/\">best dot grid journals compared</a>.",
         title="Archer and Olive dot grid journal restock tracker",
         desc="Are Archer and Olive dot grid notebooks and refills in stock? Live status for each design, size and color, checked on the Archer and Olive store itself.",
         og_image=OG_DOTGRID, og_alt=OG_DOTGRID_ALT,
         intro="Archer and Olive designs and limited editions sell out, and each size and color goes on its own. "
               "This page tracks Archer and Olive's dot grid notebooks and dot grid refills on the Archer and Olive store, size by size and color by color.",
         after_lede=lambda: f'<p class="small">Looking for Leuchtturm1917, Scribbles That Matter or Notebook Therapy too? '
                            f'See the <a href="{DOTGRID_SLUG}/">dot grid journal restock tracker</a>, which covers all four brands.</p>'),
    # Everyday notebooks: one collapsible brand block (Leuchtturm1917, Rhodia, Archer and Olive),
    # each ruling a compare table inside it. A brand with no listings is left out.
    dict(slug=EVERYDAY_SLUG, short="Everyday notebooks", product="Everyday notebook", section="everyday",
         h1="Everyday notebooks restock tracker", seo_title="Everyday notebooks restock tracker",
         search_hint="Webbie, lined, Ice Castle…",
         match=lambda p: section_of(p) == "everyday",
         eyebrow="Everyday notebooks", unit="listings",
         open_hint="Open a row to go straight to that exact ruling and color on the shop's site",
         guide_q="Does each ruling and color sell out on its own?",
         guide="Yes. Each ruling and cover color is its own listing or variant at the shop, and it sells out on its own. "
               "We check the exact variant named in each row, so \"In stock\" means that ruling and color. "
               f'Dot grid pages are on the <a href="{DOTGRID_SLUG}/">dot grid journal restock tracker</a>.',
         title="Everyday notebooks restock tracker",
         desc="Are everyday notebooks in stock? Ruled, squared, lined, graph and blank pages at {nshops}, checked about every 30 minutes.",
         intro="Everyday notebooks are the ones you keep reaching for: ruled, squared, lined, graph and blank pages for notes, lists and sketches. "
               "Popular colors and designs still sell out, one ruling at a time. "
               "We track Leuchtturm1917, Rhodia, Archer and Olive, Hobonichi, Stalogy and the other notebook lines below. "
               "That includes Leuchtturm1917 Medium (A5) hardcovers, Rhodia Webnotebooks, Rhodiarama hardcovers and top-staplebound pads, "
               "Archer and Olive A5 lined and blank notebooks, Hobonichi graph, lined and blank notebooks, "
               "Stalogy 365 Days and 1/2 Year notebooks, Maruman Mnemosyne, Tomoe River notebooks from Sanzen and Sakae TP, "
               "Sterling Ink, Aura Estelle and Wonderland 222 Tomoe River notebooks, "
               "Nakabayashi Yu-Sari, Sakae Iroful and LIFE Noble notebooks. "
               "The same page tracks Leuchtturm1917 2027 daily and weekly planners, color by color. "
               "Flagship dot grid journals have their own page.",
         after_lede=lambda: f'<p class="small">Looking for dot grid? See the <a href="{DOTGRID_SLUG}/">dot grid journal restock tracker</a>, '
                            f'including the <a href="{DOTGRID_SLUG}/leuchtturm1917-hardcover-a5-dotted/">Leuchtturm1917 Hardcover Medium (A5) dotted</a>.</p>'),
    # Field Notes (owner t3038u, t3041s13725): one card per edition or product, grouped in category accordions.
    dict(slug=FIELDNOTES_SLUG, short="Field Notes", product="Field Notes", section="fieldnotes",
         h1="Field Notes restock tracker", seo_title="Field Notes Quarterly restock tracker",
         search_hint="Paletas, Lucky, Pitch Black…",
         match=lambda p: section_of(p) == "fieldnotes",
         eyebrow="Field Notes", unit="listings", folds=FIELDNOTES_FOLDS,
         open_hint="Open a shop's name to go straight to that exact edition or pack on the shop's site",
         guide_q="Does each pack sell out on its own?",
         guide="Yes. Each Quarterly Edition, pack and paper style is its own listing or variant at the shop, and it sells out on its own. "
               "A shop can get more of an edition later, so one shop can restock while the others stay sold out. "
               "We check the exact listing or variant named in each row, so \"In stock\" means that pack.",
         title="Field Notes Quarterly restock tracker",
         desc="Are Field Notes Quarterly Editions and memo books in stock? Live status pack by pack at {nshops}, checked about every 30 minutes.",
         intro="Field Notes Quarterly Editions are limited runs, and the newest packs sell out one shop at a time. "
               "We track Field Notes memo books, notebooks and planners, edition by edition and pack by pack: Quarterly and limited editions, "
               "special series like National Parks and Explore America, and the core line from Original Kraft to Pitch Black, "
               "at independent shops in the US, Canada and the UK.",
         after_lede=lambda: f'<p class="small">Looking for other everyday notebooks? See <a href="{EVERYDAY_SLUG}/">Everyday notebooks</a>.</p>'
                            f'<p class="small">Guide: <a href="{FN_GUIDE_SLUG}/">Field Notes Quarterly Editions and where to buy</a>.</p>'),
    # Indie Tomoe River planners: one collapsible brand block per maker, same accordion as Dot grid journals.
    dict(slug=TOMOE_SLUG, short="Tomoe River planners", product="Indie Tomoe River planner", section="tomoe",
         h1="2027 Tomoe River Planner Restock Tracker", seo_title="Indie Tomoe River planners restock tracker",
         search_hint="Sterling Ink, Magnet Planner, Wonderland 222…",
         match=lambda p: section_of(p) == "tomoe",
         eyebrow="Indie Tomoe River planners", unit="listings",
         open_hint="Open a shop's name to go straight to that exact planner or variant on the shop's site",
         guide_q="Does each cover color sell out on its own?",
         guide="Yes. Each planner listing, and each color or variant we track on its own row, sells out independently. "
               "We check the exact listing or variant named in each row, so \"In stock\" means that planner. "
               "Tomoe River notebooks stay on the Everyday notebooks page.",
         title="Indie Tomoe River planners restock tracker",
         desc="Are indie Tomoe River planners in stock? Sterling Ink, TAKE A NOTE, Aura Estelle and Wonderland 222 at {nshops}, checked about every 30 minutes.",
         intro="These indie makers print 2027 planners on Tomoe River paper, and popular sizes and colors sell out one listing at a time. "
               "We track Sterling Ink, TAKE A NOTE, Aura Estelle and Wonderland 222, including authorized stockists Yoseka Stationery, M.Lovewell and Atlas Stationers. "
               "Tomoe River notebooks, including Sterling Ink, Aura Estelle and Wonderland 222, stay on the Everyday notebooks page.",
         after_lede=lambda: f'<p class="small">Looking for Tomoe River notebooks? See <a href="{EVERYDAY_SLUG}/">Everyday notebooks</a>.</p>'),
]

# Fan-run Field Notes catalogue. Shown only on the Field Notes tracker, near the bottom.
FN_COLLECTORS_ARCHIVE_URL = "https://fncarchive.com/"


def field_notes_collector_resources():
    """Understated collector note for the Field Notes restock tracker. No signup form."""
    return (
        '<section class="card" id="collector-resources">'
        "<h2>Collector Resources</h2>"
        f'<p><a href="{E(FN_COLLECTORS_ARCHIVE_URL)}" target="_blank" rel="noopener noreferrer">FN Collectors Archive</a></p>'
        '<p class="muted">A free, fan-run Field Notes catalogue where collectors can log editions they own, '
        "keep a wishlist, and match trades for older or sold-out releases.</p>"
        "</section>"
    )

for _g in GROUPS:  # one name per page: H1 is "<product> restock tracker" unless the group sets a wider h1
    _g.setdefault("h1", _g["product"] + " restock tracker")
for _g in GROUPS:  # Hobonichi pages never pick up listings from another section
    if g_sec(_g) == "hobonichi":
        _g["match"] = (lambda m: lambda p: section_of(p) == "hobonichi" and m(p))(_g["match"])
# A section's page exists only once it has listings; until then it sits in the "Coming to the tracker" box.
GROUPS = [g for g in GROUPS if g_sec(g) == "hobonichi" or g_sec(g) in LIVE]

def latest(*isos):
    return max(i for i in isos if i)

def group_listings(g):
    return [p for p in stock["products"] if g["match"](p)]

def listing_group_id(l):
    """Group key for a listing. The canonical id is the product, so sizes and colors stay in one group."""
    return l.get("canonical") or ""

# Dot grid product groups follow the maker, not whichever other shop happens to list a Leuchtturm notebook.
# Archer and Olive stays together at the top, including the refill notebooks.
DOTGRID_BRAND_ORDER = ("archerandolive", "leuchtturm1917", "scribblesthatmatter", "rhodia", "notebooktherapy")
# Everyday notebooks use the same accordion, in the owner's brand order. Empty brands are omitted.
EVERYDAY_BRAND_ORDER = ("leuchtturm1917", "rhodia", "archerandolive", "hobonichi", "stalogy", "mnemosyne", "tomoe-river", "sterling-ink", "aura-estelle", "wonderland-222", "yusari", "iroful", "life")
EVERYDAY_BRAND_NAMES = {
    "leuchtturm1917": "Leuchtturm1917",
    "rhodia": "Rhodia",
    "archerandolive": "Archer and Olive",
    "hobonichi": "Hobonichi",
    "stalogy": "Stalogy",
    "mnemosyne": "Maruman Mnemosyne",
    "tomoe-river": "Tomoe River",
    "sterling-ink": "Sterling Ink",
    "aura-estelle": "Aura Estelle",
    "wonderland-222": "Wonderland 222",
    "yusari": "Nakabayashi Yu-Sari",
    "iroful": "Sakae Iroful",
    "life": "LIFE",
}
TOMOE_BRAND_ORDER = ("sterling-ink", "take-a-note", "aura-estelle", "wonderland-222")
TOMOE_BRAND_NAMES = {
    "sterling-ink": "Sterling Ink",
    "take-a-note": "TAKE A NOTE",
    "aura-estelle": "Aura Estelle",
    "wonderland-222": "Wonderland 222",
}
# Dedicated everyday brand pages. Tomoe River, Nakabayashi Yu-Sari and Sakae Iroful stay inline on the hub.
# Sterling Ink, Aura Estelle and Wonderland 222 notebooks (Dec 26, 2026) get their own pages so the hub stays smaller.
EVERYDAY_BRAND_PAGES = (
    ("leuchtturm1917", "leuchtturm1917", "Leuchtturm1917"),
    ("rhodia", "rhodia", "Rhodia"),
    ("archerandolive", "archer-and-olive", "Archer and Olive"),
    ("hobonichi", "hobonichi", "Hobonichi"),
    ("stalogy", "stalogy", "Stalogy"),
    ("mnemosyne", "maruman-mnemosyne", "Maruman Mnemosyne"),
    ("sterling-ink", "sterling-ink", "Sterling Ink"),
    ("aura-estelle", "aura-estelle", "Aura Estelle"),
    ("wonderland-222", "wonderland-222", "Wonderland 222"),
    ("life", "life", "LIFE"),
)
EVERYDAY_BRAND_PAGE = {bid: slug for bid, slug, _name in EVERYDAY_BRAND_PAGES}
# Ink brand ids stay as inks.json names them. Jacques Herbin's public slug is jacques-herbin.
INK_BRAND_PAGES = (
    ("ferris-wheel-press", "ferris-wheel-press", "Ferris Wheel Press"),
    ("diamine", "diamine", "Diamine"),
    ("herbin", "jacques-herbin", "Jacques Herbin"),
    ("sailor", "sailor", "Sailor"),
    ("wearingeul", "wearingeul", "Wearingeul"),
    ("robert-oster", "robert-oster", "Robert Oster"),
)
INK_BRAND_PAGE = {bid: slug for bid, slug, _name in INK_BRAND_PAGES}
BRAND_PAGE_ORDER = {DOTGRID_SLUG: DOTGRID_BRAND_ORDER, EVERYDAY_SLUG: EVERYDAY_BRAND_ORDER, TOMOE_SLUG: TOMOE_BRAND_ORDER}

def brand_group_key(cid, brand_order):
    base = cid.split("|", 1)[0]
    brand, pos = "", 10_000
    for i, c in enumerate(stores["canonical"]):
        if c["id"] == base:
            brand = c.get("brand") or ""
            pos = i
            break
    try:
        bi = brand_order.index(brand)
    except ValueError:
        bi = len(brand_order)
    return (bi, pos, cid)

def dotgrid_group_key(cid):
    return brand_group_key(cid, DOTGRID_BRAND_ORDER)

def status_rows(ls, oe=None, compact=False):
    order = {"in_stock": 0, "preorder": 1, "coming_soon": 2, "sold_out": 3, "unknown": 4, "gone_confirmed": 4}
    rows = []
    for l in sorted(ls, key=lambda l: (order.get(display_status(l), 9), shop_priority(l["store_id"]), l["store"])):
        dst = display_status(l)
        since = l.get("status_since")
        since_html = f' <span class="sub">since {time_tag(since)}</span>' if since and l["status"] != "unknown" else ""
        note = official_note(l)
        if note:
            since_html += f' <span class="sub official-note">{E(note)}</span>'
        observed = observation_html(l)
        if observed:
            since_html += " " + observed
        flag = observation_flag(l)
        if flag:
            since_html += " " + flag
        size, lang = listing_size(l), listing_language(l)
        country = REGION.get(l["store_id"], "")
        attrs = [f'data-store="{E(l["store_id"])}"', f'data-status="{E(dst)}"']
        if size or not compact:
            attrs.append(f'data-size="{E(size)}"')
        if lang or not compact:
            attrs.append(f'data-lang="{E(lang)}"')
        if country or not compact:
            attrs.append(f'data-country="{E(country)}"')
        region = region_tag(l["store_id"], compact=compact)
        if listing_gone(l):
            rows.append(f'<tr {" ".join(attrs)}><td>{E(l["store"])}{region} <span class="sub variant">{E(l.get("title") or l["label"])}</span></td>'
                        f'<td>{status_badge(dst)}{since_html}</td><td class="shop-action">Under review</td></tr>')
            continue
        action = "Check shop" if l["status"] in ("sold_out", "unknown", "coming_soon") else "Shop"
        rows.append(f'<tr {" ".join(attrs)}><td><a href="{E(l["url"])}" rel="noopener" target="_blank">{E(l["store"])}</a>{region} <span class="sub variant">{E(l.get("title") or l["label"])}</span></td>'
                    f'<td>{status_badge(dst)}{since_html}</td>'
                    f'<td class="shop-action"><a href="{E(l["url"])}" rel="noopener" target="_blank">{E(action)}</a></td></tr>')
    return "".join(rows)

def shop_table(rows, label):
    """Each group is a separate table, including those inside a disclosure."""
    if not rows:
        return ""
    return ('<div class="table-wrap" data-shop-table><table class="stock">'
            f'<caption class="sr-only">{E(label)}</caption>'
            '<thead><tr><th scope="col">Shop</th><th scope="col">Latest status</th>'
            f'<th scope="col">Action</th></tr></thead><tbody>{rows}</tbody></table></div>')


def collapsed_status_table(sl, lk=(), compact=False, hint=""):
    """Buying decision first: available rows, then collapsed sold-out and link-only lists."""
    buy = [l for l in sl if l["status"] in ("in_stock", "preorder")]
    soon = [l for l in sl if l["status"] == "coming_soon"]
    unk = [l for l in sl if l["status"] == "unknown"]
    sold = [l for l in sl if l["status"] == "sold_out"]
    visible = buy + soon + unk
    extra_buy = []
    if len(buy) > 6:
        extra_buy = buy[6:]
        visible = buy[:6] + soon + unk
    parts = [shop_table(status_rows(visible, compact=compact), "Shop listings")]

    def fold(kind, summary, table):
        parts.append(f'<details class="row-fold" data-rows="{kind}">'
                     f'<summary>Show {summary}</summary>{table}</details>')

    if extra_buy:
        shops = len({l["store_id"] for l in extra_buy})
        fold("available", f'{nshops(shops, "more shop")} with stock',
             shop_table(status_rows(extra_buy, compact=compact), "Additional available listings"))
    if sold:
        fold("sold", nshops(len(sold), "sold-out listing"),
             shop_table(status_rows(sold, compact=compact), "Sold-out listings"))
    if lk:
        shops = len({l["store_id"] for l in lk})
        fold("direct", f"{nshops(shops)} you can check directly",
             shop_table(link_status_rows(lk, compact=compact), "Shops to check directly"))
    if hint:
        parts.append(f'<p class="muted small shop-hint">{hint}</p>')
    return "".join(parts)

# Category accordions (Field Notes, owner t3041u: "similar to the Hobonichi tracker"): a group sets folds=((key, name), ...)
# and each canonical in stores.json names its block with "fold". Every block is a Hobonichi-style family block
# (details.fam-block), closed on load, with its in-stock count on the header and a jump link above the blocks.

def fold_blocks_html(g, order, sections, link_sections, ls):
    """Jump links plus one closed family block per category, each product a compare table inside it.
    Products keep the page order (stores.json canonical order). A product with no "fold" goes in a last "More" block,
    so nothing is ever dropped. Same markup as the dot grid brand accordions (brand_accordions_html), so the same
    assets/app.js code and CSS keep the counts in step with the filters and open a block from its jump link."""
    canon = {c["id"]: c for c in stores["canonical"]}
    names = dict(g["folds"])
    keys = [k for k, _ in g["folds"]]
    by = {}
    for cid in order:
        k = canon.get(cid, {}).get("fold")
        by.setdefault(k if k in names else "more", []).append(cid)
    hint = g.get("open_hint", "Open a shop's name to go straight to its listing")
    pills, blocks = [], []
    for k in keys + (["more"] if "more" in by else []):
        cids = by.get(k)
        if not cids:
            continue
        name = names.get(k, "More")
        fls = [l for cid in cids for l in sections.get(cid, []) + link_sections.get(cid, [])]
        tally = brand_tally(fls)
        fid = "fold-" + k
        secs = []
        for cid in cids:
            sl, lk = sections.get(cid, []), link_sections.get(cid, [])
            label = canon[cid]["label"] if cid in canon else (cid or "Other listings")
            head = label.split(" · ", 1)[1] if " · " in label else label
            meta = (f"{E(count_line(sl, g.get('unit', 'listings')).capitalize())} · {checked_line(sl)}"
                    if sl else "Link only, we don't check stock")
            badge = restock_badge_for_listings(sl)
            secs.append(f"""<section class="compare group-sec" id="{E(re.sub(r'[^A-Za-z0-9]+', '-', cid).strip('-') or 'other')}"{listings_attr(sl + lk)}{sort_attrs(sl + lk, head)}>
  <header class="compare-head"><h3>{E(head)}</h3>{badge}<p class="compare-tally">{meta}</p></header>
  {sold_everywhere_html(sl)}
  {collapsed_status_table(sl, lk, hint=hint)}
  {link_note(lk)}
</section>""")
        pills.append(f'<a class="brand-pill" href="#{fid}" data-brand-jump="{fid}"><span class="brand-pill-name">{E(name)}</span>'
                     f'<span class="brand-pill-count" data-brand-count>{E(tally)}</span></a>')
        blocks.append(f"""<details class="fam-block brand-accordion" id="{fid}">
  <summary><span class="fam-name">{E(name)}</span><span class="fam-meta" data-brand-count>{E(tally)}</span></summary>
  <div class="fam-products">{"".join(secs)}</div>
</details>""")
    nav = f'<nav class="brand-jump" aria-label="Browse by category"><span class="brand-jump-label">Categories</span>{"".join(pills)}</nav>'
    return nav + "".join(blocks) + region_legend(l["store_id"] for l in ls)

def list_filter(ls, hint, require_two_languages=False, language=True, *, sort_products=True):
    """Search, store, and status for a shop list. The table stays in the HTML, so it works with no JavaScript."""
    if len(ls) < 2:
        return ""
    seen = []
    for l in sorted(ls, key=lambda l: (shop_priority(l["store_id"]), l["store"].lower())):
        if l["store_id"] not in {s for s, _ in seen}:
            seen.append((l["store_id"], l["store"]))
    store_opts = "".join(f'<option value="{E(sid)}">{E(name)}</option>' for sid, name in seen)
    present_status = []
    for k, v in STATUS.items():
        if k == "gone_confirmed":
            if any(listing_gone(l) for l in ls):
                present_status.append((k, v))
        elif k == "unknown":
            if any(l["status"] == "unknown" and not listing_gone(l) for l in ls):
                present_status.append((k, v))
        elif k == "in_stock" or any(l["status"] == k for l in ls):
            present_status.append((k, v))
    status_opts = "".join(f'<option value="{k}">{v}</option>' for k, v in present_status)
    if any(l["status"] == "link_only" for l in ls):
        status_opts += f'<option value="link_only">{LINK_LABEL}</option>'
    sizes = facet_values(ls, listing_size)
    langs = [v for v in ("English", "Japanese") if any(listing_language(l) == v for l in ls)]
    size_label = (f'<label>Size<select data-filter="size"><option value="">All sizes</option>'
                  + "".join(f'<option value="{E(v)}">{E(v)}</option>' for v in sizes) + '</select></label>') if len(sizes) >= 2 else ""
    lang_label = ""
    lang_note = ""
    # Everyday notebooks name "English" on some Leuchtturm planner titles and on no other language.
    # A filter whose only choice is English does not change what a visitor sees.
    if language and show_language_filter(ls, listing_language) and not (require_two_languages and len(langs) < 2):
        lang_label = (f'<label>Language<select data-filter="lang"><option value="">All languages</option>'
                      + "".join(f'<option value="{E(v)}">{E(v)}</option>' for v in langs) + '</select></label>')
        if any(not listing_language(l) for l in ls):
            lang_note = '<p class="muted small filter-note">Language is taken from the shop\'s own title. Listings that don\'t name one stay under All languages.</p>'
    country_label = country_filter_label((sid for sid, _ in seen), 'data-filter="country"')
    sort_label = """
      <label class="filter-sort">Sort products<select data-filter="sort">
        <option value="status">Default</option>
        <option value="restocked">Recently restocked</option>
        <option value="shops">Most shops in stock</option>
        <option value="alpha">Alphabetical</option>
        <option value="added">Recently added</option>
      </select></label>""" if sort_products else ""
    return f"""<form class="filters page-filter card-filter" id="filters" role="search" aria-label="Filters" onsubmit="return false">
      {filter_compact_open()}
      <label class="grow">Search<input data-filter="q" type="search" placeholder="Search design or shop…" aria-label="Search design or shop, for example {E(hint.rstrip("…"))}" autocomplete="off"></label>
      <label class="filter-instock"><input type="checkbox" data-filter="instock" value="1"> In stock only</label>{sort_label}
      <details class="filter-more" open>
        <summary>Filters</summary>
        <div class="filter-fields">
          {size_label}
          {lang_label}
          <label>Store<select data-filter="store"><option value="">All stores</option>{store_opts}</select></label>
          {country_label}
          <label>Status<select data-filter="status"><option value="">Any status</option>{status_opts}</select></label>
        </div>
      </details>
      <div class="filter-chips" data-filter="chips" hidden></div>
      <button type="button" class="filter-reset" data-filter="reset">Clear all</button>
      <p class="muted small page-match" role="status" hidden></p>
      {group_toggle_html()}
      {filter_compact_close()}
    </form>
    {lang_note}"""

def group_seo_title(g):
    """Document title: the H1 ("<product> restock tracker") when it fits, so the title keeps the words
    people search for ("restock", and "2027" on the Hobonichi pages). A shorter fallback keeps both."""
    sec = g_sec(g)
    if g.get("seo_title") and title_fits(g["seo_title"]):
        return g["seo_title"]
    if title_fits(g["h1"]):
        return g["h1"]
    if sec == "dotgrid":
        return "Dot grid journal restock tracker"
    return f'Hobonichi {g["short"]} 2027 restock tracker'

def design_family(parent_slug):
    return {
        "hobonichi-weeks-2027": "Weeks",
        "hobonichi-weeks-mega-2027": "Weeks Mega",
        "hobonichi-techo-2027-covers": "cover",
        "hobonichi-techo-2027-hon": "HON",
        "hobonichi-techo-2027-original-a6": "Original A6",
        "hobonichi-techo-2027-cousin-a5": "Cousin",
        DOTGRID_SLUG: "dot grid",
    }.get(parent_slug, "stock")

# Search-title lead for each design family. "{name}" is the design's short name.
DESIGN_TITLE_PATTERNS = {
    "hobonichi-weeks-2027": "Hobonichi Weeks 2027 {name} restock tracker",
    "hobonichi-weeks-mega-2027": "Hobonichi Weeks Mega 2027 {name} restock tracker",
    "hobonichi-techo-2027-covers": "Hobonichi 2027 {name} cover restock tracker",
    "hobonichi-techo-2027-hon": "Hobonichi HON 2027 {name} restock tracker",
    "hobonichi-techo-2027-original-a6": "Hobonichi Techo 2027 {name} restock tracker",
    "hobonichi-techo-2027-cousin-a5": "Hobonichi Cousin 2027 {name} restock tracker",
    DOTGRID_SLUG: "{name} dot grid restock tracker",
}

def design_name_variants(d):
    """(full search name, short search name). Short drops an artist or series prefix
    ("Yumi Kitagishi: White Cat Wallpaper" -> "White Cat Wallpaper") but keeps a leading size."""
    name = d["name"]
    short = name
    if d.get("title_name"):  # owner-picked wording for the search title only; the h1 keeps d["full"]
        name = short = d["title_name"]
    elif ": " in name:  # keep a leading size ("A5 Bow & Tie: …" -> "A5 …") so A5 and A6 pages stay distinct
        head, rest = name.split(": ", 1)
        size = re.match(r"(A\d|B\d)\b", head)
        short = (size.group(1) + " " if size else "") + rest
    return name, short

def design_title_candidates(d):
    """(title, design name) pairs, longest wording first. The first title within TITLE_LIMIT is used."""
    pat = DESIGN_TITLE_PATTERNS.get(d["parent"], "{name} restock tracker")
    name, short = design_name_variants(d)
    pairs = [(pat.format(name=name), name), (pat.format(name=short), short),
             (pat.format(name=name).replace(" restock tracker", " restock"), name),
             (pat.format(name=short).replace(" restock tracker", " restock"), short)]
    if d["parent"] != DOTGRID_SLUG:  # drop the leading "Hobonichi " before giving up the family name
        pairs += [(t.replace("Hobonichi ", "", 1), n) for t, n in pairs[:4]]
        pairs.append((f'{short} 2027 restock', short))
    else:  # drop "dot grid" when the maker and product name already identify the page
        pairs += [(f"{name} restock tracker", name), (f"{name} restock", name),
                  (f"{short} restock tracker", short), (f"{short} restock", short)]
    return pairs

def design_seo_title(d):
    """Search title that keeps "restock" (and "2027" on Hobonichi pages) within TITLE_LIMIT.
    Tries the full design name, then without an artist or brand prefix ("tanakadaisuke: "),
    then without the word "tracker", then the short family wording.
    seo_title is an owner-picked wording that already fits, used when the automatic candidates drop Hobonichi."""
    custom = d.get("seo_title")
    if custom and title_fits(custom):
        return custom
    pairs = design_title_candidates(d)
    for title, _name in pairs:
        if title_fits(title):
            return title
    return min((title for title, _name in pairs), key=len)

def design_search_name(d):
    """The design name inside the search title, so a meta description names the same design."""
    pairs = design_title_candidates(d)
    for title, name in pairs:
        if title_fits(title):
            return name
    return pairs[-1][1]

def design_is_link_only(d):
    """Every shop that lists this design is link-only, so the page makes no stock claim.
    These pages stay up and linked, but are noindex and left out of the sitemap."""
    return not design_listings(d) and bool(link_listings(d["match"]))

# Weeks and Weeks Mega design pages share one description (owner, Dec 15, 2026).
# Other design families keep the older wording below.
WEEKS_DESC_PARENTS = ("hobonichi-weeks-2027", "hobonichi-weeks-mega-2027")

def design_seo_desc(d, shops):
    word = "shop" if shops == 1 else "shops"
    if d["parent"] in WEEKS_DESC_PARENTS:
        # Name Hobonichi and 2027. The design name is the one the search title already uses.
        # The shop count is the same live count the page shows. No extra confirmation sentence.
        product = "Hobonichi Weeks Mega 2027" if d["parent"] == "hobonichi-weeks-mega-2027" else "Hobonichi Weeks 2027"
        name = design_search_name(d)
        designer = d.get("designer") or ""
        by = f" by {designer}" if designer and designer not in name and designer not in product else ""
        text = (f"Is the {product} {name}{by} in stock? Live status at {shops} {word}, "
                "with a link to each shop's listing.")
        if by and len(text) > DESC_LIMIT:
            text = text.replace(by, "", 1)
        return text
    fam = design_family(d["parent"])
    head = f'Is {d["name"]} in stock? Live {fam} status at {shops} {word}'
    # Longest wording first. The first complete sentence pair that fits DESC_LIMIT is used.
    cores = (f"{head}, with a link to each shop's listing.", f"{head}, with a link to each listing.", f"{head}.")
    extras = (" Open the shop's page to confirm before you buy. Stock can change.",
              " Open the shop page to confirm this exact listing now.",
              " Confirm it on the shop's own page.",
              " Confirm before you buy.", "")
    for core in cores:
        for extra in extras:
            if len(core + extra) <= DESC_LIMIT:
                return core + extra
    return cores[-1]

def group_signup(g, buy):
    """Section, product and design trackers use a brand-level label, never a single item.
    The box is the compact bar under the intro."""
    return signup_for(section=g_sec(g), compact=True)


def dotgrid_brand_of(cid):
    """Maker brand id for a dot grid canonical id ("" for an unbranded design)."""
    base = cid.split("|", 1)[0]
    for c in stores["canonical"]:
        if c["id"] == base:
            return c.get("brand") or ""
    return ""

def dotgrid_brand_name(brand):
    """Display name for a dot grid brand: the maker store's bare name, a retailer-only brand's name, or a tidy fallback."""
    for s in DOTGRID_SHOPS:
        if s.get("brand") == brand:
            return bare_shop_name(s["name"])
    if brand in RETAILER_ONLY_DOTGRID_BRANDS:
        return RETAILER_ONLY_DOTGRID_BRANDS[brand]
    if brand in EVERYDAY_BRAND_NAMES:
        return EVERYDAY_BRAND_NAMES[brand]
    if brand in TOMOE_BRAND_NAMES:
        return TOMOE_BRAND_NAMES[brand]
    return brand.replace("-", " ").title() if brand else "Other designs"

def brand_tally(ls):
    """'14 of 19 in stock' for one brand's checked listings, plus preorders when there are any. Link-only rows are never counted.
    Same counting as the Hobonichi tracker's family headers: only in_stock counts as in stock."""
    return listing_tally(ls, _active_brand_tally)


def _active_brand_tally(ls):
    checked = [l for l in ls if l["status"] != "link_only"]
    n = len(checked)
    if not n:
        return "Link only, we don't check stock" if ls else "No listings"
    unk = sum(l["status"] == "unknown" for l in checked)
    if unk == n:
        return f"couldn't check these {n} listings"
    inn = sum(l["status"] == "in_stock" for l in checked)
    pre = sum(l["status"] == "preorder" for l in checked)
    out = f"{inn} of {n - unk} in stock"
    if pre:
        out += f" · {pre} preorder"
    if unk:
        out += f" · {unk} couldn't be checked"
    return out

def brand_dom_id(brand):
    return "brand-" + (re.sub(r"[^a-z0-9]+", "-", brand.lower()).strip("-") or "other")

def brand_accordions_html(buckets, name_of=None):
    """One Hobonichi-style family block (details.fam-block) per brand, all closed on load, plus a row of jump links.
    buckets: [(brand id, [listings], [product section html])]. assets/app.js keeps the counts in step with the filters.
    name_of maps a brand id to the summary label. The default is the maker name used on the notebook trackers."""
    name_of = name_of or dotgrid_brand_name
    pills, blocks = [], []
    for brand, ls, secs in buckets:
        bid, name, tally = brand_dom_id(brand), name_of(brand), brand_tally(ls)
        pills.append(f'<a class="brand-pill" href="#{bid}" data-brand-jump="{bid}"><span class="brand-pill-name">{E(name)}</span>'
                     f'<span class="brand-pill-count" data-brand-count>{E(tally)}</span></a>')
        blocks.append(f'<details class="fam-block brand-accordion" id="{bid}">\n'
                      f'  <summary><span class="fam-name">{E(name)}</span><span class="fam-meta" data-brand-count>{E(tally)}</span></summary>\n'
                      f'  <div class="fam-products">{"".join(secs)}</div>\n</details>')
    nav = f'<nav class="brand-jump" aria-label="Browse by brand"><span class="brand-jump-label">Brands</span>{"".join(pills)}</nav>'
    return nav + "".join(blocks)

def build_group(g, oe=None):
    ls = group_listings(g)
    canon = {c["id"]: c["label"] for c in stores["canonical"]}
    shops = len({l["store_id"] for l in ls})
    buy = [l for l in ls if l["status"] in BUYABLE]
    link_sections = {}
    for l in link_listings(g["match"]):
        link_sections.setdefault(listing_group_id(l), []).append(l)
    sections = {}
    for l in ls:
        sections.setdefault(listing_group_id(l), []).append(l)
    present = set(sections) | set(link_sections)  # link-only-only products (Notebook Therapy) still get a tracker section
    known = [c["id"] for c in stores["canonical"] if c["id"] in present]
    extra = [k for k in present if k not in known and k != ""]
    order = known + extra + ([""] if "" in present else [])
    ext = g_sec(g) != "hobonichi"  # non-Hobonichi sections carry their own tracker table on the page
    tracker_hub = ext and not g.get("parent")
    per_shop = g.get("per_shop")  # dot grid: every product sits in one maker's store, so the page goes shop by shop
    if g["slug"] == EVERYDAY_SLUG:
        order.sort(key=lambda cid: brand_group_key(cid, EVERYDAY_BRAND_ORDER))
    elif g["slug"] == TOMOE_SLUG:
        order.sort(key=lambda cid: brand_group_key(cid, TOMOE_BRAND_ORDER))
    elif g_sec(g) == "dotgrid":
        order.sort(key=dotgrid_group_key)
    elif per_shop:  # shops in stores.json order (Archer and Olive first)
        rank = {s["id"]: i for i, s in enumerate(stores["stores"])}
        order.sort(key=lambda cid: min(rank[l["store_id"]] for l in (sections.get(cid) or link_sections.get(cid) or [{"store_id": next(iter(rank))}])))
    folds_html = fold_blocks_html(g, order, sections, link_sections, ls) if g.get("folds") else ""
    if folds_html:
        order = []  # the category blocks hold every product, so the per-product loop below adds nothing
    parts = []
    seen_shop = set()
    brand_mode = g["slug"] in BRAND_PAGE_ORDER  # one collapsible block per brand (dot grid, everyday notebooks)
    brand_secs = {}
    for cid in order:
        sl = sections.get(cid, [])
        lk = link_sections.get(cid, [])
        listed = sl + lk
        if cid in canon:
            name = canon[cid]
        elif "|" in cid:
            name = cid.split("|", 1)[1]
        else:
            name = "Other designs and editions" if len(order) > 1 else "Listings"
        sold_html = sold_everywhere_html(sl)
        tracker = ("" if ext else
                   f' · <a href="{HOBO_TRACKER}?product={E(cid)}#tracker">Filter in the tracker</a>') if cid else ""
        dp = design_page_for(listed)
        dp_link = f' · <a href="{dp}">{"Design page" if cid else "Design pages"}: {E(", ".join(d["name"] for d in DESIGNS if any(d["match"](l) for l in listed)))}</a>' if dp else ""
        if dp and not cid:  # "Other designs" card can hold several designed pages: link each
            dp_link = " · Design pages: " + ", ".join(f'<a href="{design_fname(d)}">{E(d["name"])}</a>' for d in DESIGNS if any(d["match"](l) for l in listed))
        mpl = None if dp else merged_parent_link(listed, here=g["slug"])
        if mpl:  # merged design (Nov 27, 2026): point at the page it folded into
            dp_link = f' · <a href="{mpl[0]}">{E(mpl[1])}</a>'
        md, md_to = merged_design_for(listed) if cid else (None, None)
        merged_note = (f'<p class="muted small">{E(design_about(md))}</p>'
                       if md and md_to == g["slug"] and not dp else "")
        sid = (listed[0]["store_id"] if listed else "")
        hx = "h3" if per_shop else "h2"  # shop-by-shop pages: shop is the h2, its products are h3
        if per_shop and sid and sid not in seen_shop:
            seen_shop.add(sid)
            st = next(x for x in stores["stores"] if x["id"] == sid)
            sls = [l for l in ls if l["store_id"] == sid]
            feat = ' <span class="badge featured">Featured</span>' if not parts and g.get("featured") else ""
            parts.append(f"""<h2 class="shop-head" id="shop-{E(sid)}"><span><a href="{E(st['url'])}" rel="noopener" target="_blank">{E(st['name'])}</a>{region_tag(sid)}</span>{feat}
  <span class="muted small">{E(count_line(sls).capitalize())}</span></h2>""")
        meta = (f"{E(count_line(sl, g.get('unit', 'listings')).capitalize())} · {checked_line(sl)}"
                if sl else "Link only, we don't check stock")
        compact_rows = g["slug"] == EVERYDAY_SLUG
        if brand_mode:
            # Brand accordions (owner t3040u/t3041u): each product is a Hobonichi-style compare block inside its brand's family block.
            br = dotgrid_brand_of(cid)
            bs = brand_secs.setdefault(br, ([], []))
            bs[0].extend(sl)
            bs[0].extend(link_sections.get(cid, []))
            cid_id = E(re.sub(r'[^A-Za-z0-9]+', '-', cid).strip('-') or 'other')
            page_slug = EVERYDAY_BRAND_PAGE.get(br) if g["slug"] == EVERYDAY_SLUG else None
            badge = restock_badge_for_listings(sl)
            alert = item_alert_button(cid if cid in CANON_IDS else "")
            if page_slug:
                # Keep the product searchable on the hub; the full shop table lives on the brand page.
                bs[1].append(everyday_hub_brand_card(sl, cid, name, meta, g, page_slug))
            else:
                bs[1].append(f"""<section class="compare group-sec" id="{cid_id}"{listings_attr(sl + link_sections.get(cid, []))}{sort_attrs(sl + link_sections.get(cid, []), name)}>
  <header class="compare-head"><h3>{E(name)}</h3>{badge}{alert}<p class="compare-tally">{meta}</p></header>
  {sold_html}
  {collapsed_status_table(sl, link_sections.get(cid, []), compact=compact_rows, hint=(g.get('open_hint', "Open a shop's name to go straight to its listing") + tracker + dp_link))}
  {link_note(link_sections.get(cid, []))}
  {merged_note}
</section>""")
            continue
        badge = restock_badge_for_listings(sl)
        alert = item_alert_button(cid if cid in CANON_IDS else "")
        alert_html = f'<p class="item-alert-cta">{alert}</p>' if alert else ""
        parts.append(f"""<details class="card group-fold">
  <summary><{hx} class="fam-name">{E(name)}</{hx}>{badge}<span class="fam-meta">{meta}</span></summary>
  <section class="group-sec" id="{E(re.sub(r'[^A-Za-z0-9]+', '-', cid).strip('-') or 'other')}"{listings_attr(sl + link_sections.get(cid, []))}{sort_attrs(sl + link_sections.get(cid, []), name)}>
  {alert_html}
  {sold_html}
  {collapsed_status_table(sl, link_sections.get(cid, []), hint=(g.get('open_hint', "Open a shop's name to go straight to its listing") + tracker + dp_link))}
  {link_note(link_sections.get(cid, []))}
  {merged_note}
  {"" if any("region-legend" in x for x in parts) else region_legend(l["store_id"] for l in ls)}
</section></details>""")
    if brand_mode:
        brand_order = BRAND_PAGE_ORDER[g["slug"]]
        buckets = [(br, v[0], v[1]) for br, v in sorted(brand_secs.items(), key=lambda kv: (brand_order.index(kv[0]) if kv[0] in brand_order else len(brand_order), kv[0]))]
        if g["slug"] == EVERYDAY_SLUG:
            buckets = everyday_hub_brand_links(buckets)
        parts = [brand_accordions_html(buckets), region_legend(l["store_id"] for l in ls)]
    urls = {l["url"] for l in ls}
    rs = sorted([c for c in changes if c["url"] in urls and is_restock_event(c)],
                key=lambda c: c["at"], reverse=True)[:10]
    if rs:
        restock_html = f'<p class="muted small">{RESTOCK_NOW_NOTE}</p>' + restock_feed(rs, feed_id=g["slug"] + "-restocks")
    else:
        start = tracking_start(ls)
        restock_html = f'''<div class="empty"><p><strong>No restocks spotted yet.</strong> Tracking started {time_tag(start)}.
  A restock shows up here the moment a sold-out listing flips back to in stock or preorder between two checks.</p></div>'''
    others = "".join(f'<li><a href="{x["slug"]}/">{E(x["short"])}</a></li>' for x in GROUPS if x is not g and (g_sec(x) != "hobonichi") == ext)
    if not ext:
        others += explore_items()
    if ext:
        others = f'<li><a href="{HOBO_TRACKER}">Hobonichi tracker</a></li>' + others
        others += f'<li><a href="#tracker">Every {E(SECTIONS[g_sec(g)]["one"])} listing we track (this page)</a></li>'
        # Shop headings keep their anchors. The jump row repeated them.
        shop_nav = ""
        dg_tracker = ""  # per-product tables are the one view; the old grouped table repeated every listing
    else:
        others += f'<li><a href="{HOBO_TRACKER}#tracker">Hobonichi tracker (every listing)</a></li>'
        shop_nav = dg_tracker = ""
    card_filter = list_filter(ls + link_listings(g["match"]), g.get("search_hint") or "Shop or design",
                              require_two_languages=(g.get("section") == "everyday"), sort_products=len(present) > 1)
    ds = designs_of(g["slug"])
    links = "".join(f'<li><a href="{design_fname(d)}">{E(d["name"])}</a></li>' for d in ds)
    design_nav = (f'<details class="design-fold"><summary>Design pages ({len(ds)})</summary>'
                  f'<ul class="link-list">{links}</ul></details>') if ds else ""
    xmas = christmas_order_line() if g["slug"] in ("hobonichi-weeks-2027", "hobonichi-weeks-mega-2027") else ""
    extra_faq = everyday_stock_faq() if g["slug"] == EVERYDAY_SLUG else ()
    faq_html, faq_ld = tracker_good_to_know(g.get("guide_q", HOBO_NOTE_Q), g.get("guide", HOBO_NOTE), extra_faq)
    body = f"""
<div class="product-page">
{crumbs(*hub_trail(g), (g["slug"] + "/", g["short"]))}
<section class="hero{' hero-compact' if not ext or g.get('parent') else ''}">
  {eyebrow(g.get('eyebrow', 'Hobonichi Techo 2027'), nshops(shops), f"{N_STORES} across all trackers", f"checked {CHECK_FREQ}") if ext and not g.get("parent") else eyebrow(g.get('eyebrow', 'Hobonichi Techo 2027'), nshops(shops), f"checked {CHECK_FREQ}")}
  <h1>{E(g['h1'])}</h1>
  {stock_answer_html(ls, stock.get("run_finished"))}
  {LISTINGS_JUMP if tracker_hub else ''}
  <p class="lede">{E(g['intro'])}</p>
  {g["after_lede"]() if g.get("after_lede") else ""}
  {xmas}
  {group_signup(g, buy)}
  {hero_facts(ls)}
  {unchecked_detail(ls)}
  {also_tracked(g["slug"] + "/") if ext and not g.get("parent") else ""}
  {availability_details(g["slug"] + "/", ls) if tracker_hub else ""}
</section>
<div class="layout solo">
  <div class="main-col">
    <section class="card"><h2>Recent restocks</h2>{restock_html}</section>
    {tracker_extra(print_drop_compact()) if tracker_hub else print_drop_compact(print_drop_weekly_line() if g["slug"] == "hobonichi-weeks-2027" else "")}
    <div id="tracker"{' class="card-filtered"' if ext else ''}>
    {listings_heading(_SEARCH_SECTION_KEY[g_sec(g)]) if tracker_hub else ''}
    {shop_nav}{card_filter or group_toggle_html()}{design_nav}{folds_html}{''.join(parts)}
    <p class="muted small card-empty" hidden>Nothing on this page matches those filters.</p>
    </div>
    {dg_tracker}{lines_grid_card() if g.get("slug") == "hobonichi-weeks-2027" else ""}
    {faq_html}{("\n    " + field_notes_collector_resources()) if g["slug"] == FIELDNOTES_SLUG else ""}
    <section class="card"><p class="eyebrow">More restock pages</p><ul class="link-list">{others}</ul></section>
    {"" if ext else guides_block()}
  </div>
</div>
</div>"""
    fname = g["slug"] + "/"
    # Weeks repeats every listing name and URL in the tables. A second ItemList of the same pairs
    # was most of the page's embedded JSON. Other family pages keep the list.
    ld = [crumbs_ld(*hub_trail(g), (fname, g["short"]))]
    if g["slug"] in (DOTGRID_SLUG, EVERYDAY_SLUG, FIELDNOTES_SLUG, TOMOE_SLUG):
        ld.insert(0, tracker_page_ld(g["h1"], fname, group_lastmod(g)))
    if g["slug"] != "hobonichi-weeks-2027":
        if g["slug"] == EVERYDAY_SLUG:
            # Everyday notebooks lists 1,400+ SKUs. A product-level ItemList keeps crawlable names
            # without repeating every shop URL that the tables already hold.
            products = []
            seen = set()
            for l in sorted(ls, key=lambda l: (l.get("canonical") or "~", l["store"])):
                key = l.get("canonical") or l["url"]
                if key in seen:
                    continue
                seen.add(key)
                products.append(l)
            ld.append({"@context": "https://schema.org", "@type": "ItemList", "name": g["h1"] + ": listings we track",
                       "numberOfItems": len(products), "itemListElement": [
                           {"@type": "ListItem", "position": i + 1, "name": l.get("label") or l.get("title") or "",
                            "url": url_for(fname) + "#" + re.sub(r"[^A-Za-z0-9]+", "-", l.get("canonical") or "other").strip("-")}
                           for i, l in enumerate(products)]})
        else:
            ld.append(listing_item_list(
                g["h1"] + ": listings we track",
                sorted(ls, key=lambda l: (l.get("canonical") or "~", l["store"]))))
    ld.append(faq_ld)
    title = group_seo_title(g)
    return fname, page(fname, title, g["desc"].format(shops=shops, nshops=nshops(shops)), body, ld=tuple(ld),
                       og_image=g.get("og_image", OG_IMAGE), og_alt=g.get("og_alt", OG_ALT))

def group_lastmod(g):
    ls = group_listings(g)
    return latest(*[l.get("status_since") for l in ls], *[l.get("first_seen") for l in ls], CONTENT_LASTMOD)

def everyday_hub_brand_card(sl, cid, name, meta, g, page_slug):
    """Hub card for a brand that has its own page: product stays searchable, shop table lives on the brand page."""
    store_ids = " ".join(sorted({l["store_id"] for l in sl}))
    statuses = " ".join(sorted({l["status"] for l in sl}))
    countries = " ".join(sorted({REGION.get(l["store_id"], "") for l in sl if REGION.get(l["store_id"])}))
    sizes = " ".join(sorted({listing_size(l) for l in sl if listing_size(l)}))
    langs = " ".join(sorted({listing_language(l) for l in sl if listing_language(l)}))
    instock = sum(1 for l in sl if l["status"] == "in_stock")
    shop_list = E(names_and(names_by_shop(sl)))
    cid_id = E(re.sub(r'[^A-Za-z0-9]+', '-', cid).strip('-') or 'other')
    badge = restock_badge_for_listings(sl)
    alert = item_alert_button(cid if cid in CANON_IDS else "")
    return f"""<section class="compare group-sec" id="{cid_id}" data-stores="{E(store_ids)}" data-status="{E(statuses)}" data-country="{E(countries)}" data-size="{E(sizes)}" data-lang="{E(langs)}" data-listings="{len(sl)}"{listings_attr(sl)}{sort_attrs(sl, name)}>
  <header class="compare-head"><h3>{E(name)}</h3>{badge}{alert}<p class="compare-tally">{meta}</p></header>
  {sold_everywhere_html(sl)}
  <p class="muted small shop-names">{E(count_line(sl, g.get('unit', 'listings')).capitalize())} at <span data-shop-names>{shop_list}</span>. <a href="/{EVERYDAY_SLUG}/{page_slug}/#{cid_id}">See every shop listing</a>.</p>
</section>"""

def everyday_hub_brand_links(buckets):
    """Put a live brand-page link at the top of each everyday accordion that has a dedicated page."""
    out = []
    for br, ls, secs in buckets:
        slug = EVERYDAY_BRAND_PAGE.get(br)
        if slug:
            name = EVERYDAY_BRAND_NAMES.get(br, br)
            link = (f'<p class="small brand-page-link"><a href="/{EVERYDAY_SLUG}/{slug}/">{E(name)} restock tracker</a>'
                    f' · {E(brand_tally(ls))}</p>')
            secs = [link] + list(secs)
        out.append((br, ls, secs))
    return out

def brand_listings_lastmod(ls):
    return latest(*[l.get("status_since") for l in ls], *[l.get("first_seen") for l in ls], CONTENT_LASTMOD)

def brand_sibling_html(pages, current_slug, hub_path, hub_label, live_slugs=None):
    # live_slugs (Dec 21, 2026): only link brand pages that were built, so a brand with no tracked inks is never linked.
    links = [f'<a href="/{hub_path}{slug}/">{E(name)}</a>' for _bid, slug, name in pages
             if slug != current_slug and (live_slugs is None or slug in live_slugs)]
    if not links:
        return ""
    return f'<p class="small">Other brands: {" · ".join(links)} · <a href="/{hub_path}">{E(hub_label)}</a></p>'

def everyday_brand_product_names(ls):
    canon = {c["id"]: c["label"] for c in stores["canonical"]}
    names, seen = [], set()
    for l in ls:
        cid = l.get("canonical") or ""
        if cid and cid not in seen:
            seen.add(cid)
            names.append(canon.get(cid, cid))
    return names

def everyday_brand_lede(brand, ls):
    name = EVERYDAY_BRAND_NAMES[brand]
    shops = nshops(len({l["store_id"] for l in ls}))
    products = everyday_brand_product_names(ls)
    shown = names_and(products[:8]) if products else name
    extra = ""
    if len(products) > 8:
        more = len(products) - 8
        extra = f", plus {more} more tracked product" + ("" if more == 1 else "s")
    if brand == "leuchtturm1917":
        return (f"Ruled, squared and blank Leuchtturm1917 listings from the everyday notebooks tracker, shop by shop. "
                f'Dot grid editions stay on the <a href="/{DOTGRID_SLUG}/">dot grid journal restock tracker</a>.')
    return (f"{name} listings from the everyday notebooks tracker, shop by shop, at {shops}. "
            f"Tracked products include {shown}{extra}.")

def everyday_brand_desc(brand, ls):
    name = EVERYDAY_BRAND_NAMES[brand]
    shops = nshops(len({l["store_id"] for l in ls}))
    inn = sum(1 for l in ls if l["status"] == "in_stock")
    return (f"Are {name} everyday notebooks in stock? Live status for {inn} of {len(ls)} listings "
            f"at {shops}, checked about every 30 minutes.")

def build_everyday_brand(brand):
    """Full everyday listings for one brand, linked from the hub accordion so the hub HTML stays smaller."""
    g = next(x for x in GROUPS if x["slug"] == EVERYDAY_SLUG)
    slug = EVERYDAY_BRAND_PAGE[brand]
    name = EVERYDAY_BRAND_NAMES[brand]
    fname = EVERYDAY_SLUG + "/" + slug + "/"
    ls = [l for l in group_listings(g) if dotgrid_brand_of(l.get("canonical") or "") == brand]
    link_ls = [l for l in link_listings(g["match"]) if dotgrid_brand_of(l.get("canonical") or "") == brand]
    sections = {}
    for l in ls:
        sections.setdefault(listing_group_id(l), []).append(l)
    link_sections = {}
    for l in link_ls:
        link_sections.setdefault(listing_group_id(l), []).append(l)
    canon = {c["id"]: c["label"] for c in stores["canonical"]}
    blocks = []
    for cid in sorted(sections, key=lambda c: brand_group_key(c, EVERYDAY_BRAND_ORDER)):
        sl = sections[cid]
        label = canon.get(cid, cid or "Listings")
        meta = f"{E(count_line(sl, g.get('unit', 'listings')).capitalize())} · {checked_line(sl)}"
        cid_id = E(re.sub(r'[^A-Za-z0-9]+', '-', cid).strip('-') or 'other')
        badge = restock_badge_for_listings(sl)
        blocks.append(f"""<section class="compare group-sec" id="{cid_id}"{listings_attr(sl + link_sections.get(cid, []))}{sort_attrs(sl + link_sections.get(cid, []), label)}>
  <header class="compare-head"><h2>{E(label)}</h2>{badge}<p class="compare-tally">{meta}</p></header>
  {sold_everywhere_html(sl)}
  {collapsed_status_table(sl, link_sections.get(cid, []), compact=True)}
  {link_note(link_sections.get(cid, []))}
</section>""")
    lede = everyday_brand_lede(brand, ls)
    lede_html = lede if "<a " in lede else E(lede)
    body = f"""
<div class="product-page">
{crumbs((EVERYDAY_SLUG + "/", "Everyday notebooks"), (fname, name))}
<section class="hero hero-compact">
  {eyebrow("Everyday notebooks", nshops(len({l['store_id'] for l in ls})), f"checked {CHECK_FREQ}")}
  <h1>{E(name)} everyday notebooks</h1>
  {stock_answer_html(ls, stock.get("run_finished"))}
  <p class="lede">{lede_html}</p>
  {signup_for(section="everyday", compact=True)}
  <p class="small"><a href="/{EVERYDAY_SLUG}/">Back to everyday notebooks</a></p>
  {brand_sibling_html(EVERYDAY_BRAND_PAGES, slug, EVERYDAY_SLUG + "/", "Everyday notebooks")}
</section>
<div class="layout solo"><div class="main-col">
  <div id="tracker" class="card-filtered">
  {list_filter(ls + link_ls, "Shop or notebook", sort_products=len(blocks) > 1) or group_toggle_html()}
  {''.join(blocks)}
  <p class="muted small card-empty" hidden>Nothing on this page matches those filters.</p>
  </div>
</div></div>
</div>"""
    items = listing_item_list(
        f"{name} everyday notebooks: listings we track",
        sorted(ls, key=lambda l: (l.get("canonical") or "~", l["store"])))
    title = f"{name} everyday notebooks restock tracker"
    desc = ("Are Leuchtturm1917 ruled, squared and blank notebooks in stock? Live status shop by shop."
            if brand == "leuchtturm1917" else everyday_brand_desc(brand, ls))
    return fname, page(fname, title, desc, body,
                       ld=(tracker_page_ld(f"{name} everyday notebooks", fname, brand_listings_lastmod(ls)),
                           crumbs_ld((EVERYDAY_SLUG + "/", "Everyday notebooks"), (fname, name)), items))

def build_everyday_leuchtturm():
    """Full Leuchtturm1917 everyday listings, linked from the hub accordion so the hub HTML stays smaller."""
    return build_everyday_brand("leuchtturm1917")

def build_everyday_brand_pages():
    return [build_everyday_brand(bid) for bid, _slug, _name in EVERYDAY_BRAND_PAGES]

# FIX-09: one indexable page per high-demand design, nested under its book-type restock page
# (e.g. /hobonichi-weeks-2027/midnight-blue/). Same template pieces and SEO pattern as the restock pages.
# Picked from data/stock.json on 2026-11-04; "why" records the reason each design got a page.
DESIGNS = [
    dict(parent="hobonichi-weeks-2027", slug="midnight-blue", name="Midnight Blue", full="Hobonichi Weeks 2027 Midnight Blue",
         match=lambda p: p.get("canonical") == "weeks-midnight-blue",
         why="Most widely stocked Weeks design: 8 shops, with a mix of in stock, sold out and not yet on sale."),
    dict(parent="hobonichi-weeks-mega-2027", slug="midnight-blue", name="Midnight Blue", full="Hobonichi Weeks Mega 2027 Midnight Blue",
         match=lambda p: p.get("canonical") == "weeks-mega-midnight-blue",
         why="8 shops and half of them sold out: the Weeks Mega design people chase most."),
    dict(parent="hobonichi-weeks-2027", slug="canaria-yellow", name="Canaria Yellow", full="Hobonichi Weeks 2027 Canaria Yellow",
         match=lambda p: p.get("canonical") == "weeks-canaria-yellow",
         why="7 shops, 2 already sold out."),
    dict(parent="hobonichi-weeks-2027", slug="white-cat-wallpaper", name="Yumi Kitagishi: White Cat Wallpaper", full="Hobonichi Weeks 2027 White Cat Wallpaper",
         match=lambda p: p.get("canonical") == "weeks-white-cat",
         why="7 shops, 1 sold out; artist collaboration designs sell out fast."),
    dict(parent="hobonichi-weeks-2027", slug="moomin-at-the-table", name="Moomin: At the Table", full="Hobonichi Weeks 2027 Moomin: At the Table",
         match=lambda p: p.get("canonical") == "weeks-moomin-table",
         why="6 shops; Moomin designs are among the most searched Hobonichi collaborations."),
    dict(parent="hobonichi-weeks-2027", slug="starlight", name="tanakadaisuke: Starlight", full="Hobonichi Weeks 2027 tanakadaisuke: Starlight",
         match=lambda p: p.get("canonical") == "weeks-starlight",
         seo_title="Hobonichi Weeks 2027 Starlight restock tracker",
         why="2027 Weeks hardcover book, January start, Monday start. The official listing includes English and Japanese. The other matched shops sell the English book."),
    # Dec 7, 2026 (owner card t2727s12159, "Yes, build preview pages for both"): the two most-restocked items without a page.
    dict(parent="hobonichi-weeks-2027", slug="moomin-a-day-in-the-life-of-snufkin", name="Moomin: A Day in the Life of Snufkin", full="Hobonichi Weeks 2027 Moomin: A Day in the Life of Snufkin",
         match=lambda p: p.get("canonical") == "weeks-moomin-snufkin", restock_log=True,
         # Owner card t2728s12171 (Dec 7, 2026): keep "Moomin" in the title. The full name runs past TITLE_LIMIT.
         title_name="Moomin Snufkin",
         why="Most restocks of any item in changes.json (17 by Dec 7, 2026): 16 at the Hobonichi Online Store and 1 at Dromgoole's."),
    dict(parent="hobonichi-weeks-mega-2027", slug="poppy-red", name="Colors: Poppy Red", full="Hobonichi Weeks Mega 2027 Colors: Poppy Red",
         match=lambda p: p.get("canonical") == "weeks-mega-poppy-red", restock_log=True,
         why="5th most restocks in changes.json (7 by Dec 7, 2026): 6 at the Hobonichi Online Store and 1 at Yoseka."),
    dict(parent="hobonichi-weeks-mega-2027", slug="candy-dream", name="Bow & Tie: Candy Dream", full="Hobonichi Weeks Mega 2027 Bow & Tie: Candy Dream",
         match=lambda p: p.get("canonical") == "weeks-mega-candy-dream",
         seo_title="Hobonichi Weeks Mega 2027 Candy Dream restock",
         why="5 shops, including one not yet on sale."),
    dict(parent="hobonichi-weeks-2027", slug="sea-glass", name="Sea Glass", full="Hobonichi Weeks 2027 Sea Glass",
         match=lambda p: p.get("canonical") == "weeks-sea-glass",
         why="Colors Sea Glass, the regular 2027 Weeks hardcover. The official listing includes English and Japanese. The other shops sell the English book."),
    dict(parent="hobonichi-weeks-2027", slug="v-and-a", name="V&A series", full="Hobonichi Weeks 2027 V&A series",
         match=lambda p: p.get("canonical") in ("weeks-va-welcome", "weeks-va-leicester"),
         why="Welcome to the V&A and Leicester stay on one family page. They are separate regular 2027 Weeks books, not one mixed product."),
    # --- Round 3: one page per tracked planner or journal design. Facts come from the shops' own listing titles in data/stock.json.
    dict(parent="hobonichi-techo-2027-original-a6", slug="one-piece-edition", name="One Piece Edition", full="Hobonichi Techo 2027 One Piece Edition",
         match=lambda p: p.get("canonical") == "original-a6-jp-one-piece" or (p["type"] == "Book" and "one piece edition" in p["label"].lower())),
    dict(parent="hobonichi-weeks-2027", slug="pink-sapphire", name="Pink Sapphire", full="Hobonichi Weeks 2027 Pink Sapphire",
         match=lambda p: p.get("canonical") == "weeks-pink-sapphire",
         why="Colors Pink Sapphire, the regular 2027 Weeks hardcover. The official listing includes English and Japanese. The other shops sell the English book."),
    dict(parent="hobonichi-weeks-2027", slug="paper-series-jade", name="Paper Series: Frosty Jade", full="Hobonichi Weeks 2027 Paper Series Frosty Jade",
         match=lambda p: p.get("canonical") == "weeks-paper-frosty-jade" or p.get("url") == "https://omoionline.com/products/hobonichi-techo-2027-weeks-paper-series-planner-jade",
         seo_title="Hobonichi Weeks 2027 Frosty Jade restock",
         why="Hobonichi's English name is Frosty Jade. The removed Omoi listing said Jade. Same Paper Series Weeks book, not a cover."),
    dict(parent="hobonichi-weeks-2027", slug="shirt-fabric-graph-plaid", name="Shirt Fabric: Graph Plaid", full="Hobonichi Weeks 2027 Shirt Fabric Graph Plaid",
         match=lambda p: p.get("canonical") == "weeks-shirt-graph-plaid" or p.get("url") == "https://omoionline.com/products/hobonichi-techo-2027-weeks-shirt-fabric-planner-graph-plaid",
         seo_title="Hobonichi Weeks 2027 Graph Plaid restock",
         why="Regular 2027 Weeks hardcover. Not the Weeks cover and not Brownie Plaid."),
    dict(parent="hobonichi-weeks-2027", slug="floral-remedy", name="Liberty Fabrics: Floral Remedy", full="Hobonichi Weeks 2027 Liberty Fabrics Floral Remedy",
         match=lambda p: p.get("canonical") == "weeks-floral-remedy",
         why="Regular 2027 Weeks hardcover, January start. Official listing includes English and Japanese. Retailer rows here are the English book. Not a Weeks cover."),
    dict(parent="hobonichi-weeks-2027", slug="once-in-spring", name="Akiko Miyakoshi: Once, in Spring", full="Hobonichi Weeks 2027 Akiko Miyakoshi Once, in Spring",
         match=lambda p: p.get("canonical") == "weeks-once-in-spring", designer="Akiko Miyakoshi",
         why="Regular 2027 Weeks hardcover book, January start, Monday start. The official listing includes English and Japanese. The other matched shops sell the English book."),
    dict(parent="hobonichi-weeks-2027", slug="meteor-shower-in-the-light-blue-forest", name="Meteor Shower in the Light Blue Forest", full="Hobonichi Weeks 2027 Hiroko Kubota Meteor Shower in the Light Blue Forest",
         match=lambda p: p.get("canonical") == "weeks-meteor-shower", designer="Hiroko Kubota",
         # The official name plus the brand suffix runs past 70 characters. Keep Hobonichi, Weeks, 2027 and restock.
         seo_title="Hobonichi Weeks 2027 Meteor Shower restock",
         why="Regular 2027 Weeks hardcover book, January start, Monday start. The official listing includes English and Japanese. The other matched shops sell the English book."),
    dict(parent="hobonichi-weeks-2027", slug="nothing-to-hide-yellow", name="beautiful people: Nothing to Hide (Yellow)", full="Hobonichi Weeks 2027 cover beautiful people Nothing to Hide (Yellow)",
         match=lambda p: p.get("canonical") == "weeks-beautiful-people-yellow",
         seo_title="Hobonichi 2027 Nothing to Hide Yellow restock",
         why="A cover for the Weeks book, not the Weeks book itself and not a Weeks Mega."),
    dict(parent="hobonichi-techo-2027-hon", slug="a5-slash-navy", name="A5 Slash (Navy)", full="Hobonichi HON 2027 A5 Slash (Navy)",
         match=lambda p: p.get("canonical") == "hon-a5-slash-navy" or p.get("url") == "https://omoionline.com/products/hobonichi-techo-2027-hon-a5-slash-planner-navy"),
    dict(parent="hobonichi-techo-2027-hon", slug="a6-slash-navy", name="A6 Slash (Navy)", full="Hobonichi HON 2027 A6 Slash (Navy)",
         match=lambda p: p.get("canonical") == "hon-a6-slash-navy" or p.get("url") == "https://omoionline.com/products/hobonichi-techo-2027-hon-a6-slash-planner-navy"),
    dict(parent="hobonichi-techo-2027-hon", slug="a5-sheep-sheep-sheep", name="A5 Bow & Tie: Sheep Sheep Sheep", full="Hobonichi HON 2027 A5 Bow & Tie: Sheep Sheep Sheep",
         match=lambda p: p.get("canonical") == "hon-a5-sheep",
         why="2027 HON book, daily pages, January start, Monday start. The official listing includes English and Japanese. Retailer rows here are the English book, except as noted."),
    dict(parent="hobonichi-techo-2027-hon", slug="a6-sheep-sheep-sheep", name="A6 Bow & Tie: Sheep Sheep Sheep", full="Hobonichi HON 2027 A6 Bow & Tie: Sheep Sheep Sheep",
         match=lambda p: p.get("canonical") == "hon-a6-sheep",
         why="2027 HON book, daily pages, January start, Monday start. The official listing includes English and Japanese. Pen Boutique has a separate Japanese-book listing."),
    dict(parent="hobonichi-weeks-2027", slug="bow-tie-sheep-sheep-sheep", name="Bow & Tie: Sheep Sheep Sheep", full="Hobonichi Weeks 2027 Bow & Tie: Sheep Sheep Sheep",
         match=lambda p: p.get("canonical") == "weeks-sheep",
         seo_title="Hobonichi Weeks 2027 Sheep Sheep Sheep restock",
         why="2027 Weeks hardcover book in the Bow & Tie series, January start, Monday start. The official listing includes English and Japanese. The other matched shops sell the English book."),
    dict(parent="hobonichi-weeks-mega-2027", slug="bow-tie-sheep-sheep-sheep", name="Bow & Tie: Sheep Sheep Sheep", full="Hobonichi Weeks Mega 2027 Bow & Tie: Sheep Sheep Sheep",
         match=lambda p: p.get("canonical") == "weeks-mega-sheep",
         why="2027 Weeks Mega hardcover book in the Bow & Tie series, with extra grid pages. The official listing includes English and Japanese. The other matched shops sell the English book."),
    dict(parent="hobonichi-weeks-2027", slug="leather-forest-green", name="Leather: Forest Green", full="Hobonichi Weeks 2027 Leather: Forest Green",
         match=lambda p: p.get("canonical") == "weeks-leather-forest",
         why="2027 Weeks hardcover book in the Leather series, cow hide in Forest Green, January start, Monday start. The official listing includes English and Japanese. The other matched shops sell the English book."),
    dict(parent="hobonichi-techo-2027-covers", slug="moomin-my-yard", name="Moomin: My Yard", full="Hobonichi Techo 2027 A6 cover Moomin: My Yard",
         match=lambda p: p.get("canonical") == "cover-a6-moomin"),
    dict(parent="hobonichi-techo-2027-covers", slug="white-cat-house", name="Yumi Kitagishi: White Cat House", full="Hobonichi Techo 2027 A6 cover White Cat House",
         match=lambda p: p.get("canonical") == "cover-a6-white-cat-house"),
    dict(parent="hobonichi-techo-2027-covers", slug="nothing-to-hide-green", name="beautiful people: Nothing to Hide (Green)", full="Hobonichi Techo 2027 A6 cover beautiful people Nothing to Hide (Green)",
         match=lambda p: p.get("canonical") == "cover-a6-beautiful-people-green"),
    dict(parent="hobonichi-techo-2027-covers", slug="nothing-to-hide-pink", name="beautiful people: Nothing to Hide (Pink)", full="Hobonichi Techo 2027 A5 cover beautiful people Nothing to Hide (Pink)",
         match=lambda p: p.get("canonical") == "cover-a5-beautiful-people-pink"),
    dict(parent="hobonichi-techo-2027-covers", slug="akiko-miyakoshi-airport-a6", name="Akiko Miyakoshi: An Airport at Night (A6)", full="Hobonichi Techo 2027 A6 cover Akiko Miyakoshi: An Airport at Night",
         match=lambda p: p.get("canonical") == "cover-a6-akiko-miyakoshi-airport",
         seo_title="Hobonichi 2027 Airport at Night A6 cover restock"),
    dict(parent="hobonichi-techo-2027-covers", slug="va-strawberry-thief-a6", name="V&A Series: Strawberry Thief", full="Hobonichi Techo 2027 A6 cover V&A Series: Strawberry Thief",
         match=lambda p: p.get("canonical") == "cover-a6-va-strawberry-thief",
         seo_title="Hobonichi 2027 Strawberry Thief cover restock"),
    dict(parent="hobonichi-techo-2027-covers", slug="puppet-sunsun-wa-a6", name="PUPPET SUNSUN: Wa!", full="Hobonichi Techo 2027 A6 cover PUPPET SUNSUN: Wa!",
         match=lambda p: p.get("canonical") == "cover-a6-puppet-sunsun-wa"),
    dict(parent="hobonichi-techo-2027-covers", slug="yoshie-watanabe-petit-bloom-a6", name="Yoshie Watanabe: Petit Bloom", full="Hobonichi Techo 2027 A6 cover Yoshie Watanabe: Petit Bloom",
         match=lambda p: p.get("canonical") == "cover-a6-yoshie-watanabe-petit-bloom",
         seo_title="Hobonichi 2027 Petit Bloom A6 cover restock"),
    dict(parent="hobonichi-techo-2027-covers", slug="colors-bordeaux-terracotta-a6", name="Colors: Bordeaux Terracotta", full="Hobonichi Techo 2027 A6 cover Colors: Bordeaux Terracotta",
         match=lambda p: p.get("canonical") == "cover-a6-colors-bordeaux-terracotta",
         seo_title="Hobonichi 2027 Bordeaux Terracotta cover restock"),
    dict(parent="hobonichi-techo-2027-covers", slug="colors-blue-parasol-a6", name="Colors: Blue Parasol", full="Hobonichi Techo 2027 A6 cover Colors: Blue Parasol",
         match=lambda p: p.get("canonical") == "cover-a6-colors-blue-parasol"),
    dict(parent="hobonichi-techo-2027-covers", slug="tanakadaisuke-white-handkerchief-diary-a6", name="tanakadaisuke: White Handkerchief Diary (A6)", full="Hobonichi Techo 2027 A6 cover tanakadaisuke: White Handkerchief Diary",
         match=lambda p: p.get("canonical") == "cover-a6-tanakadaisuke-handkerchief"),
    dict(parent="hobonichi-techo-2027-covers", slug="glow-chianti-a6", name="Glow: Chianti (A6)", full="Hobonichi Techo 2027 A6 cover Glow: Chianti",
         match=lambda p: p.get("canonical") == "cover-a6-glow-chianti"),
    dict(parent="hobonichi-techo-2027-covers", slug="natal-hello-new-day-camo-a6", name="Natal Design: Hello New Day! (Camo)", full="Hobonichi Techo 2027 A6 cover Natal Design: Hello New Day! (Camo)",
         match=lambda p: p.get("canonical") == "cover-a6-natal-hello-new-day-camo"),
    dict(parent="hobonichi-techo-2027-covers", slug="arts-science-wax-coating-kip-a6", name="Arts&Science: Wax Coating Kip", full="Hobonichi Techo 2027 A6 cover Arts&Science: Wax Coating Kip",
         match=lambda p: p.get("canonical") == "cover-a6-arts-science-wax-coating-kip"),
    dict(parent="hobonichi-techo-2027-covers", slug="yumi-kitagishi-white-cat-village-a5", name="Yumi Kitagishi: White Cat Village", full="Hobonichi Techo 2027 A5 cover Yumi Kitagishi: White Cat Village",
         match=lambda p: p.get("canonical") == "cover-a5-yumi-kitagishi-white-cat-village"),
    dict(parent="hobonichi-techo-2027-covers", slug="va-blackthorn-a5", name="V&A Series: Blackthorn", full="Hobonichi Techo 2027 A5 cover V&A Series: Blackthorn",
         match=lambda p: p.get("canonical") == "cover-a5-va-blackthorn"),
    dict(parent="hobonichi-techo-2027-covers", slug="akiko-miyakoshi-airport-a5", name="Akiko Miyakoshi: An Airport at Night (A5)", full="Hobonichi Techo 2027 A5 cover Akiko Miyakoshi: An Airport at Night",
         match=lambda p: p.get("canonical") == "cover-a5-akiko-miyakoshi-airport",
         seo_title="Hobonichi 2027 Airport at Night A5 cover restock"),
    dict(parent="hobonichi-techo-2027-covers", slug="puppet-sunsun-s-a5", name="PUPPET SUNSUN: S", full="Hobonichi Techo 2027 A5 cover PUPPET SUNSUN: S",
         match=lambda p: p.get("canonical") == "cover-a5-puppet-sunsun-s"),
    dict(parent="hobonichi-techo-2027-covers", slug="colors-chiffon-greige-a5", name="Colors: Chiffon Greige", full="Hobonichi Techo 2027 A5 cover Colors: Chiffon Greige",
         match=lambda p: p.get("canonical") == "cover-a5-colors-chiffon-greige"),
    dict(parent="hobonichi-techo-2027-covers", slug="colors-misty-cedar-a5", name="Colors: Misty Cedar", full="Hobonichi Techo 2027 A5 cover Colors: Misty Cedar",
         match=lambda p: p.get("canonical") == "cover-a5-colors-misty-cedar"),
    dict(parent="hobonichi-techo-2027-covers", slug="colors-mango-latte-a5", name="Colors: Mango Latte", full="Hobonichi Techo 2027 A5 cover Colors: Mango Latte",
         match=lambda p: p.get("canonical") == "cover-a5-colors-mango-latte"),
    dict(parent="hobonichi-techo-2027-covers", slug="moomin-my-yard-pink-gray-a5", name="Moomin: My Yard (Pink Gray)", full="Hobonichi Techo 2027 A5 cover Moomin: My Yard (Pink Gray)",
         match=lambda p: p.get("canonical") == "cover-a5-moomin-my-yard-pink-gray",
         seo_title="Hobonichi 2027 Moomin My Yard A5 cover restock"),
    dict(parent="hobonichi-techo-2027-covers", slug="mina-perhonen-felice-blue-a5", name="minä perhonen: felice (Blue) (A5)", full="Hobonichi Techo 2027 A5 cover minä perhonen: felice (Blue)",
         match=lambda p: p.get("canonical") == "cover-a5-mina-perhonen-felice-blue"),
    dict(parent="hobonichi-techo-2027-covers", slug="tanakadaisuke-white-handkerchief-diary-a5", name="tanakadaisuke: White Handkerchief Diary (A5)", full="Hobonichi Techo 2027 A5 cover tanakadaisuke: White Handkerchief Diary",
         match=lambda p: p.get("canonical") == "cover-a5-tanakadaisuke-handkerchief"),
    dict(parent="hobonichi-techo-2027-covers", slug="glow-chianti-a5", name="Glow: Chianti (A5)", full="Hobonichi Techo 2027 A5 cover Glow: Chianti",
         match=lambda p: p.get("canonical") == "cover-a5-glow-chianti"),
    dict(parent="hobonichi-techo-2027-covers", slug="yoshie-watanabe-petit-bloom-a5", name="Yoshie Watanabe: Petit Bloom (A5)", full="Hobonichi Techo 2027 A5 cover Yoshie Watanabe: Petit Bloom",
         match=lambda p: p.get("canonical") == "cover-a5-yoshie-watanabe-petit-bloom"),
    dict(parent="hobonichi-weeks-2027", slug="tragen-bitter-plaid-cover", name="Tragen: Bitter Plaid (Weeks cover)", full="Hobonichi Weeks 2027 cover Tragen: Bitter Plaid",
         match=lambda p: p.get("canonical") == "weeks-cover-tragen-bitter-plaid",
         seo_title="Hobonichi Weeks 2027 Bitter Plaid cover restock"),
    dict(parent="hobonichi-weeks-2027", slug="alettone-sweets-cover", name="Alettone: Sweets (Weeks cover)", full="Hobonichi Weeks 2027 cover Alettone: Sweets",
         match=lambda p: p.get("canonical") == "weeks-cover-alettone-sweets"),
    dict(parent="hobonichi-weeks-2027", slug="mina-perhonen-felice-blue-weeks-cover", name="minä perhonen: felice (Blue) (Weeks cover)", full="Hobonichi Weeks 2027 cover minä perhonen: felice (Blue)",
         match=lambda p: p.get("canonical") == "weeks-cover-mina-perhonen-felice-blue",
         seo_title="Hobonichi Weeks 2027 felice Blue cover restock"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-storybook-navy", name="Archer and Olive Storybook in Navy", full="Archer and Olive Storybook in Navy dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-storybook-navy"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-songbird-blue", name="Archer and Olive Songbird in Blue", full="Archer and Olive Songbird in Blue dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-songbird-blue"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-majestic-skies", name="Archer and Olive Majestic Skies", full="Archer and Olive Majestic Skies dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-majestic-skies"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-apothecary-shelf", name="Archer and Olive Apothecary Shelf", full="Archer and Olive Apothecary Shelf dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-apothecary-shelf"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-ice-castle", name="Archer and Olive Ice Castle", full="Archer and Olive Ice Castle dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-ice-castle"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-cozy-critters", name="Archer and Olive Cozy Critters", full="Archer and Olive Cozy Critters dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-cozy-critters"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-stag", name="Archer and Olive Stag", full="Archer and Olive Stag dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-stag"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-winter-train", name="Archer and Olive Winter Train", full="Archer and Olive Winter Train dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-winter-train"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-songbird-beige", name="Archer and Olive Songbird in Beige", full="Archer and Olive Songbird in Beige dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-songbird-beige"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-storybook-plum", name="Archer and Olive Storybook in Plum", full="Archer and Olive Storybook in Plum dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-storybook-plum"),
    dict(parent=DOTGRID_SLUG, slug="archer-and-olive-storybook-olive", name="Archer and Olive Storybook in Olive", full="Archer and Olive Storybook in Olive dot grid notebook",
         match=lambda p: p.get("canonical") == "ao-storybook-olive"),
    dict(parent=DOTGRID_SLUG, slug="leuchtturm1917-hardcover-a5-dotted", name="Leuchtturm1917 Hardcover Medium (A5) dotted", full="Leuchtturm1917 Hardcover Medium (A5) dotted notebook",
         match=lambda p: p.get("canonical") == "lt-hardcover-a5"),
    dict(parent=DOTGRID_SLUG, slug="leuchtturm1917-120g-a5-dotted", name="Leuchtturm1917 Medium (A5) 120G dotted", full="Leuchtturm1917 Medium (A5) 120G dotted notebook",
         match=lambda p: p.get("canonical") == "lt-120g-a5",
         seo_title="Leuchtturm1917 Medium A5 120G dotted restock"),
    dict(parent=DOTGRID_SLUG, slug="leuchtturm1917-edition-2", name="Leuchtturm1917 Bullet Journal Edition 2", full="Leuchtturm1917 Bullet Journal Edition 2 dot grid notebook",
         match=lambda p: p.get("canonical") == "lt-bullet-journal-ed2",
         seo_title="Leuchtturm1917 Bullet Journal Edition 2 restock"),
    dict(parent=DOTGRID_SLUG, slug="scribbles-that-matter-pro", name="Scribbles That Matter Dotted Journal Pro", full="Scribbles That Matter Dotted Journal Pro",
         match=lambda p: p.get("canonical") == "stm-pro",
         seo_title="Scribbles That Matter Pro dotted restock tracker"),
    dict(parent=DOTGRID_SLUG, slug="scribbles-that-matter-iconic", name="Scribbles That Matter Dotted Journal Iconic", full="Scribbles That Matter Dotted Journal Iconic",
         match=lambda p: p.get("canonical") == "stm-iconic"),
    dict(parent=DOTGRID_SLUG, slug="scribbles-that-matter-starry-night", name="Scribbles That Matter Starry Night", full="Scribbles That Matter Starry Night dotted journal",
         match=lambda p: p.get("canonical") == "stm-starry-night"),
    dict(parent=DOTGRID_SLUG, slug="notebook-therapy-tsuki-160gsm", name="Notebook Therapy Tsuki 160GSM", full="Notebook Therapy Tsuki 160GSM dot grid journal",
         match=lambda p: p.get("canonical") == "nt-tsuki-160"),
    dict(parent=DOTGRID_SLUG, slug="notebook-therapy-tsuki-dark-academia", name="Notebook Therapy Tsuki Dark Academia", full="Notebook Therapy Tsuki Dark Academia dot grid journal",
         match=lambda p: p.get("canonical") == "nt-tsuki-dark-academia"),
    dict(parent=DOTGRID_SLUG, slug="notebook-therapy-tsuki-violet-nocturne", name="Notebook Therapy Tsuki Violet Nocturne", full="Notebook Therapy Tsuki Violet Nocturne dot grid journal",
         match=lambda p: p.get("canonical") == "nt-tsuki-violet-nocturne"),
    dict(parent=DOTGRID_SLUG, slug="notebook-therapy-tsuki-ravens-secret", name="Notebook Therapy Tsuki Raven's Secret", full="Notebook Therapy Tsuki Raven's Secret dot grid journal",
         match=lambda p: p.get("canonical") == "nt-tsuki-ravens-secret"),
]
DESIGNS_LASTMOD = "2026-11-04"

DESIGN_ABOUT = {'hobonichi-weeks-2027/bow-tie-sheep-sheep-sheep': "Bow & Tie: Sheep Sheep Sheep is a design in the Bow & Tie series of the 2027 Weeks hardcover book, January start, Monday start. The cover is necktie-style fabric in green with rows of sheep, and 2027 is the Year of the Sheep. Hobonichi's own listing includes the English and Japanese books. The other shops on this page sell the English book. It is not a Weeks Mega and not the HON Sheep Sheep Sheep book.", 'hobonichi-weeks-mega-2027/bow-tie-sheep-sheep-sheep': "Bow & Tie: Sheep Sheep Sheep is a design in the Bow & Tie series of the 2027 Weeks Mega hardcover book, January start, Monday start. Hobonichi lists the Mega with 219 pages of grid paper in the English version (215 in the Japanese), about three times the grid pages of the standard Weeks, and it weighs 180 g and is 15 mm thick. Hobonichi's own listing includes the English and Japanese books. The other shops on this page sell the English book. It is not the standard Weeks.", 'hobonichi-weeks-2027/leather-forest-green': "Leather: Forest Green is a design in the Leather series of the 2027 Weeks hardcover book, January start, Monday start. The cover is cow hide dyed forest green, with 2027 foil-pressed in gold on the front, a beige and white headband and satin ribbon bookmarks. It ships in a special paper envelope. Hobonichi's own listing includes the English and Japanese books. The other shops on this page sell the English book. It is not a Weeks Mega.", 'one-piece-edition': 'The One Piece Edition is a Japanese-language Hobonichi Techo 2027 Original book in A6 size, with a page for every day, a January start and Monday-start weeks.', 'hobonichi-weeks-2027/midnight-blue': 'Midnight Blue is a Colors design for the Hobonichi Weeks 2027 weekly planner.', 'hobonichi-weeks-mega-2027/midnight-blue': 'Midnight Blue is a Colors design for the Hobonichi Weeks Mega 2027 weekly planner.', 'hobonichi-weeks-2027/canaria-yellow': "Canaria Yellow is a Colors design, a 2027 Weeks hardcover book, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The other shops on this page sell the English book. It is not a Weeks Mega.", 'hobonichi-weeks-2027/white-cat-wallpaper': 'White Cat Wallpaper is a Yumi Kitagishi artist collaboration for the Hobonichi Weeks 2027 weekly planner.', 'hobonichi-weeks-2027/moomin-at-the-table': 'Moomin: At the Table is a Moomin collaboration for the Hobonichi Weeks 2027 weekly planner.', 'hobonichi-weeks-2027/starlight': "Starlight is tanakadaisuke's 2027 Weeks hardcover book, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The other shops on this page sell the English book. It is not a Weeks Mega and not a softcover.", 'hobonichi-weeks-mega-2027/candy-dream': 'Bow & Tie: Candy Dream is a design for the Hobonichi Weeks Mega 2027 weekly planner.', 'hobonichi-weeks-2027/sea-glass': "Sea Glass is a Colors design, a 2027 Weeks hardcover book, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The other shops on this page sell the English book. It is not a Weeks Mega.", 'hobonichi-weeks-2027/v-and-a': "V&A Series: Welcome to the V&A and V&A Series: Leicester are two separate 2027 Weeks hardcover books, January start, Monday start. Hobonichi's own listings include the English and Japanese books. The other shops on this page sell the English book. A shop that sells both on one page is checked by the named design, not by whether another design on that page is available. Neither design is a Weeks Mega.", 'hobonichi-weeks-2027/pink-sapphire': "Pink Sapphire is a Colors design, a 2027 Weeks hardcover book, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The other shops on this page sell the English book. It is not a Weeks Mega.", 'hobonichi-weeks-2027/paper-series-jade': "Frosty Jade is the English name of this Paper Series Weeks hardcover book, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The other checked shops sell the English book. One retailer's title shortens the name to Jade; its product search uses the same item code as Frosty Jade. It is not a Weeks Mega and not a cover.", 'hobonichi-weeks-2027/shirt-fabric-graph-plaid': "Graph Plaid is a Shirt Fabric design, a 2027 Weeks hardcover book, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The other checked shops sell the English book. It is not a Weeks Mega and not a cover.", 'hobonichi-weeks-2027/floral-remedy': "Floral Remedy is a Liberty Fabrics design, a 2027 Weeks hardcover book, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The checked shops on this page sell the English book. It is not a Weeks cover and not a Weeks Mega. JetPens also lists the English book. JetPens blocks automated checks, so that link is not a stock status and does not send a restock alert.", 'hobonichi-weeks-2027/nothing-to-hide-yellow': "Nothing to Hide (Yellow) is a beautiful people cover for the 2027 Weeks book, cover only, JAN 4580812710121. Hobonichi's listing is that Weeks cover. It is not the Weeks planner itself, not a Weeks Mega, and not the A6 green or A5 pink covers.", 'hobonichi-techo-2027-hon/a5-slash-navy': "Slash (Navy) in A5 is a 2027 HON book, daily pages, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The other checked shops sell the English book. It is not the A6 HON and not a cover.", 'hobonichi-techo-2027-hon/a6-slash-navy': "Slash (Navy) in A6 is a 2027 HON book, daily pages, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. Pen Boutique has a separate Japanese-book listing. The other checked shops sell the English book. It is not the A5 HON and not a cover.", 'hobonichi-techo-2027-hon/a5-sheep-sheep-sheep': "Bow & Tie: Sheep Sheep Sheep in A5 is a 2027 HON book, daily pages, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The other checked shops sell the English book. It is not the A6 HON, not the Weeks Sheep Sheep Sheep book, and not a cover.", 'hobonichi-techo-2027-hon/a6-sheep-sheep-sheep': "Bow & Tie: Sheep Sheep Sheep in A6 is a 2027 HON book, daily pages, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. Pen Boutique has a separate Japanese-book listing. The other checked shops sell the English book. It is not the A5 HON, not the Weeks Sheep Sheep Sheep book, and not a cover.", 'hobonichi-weeks-2027/once-in-spring': "Once, in Spring is Akiko Miyakoshi's 2027 Weeks hardcover book, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The other shops on this page sell the English book. It is not a Weeks Mega and not a cover.", 'hobonichi-weeks-2027/meteor-shower-in-the-light-blue-forest': "Meteor Shower in the Light Blue Forest is Hiroko Kubota's 2027 Weeks hardcover book, January start, Monday start. Hobonichi's own listing includes the English and Japanese books. The other shops on this page sell the English book. It is not a Weeks Mega, not a cover, and not the Archer and Olive Meteor Shower notebook.", 'hobonichi-techo-2027-covers/moomin-my-yard': 'Moomin: My Yard (Pale Mint) is a Hobonichi cover for the A6 Original book.', 'hobonichi-techo-2027-covers/white-cat-house': "White Cat House is a Yumi Kitagishi artist collaboration cover for the Hobonichi A6 Original book. Hobonichi's listing is that A6 cover. It is not the Weeks White Cat Wallpaper book.", 'hobonichi-techo-2027-covers/nothing-to-hide-green': "Nothing to Hide (Green) is a beautiful people cover for the 2027 A6 Original book, cover only, JAN 4580812708883. Hobonichi's listing is that one A6 cover. It is not the A5 pink cover, not the 2026 orange cover, and not a Weeks book. JetPens also lists it. JetPens blocks automated checks, so that link is not a stock status and does not send a restock alert.", 'hobonichi-techo-2027-covers/nothing-to-hide-pink': "Nothing to Hide (Pink) is a beautiful people cover for the 2027 A5 Cousin book, cover only, JAN 4580812709163. Hobonichi's listing is that one A5 cover. It is not the A6 green cover and not a 2026 cover. JetPens also lists it. JetPens blocks automated checks, so that link is not a stock status and does not send a restock alert.", 'archer-and-olive-storybook-navy': 'Storybook in Navy is an Archer and Olive dot grid notebook. White dot grid comes in letter, B5, 8x8, A5, TN, B6 and pocket. Kraft and ivory dot grid come in B5, 8x8 and A5.', 'archer-and-olive-songbird-blue': 'Songbird in Blue is an Archer and Olive dot grid notebook in letter, B5, square, A5, TN, B6 and pocket, and each size sells out on its own.', 'archer-and-olive-majestic-skies': 'Majestic Skies is an Archer and Olive dot grid notebook in B5 (160 pages), square (160 pages), A5 (192 pages) and TN (144 pages).', 'archer-and-olive-apothecary-shelf': "Apothecary Shelf is Archer and Olive's Halloween 2026 dot grid notebook. We track the B5 and 8x8 in white dot grid, and the A5 in white and black dot grid.", 'archer-and-olive-ice-castle': 'Ice Castle is an Archer and Olive Winter 2026 dot grid notebook. The shop lists B5, 8x8, A5, TN, B6 and pocket, and each size has a separate preorder variant that says it ships mid February.', 'archer-and-olive-cozy-critters': 'Cozy Critters is an Archer and Olive Winter 2026 dot grid notebook. The shop lists B5, 8x8, A5, TN, B6 and pocket, and each size has a separate preorder variant that says it ships mid February.', 'archer-and-olive-stag': 'Stag is an Archer and Olive Winter 2026 dot grid notebook. The shop lists B5, 8x8, A5, TN, B6 and pocket, and each size has a separate preorder variant that says it ships mid February.', 'archer-and-olive-winter-train': 'Winter Train is an Archer and Olive Winter 2026 dot grid notebook. The shop lists B5, 8x8, A5, TN, B6 and pocket, and each size has a separate preorder variant that says it ships mid February.', 'archer-and-olive-songbird-beige': 'Songbird in Beige is an Archer and Olive Everyday dot grid notebook in B5, square, A5, TN and B6.', 'archer-and-olive-storybook-plum': 'Storybook in Plum is an Archer and Olive dot grid notebook in letter, B5, 8x8, A5, TN, B6 and pocket.', 'archer-and-olive-songbird-warm-gray': 'Songbird in Warm Gray is an Archer and Olive letter-size dot grid notebook. The shop\'s page says letter size (LS), 160 pages.', 'archer-and-olive-storybook-olive': 'Storybook in Olive is an Archer and Olive dot grid notebook in letter, square, A5, TN and pocket.', 'archer-and-olive-meteor-shower': 'Meteor Shower is an Archer and Olive dot grid notebook in 8x8, A5 and a Travelers size with 144 pages.', 'leuchtturm1917-hardcover-a5-dotted': 'The Leuchtturm1917 Hardcover Medium (A5) with dotted pages comes in several colors, and each one goes out of stock on its own.', 'leuchtturm1917-120g-a5-dotted': 'The Leuchtturm1917 120G edition is the Medium (A5) hardcover with heavier 120 g paper and 203 numbered pages.', 'leuchtturm1917-edition-2': "Bullet Journal Edition 2, as Leuchtturm1917 names it, is the brand's official dot grid journal, tracked here in every color its US shop lists.", 'scribbles-that-matter-pro': 'The Scribbles That Matter Dotted Journal Pro is a 160gsm dot grid journal in A5 and B5 and several colors.', 'scribbles-that-matter-iconic': 'The Scribbles That Matter Dotted Journal Iconic is an A5 dot grid journal with 160gsm paper, here in Bottle Green.', 'scribbles-that-matter-starry-night': 'Starry Night is a Scribbles That Matter A5 dotted journal with black paper.', 'notebook-therapy-tsuki-160gsm': "The Tsuki 160GSM is Notebook Therapy's dot grid journal with heavy 160gsm paper, and each cover color sells out on its own.", 'notebook-therapy-tsuki-dark-academia': 'Dark Academia is a limited edition Tsuki dot grid journal from Notebook Therapy, an A5 with 176 pages.', 'notebook-therapy-tsuki-violet-nocturne': 'Violet Nocturne is a limited edition A5 Tsuki dot grid journal from Notebook Therapy, with white paper.', 'notebook-therapy-tsuki-ravens-secret': "Raven's Secret is a limited edition Tsuki dot grid journal from Notebook Therapy, an A5 with 176 pages.", 'regular-black': "The Traveler's notebook Regular size in Black is a leather notebook cover from Traveler's Company.", 'regular-blue': "The Traveler's notebook Regular size in Blue is a leather notebook cover from Traveler's Company.", 'regular-brown': "The Traveler's notebook Regular size in Brown is a leather notebook cover from Traveler's Company.", 'regular-camel': "The Traveler's notebook Regular size in Camel is a leather notebook cover from Traveler's Company.", 'regular-olive': "The Traveler's notebook Regular size in Olive is a leather notebook cover from Traveler's Company.", 'road-trip-brown': "ROAD TRIP Brown is a Regular size Traveler's notebook that Traveler's Company USA sells as a US exclusive.", 'card-size-20th-anniversary-black': "The Card Size 20th Anniversary Set in Black is a limited Traveler's Company set for the notebook's 20th anniversary.", 'md-diary-2027-a5': 'The MIDORI MD Notebook Diary 2027 in A5 is a dated monthly planner on MD Paper.', 'md-diary-1-day-1-page-2027-a5': 'The MIDORI MD Notebook Diary 1 Day 1 Page 2027 in A5 gives every day of 2027 its own page.'}

DESIGN_ABOUT.update({
    "hobonichi-weeks-2027/moomin-a-day-in-the-life-of-snufkin": "Moomin: A Day in the Life of Snufkin is a Moomin collaboration, a 2027 Weeks hardcover book, January start, Monday start. Hobonichi describes the cover as necktie fabric with a woven texture on a deep green background, with Snufkin fishing, playing music and spending time with Moomintroll, bronze thread in the ornaments on his hat, and 2027 foil-pressed in gold. Hobonichi's own listing is the English edition. It is not a Weeks Mega.",
    "hobonichi-weeks-mega-2027/candy-dream": "Bow & Tie: Candy Dream is a Bow & Tie series design, a 2027 Weeks Mega hardcover book, January start, Monday start. Hobonichi describes the cover as the textured, shiny fabric used in neckties, with colorful candies scattered across a deep navy backdrop: wrapped candy, classic lollipops, swirly pinwheel lollipops, fluffy cotton candy, juicy soft candies, and traditional Kintaro candy with a face, woven in that fabric. Pinks, yellows, and emerald blues sit against the navy. Hobonichi lists the Mega with 219 pages of grid paper in the English version (215 in the Japanese), about three times the grid pages of the standard Weeks. Hobonichi's own listing includes the English and Japanese books. It is not the standard Weeks.",
    "hobonichi-weeks-mega-2027/poppy-red": "Colors: Poppy Red is a Colors design, a 2027 Weeks Mega hardcover book, January start, Monday start. Hobonichi describes the cover as a finely woven bookbinding textile in scarlet, with 2027 foil-pressed in gold. Hobonichi lists the Mega with 215 pages of grid paper (219 in the English version), about three times the grid pages of the standard Weeks, and it weighs 180 g and is 15 mm thick. Hobonichi's own listing includes the English and Japanese books. Some shops also list a standard Weeks in Poppy Red. That is a different book and is not on this page.",
    "hobonichi-techo-2027-covers/akiko-miyakoshi-airport-a6": "Akiko Miyakoshi: An Airport at Night is a cover for the Hobonichi A6 Original book, cover only. Hobonichi's listing is that one A6 cover. The same design is also listed as an A5 cover, which has its own page; stock is tracked separately for each size. Kinokuniya USA lists it under JAN 4580812708784.",
    "hobonichi-techo-2027-covers/va-strawberry-thief-a6": "V&A Series: Strawberry Thief is a cover for the Hobonichi A6 Original book, cover only. Hobonichi's listing is that one A6 cover.",
    "hobonichi-techo-2027-covers/puppet-sunsun-wa-a6": "PUPPET SUNSUN: Wa! is a cover for the Hobonichi A6 Original book, cover only. Hobonichi's listing is that one A6 cover.",
    "hobonichi-techo-2027-covers/yoshie-watanabe-petit-bloom-a6": "Yoshie Watanabe: Petit Bloom is a cover for the Hobonichi A6 Original book, cover only. Hobonichi's listing is that one A6 cover. The same design is also listed as an A5 cover, which has its own page; stock is tracked separately for each size. Kinokuniya USA lists it under JAN 4580812708807.",
    "hobonichi-techo-2027-covers/yoshie-watanabe-petit-bloom-a5": "Yoshie Watanabe: Petit Bloom is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover. The same design is also listed as an A6 cover, which has its own page; stock is tracked separately for each size.",
    "hobonichi-techo-2027-covers/colors-bordeaux-terracotta-a6": "Colors: Bordeaux Terracotta is a cover for the Hobonichi A6 Original book, cover only. Hobonichi's listing is that one A6 cover. Kinokuniya USA lists it under JAN 4580812708777.",
    "hobonichi-techo-2027-covers/colors-blue-parasol-a6": "Colors: Blue Parasol is a cover for the Hobonichi A6 Original book, cover only. Hobonichi's listing is that one A6 cover. Kinokuniya USA lists it under JAN 4580812708753.",
    "hobonichi-techo-2027-covers/tanakadaisuke-white-handkerchief-diary-a6": "tanakadaisuke: White Handkerchief Diary is a cover for the Hobonichi A6 Original book, cover only. Hobonichi's listing is that one A6 cover. The same design is also listed as an A5 cover, which has its own page; stock is tracked separately for each size.",
    "hobonichi-techo-2027-covers/glow-chianti-a6": "Glow: Chianti is a cover for the Hobonichi A6 Original book, cover only. Hobonichi's listing is that one A6 cover. The same design is also listed as an A5 cover, which has its own page; stock is tracked separately for each size. Kinokuniya USA lists it under JAN 4580812708968.",
    "hobonichi-techo-2027-covers/natal-hello-new-day-camo-a6": "Natal Design: Hello New Day! (Camo) is a cover for the Hobonichi A6 Original book, cover only. Hobonichi's listing is that one A6 cover.",
    "hobonichi-techo-2027-covers/arts-science-wax-coating-kip-a6": "Arts&Science: Wax Coating Kip is a cover for the Hobonichi A6 Original book, cover only. Hobonichi's listing is that one A6 cover.",
    "hobonichi-techo-2027-covers/yumi-kitagishi-white-cat-village-a5": "Yumi Kitagishi: White Cat Village is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover. Kinokuniya USA lists it under JAN 4580812709071.",
    "hobonichi-techo-2027-covers/va-blackthorn-a5": "V&A Series: Blackthorn is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover.",
    "hobonichi-techo-2027-covers/akiko-miyakoshi-airport-a5": "Akiko Miyakoshi: An Airport at Night is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover. The same design is also listed as an A6 cover, which has its own page; stock is tracked separately for each size.",
    "hobonichi-techo-2027-covers/puppet-sunsun-s-a5": "PUPPET SUNSUN: S is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover.",
    "hobonichi-techo-2027-covers/colors-chiffon-greige-a5": "Colors: Chiffon Greige is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover. Kinokuniya USA lists it under JAN 4580812709033.",
    "hobonichi-techo-2027-covers/colors-misty-cedar-a5": "Colors: Misty Cedar is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover. Kinokuniya USA lists it under JAN 4580812709057.",
    "hobonichi-techo-2027-covers/colors-mango-latte-a5": "Colors: Mango Latte is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover. Kinokuniya USA lists it under JAN 4580812709040.",
    "hobonichi-techo-2027-covers/moomin-my-yard-pink-gray-a5": "Moomin: My Yard (Pink Gray) is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover. Kinokuniya USA lists it under JAN 4580812709132.",
    "hobonichi-techo-2027-covers/mina-perhonen-felice-blue-a5": "minä perhonen: felice (Blue) is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover. The same design is also listed as a Weeks cover, which has its own page; stock is tracked separately for each size.",
    "hobonichi-techo-2027-covers/tanakadaisuke-white-handkerchief-diary-a5": "tanakadaisuke: White Handkerchief Diary is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover. The same design is also listed as an A6 cover, which has its own page; stock is tracked separately for each size.",
    "hobonichi-techo-2027-covers/glow-chianti-a5": "Glow: Chianti is a cover for the 2027 A5 Cousin book, cover only. Hobonichi's listing is that one A5 cover. The same design is also listed as an A6 cover, which has its own page; stock is tracked separately for each size. Kinokuniya USA lists it under JAN 4580812709248.",
    "hobonichi-weeks-2027/tragen-bitter-plaid-cover": "Tragen: Bitter Plaid is a cover for the Hobonichi Weeks 2027 book, cover only. Hobonichi's listing is that one Weeks cover.",
    "hobonichi-weeks-2027/alettone-sweets-cover": "Alettone: Sweets is a cover for the Hobonichi Weeks 2027 book, cover only. Hobonichi's listing is that one Weeks cover. Kinokuniya USA lists it under JAN 4580812710138.",
    "hobonichi-weeks-2027/mina-perhonen-felice-blue-weeks-cover": "minä perhonen: felice (Blue) is a cover for the Hobonichi Weeks 2027 book, cover only. Hobonichi's listing is that one Weeks cover. The same design is also listed as an A5 cover, which has its own page; stock is tracked separately for each size. Kinokuniya USA lists it under JAN 4580812701945.",
})

# Shops that block the checker. A link here is not a status and is not counted as a checked shop.
UNCHECKED_LINKS = {
    "hobonichi-weeks-2027/floral-remedy": [dict(
        store="JetPens",
        url="https://www.jetpens.com/Hobonichi-Techo-Weeks-English-Liberty-Fabrics-Floral-Remedy-2027-Jan-Start/pd/54089",
        note="JetPens blocks automated checks. This is a link to the English Weeks book, not a stock status, and it does not send a restock alert.",
    )],
    "hobonichi-techo-2027-covers/nothing-to-hide-green": [dict(
        store="JetPens",
        url="https://www.jetpens.com/Hobonichi-Techo-2027-Cover-Only-A6-beautiful-people-Nothing-to-Hide-Green/pd/53982",
        note="JetPens blocks automated checks. This is a link to the A6 cover, not a stock status, and it does not send a restock alert.",
    )],
    "hobonichi-techo-2027-covers/nothing-to-hide-pink": [dict(
        store="JetPens",
        url="https://www.jetpens.com/Hobonichi-Techo-2027-Cover-Only-A5-beautiful-people-Nothing-to-Hide-Pink/pd/53943",
        note="JetPens blocks automated checks. This is a link to the A5 cover, not a stock status, and it does not send a restock alert.",
    )],
}

def design_about(d):
    return DESIGN_ABOUT.get(d["parent"] + "/" + d["slug"]) or DESIGN_ABOUT[d["slug"]]

def design_fname(d):
    return f'{d["parent"]}/{d["slug"]}/'

def design_listings(d):
    return [p for p in stock["products"] if d["match"](p)]

def design_page_for(listings):
    """Local path ('parent/slug/') of the design page covering these listings, if one exists."""
    for d in DESIGNS:
        if any(d["match"](l) for l in listings):
            return design_fname(d)
    return None

# Nov 27, 2026 (owner, 2:02 AM ET; seo/thin-pages-plan-2026-11-27.md): single-shop design pages with fewer than
# 3 recorded restocks and no impressions in the owner's GSC export (Oct 25 - Nov 24) fold into their parent page.
# The listings stay as normal rows on every tracker; only the separate design URL goes (301 to the parent).
# Held back (GSC impressions): Apothecary Shelf, Storybook in Navy and the three Scribbles That Matter pages.
MERGED_DESIGN_TARGETS = {
    **{f"{DOTGRID_SLUG}/archer-and-olive-{s}": AO_SLUG for s in
       ("cozy-critters", "ice-castle", "songbird-beige", "stag", "storybook-olive", "winter-train")},
    "hobonichi-techo-2027-covers/puppet-sunsun-s-a5": "hobonichi-techo-2027-covers",
    "hobonichi-techo-2027-covers/puppet-sunsun-wa-a6": "hobonichi-techo-2027-covers",
}
MERGED_DESIGNS = [d for d in DESIGNS if f'{d["parent"]}/{d["slug"]}' in MERGED_DESIGN_TARGETS]
assert len(MERGED_DESIGNS) == len(MERGED_DESIGN_TARGETS), "a merged design slug no longer exists"
DESIGNS = [d for d in DESIGNS if d not in MERGED_DESIGNS]
for _d in MERGED_DESIGNS:
    _to = MERGED_DESIGN_TARGETS[f'{_d["parent"]}/{_d["slug"]}'] + "/"
    REDIRECTS[f'{_d["parent"]}/{_d["slug"]}'] = _to
    if _d["parent"] == DOTGRID_SLUG:  # the pre-Nov 21 URL goes straight to the parent too (no chain)
        REDIRECTS[f'{AO_SLUG}/{_d["slug"]}'] = _to

def merged_design_for(listings):
    """(design, parent slug) of a merged design that covers these listings, or (None, None)."""
    for d in MERGED_DESIGNS:
        if any(d["match"](l) for l in listings):
            return d, MERGED_DESIGN_TARGETS[f'{d["parent"]}/{d["slug"]}']
    return None, None

def merged_parent_link(listings, here=None):
    """(href, label) pointing a merged design's rows at the page it folded into; None on that page itself."""
    d, to = merged_design_for(listings)
    if not d or to == here:
        return None
    g = next(x for x in GROUPS if x["slug"] == to)
    return to + "/", f'{g["short"]} page'

# The old tracker URL used to hold every dot grid design page. They moved under DOTGRID_SLUG.
REDIRECTS.update({f"{AO_SLUG}/{d['slug']}": f"{DOTGRID_SLUG}/{d['slug']}/" for d in DESIGNS if d["parent"] == DOTGRID_SLUG})
# Designs Archer and Olive took off its store (product page and catalog entry gone, checked Nov 22, 2026).
# Their pages now point at the dot grid tracker, from both the current and the old URL.
RETIRED_DOTGRID_DESIGNS = ("archer-and-olive-songbird-warm-gray", "archer-and-olive-meteor-shower")
REDIRECTS.update({f"{parent}/{slug}": DOTGRID_SLUG + "/" for slug in RETIRED_DOTGRID_DESIGNS for parent in (DOTGRID_SLUG, AO_SLUG)})

def designs_of(parent_slug):
    if parent_slug == AO_SLUG:  # the Archer and Olive page lists its own designs; the pages live under DOTGRID_SLUG
        return [d for d in DESIGNS if d["parent"] == DOTGRID_SLUG and d["slug"].startswith("archer-and-olive-")]
    return [d for d in DESIGNS if d["parent"] == parent_slug]

# ---- Design-page enrichment (Nov 27, 2026; seo/thin-pages-plan-2026-11-27.md) ----
# Every sentence below is computed from stock.json / changes.json / REGION at build time. No hand-written facts,
# no predictions. A section is left out when its data is missing.
_STATUS_LOW = {"in_stock": "in stock", "preorder": "preorder", "coming_soon": "not yet on sale", "sold_out": "sold out"}

def _plural(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"

def _minutes(a, b):
    return round((dt.datetime.fromisoformat(b) - dt.datetime.fromisoformat(a)).total_seconds() / 60)

def design_events(ls):
    """Logged status changes for these listings, oldest first."""
    urls = {l["url"] for l in ls}
    return sorted((c for c in changes if c["url"] in urls), key=lambda c: c["at"])

def restock_sellout_pairs(evs):
    """(restock, sell-out) pairs: a restock and the next logged change at the same URL that took it out of stock."""
    pairs = []
    for i, c in enumerate(evs):
        if not is_restock_event(c):
            continue
        nxt = next((x for x in evs[i + 1:] if x["url"] == c["url"]), None)
        if nxt and nxt["from"] in BUYABLE and nxt["to"] in NOT_BUYABLE:
            pairs.append((c, nxt))
    return pairs

def design_format_key(d):
    """Same design in another format: drop the size or Weeks-cover marker from the slug."""
    k = re.sub(r"^(a5|a6)-", "", d["slug"])
    return re.sub(r"-(a5|a6|weeks-cover)$", "", k)

def design_series(d):
    """Artist or series exactly as the design name gives it ("tanakadaisuke: Starlight" -> "tanakadaisuke")."""
    name = re.sub(r"^A[56] ", "", d["name"])
    if ":" in name:
        return name.split(":", 1)[0].strip()
    for brand in ("Archer and Olive", "Leuchtturm1917", "Scribbles That Matter"):
        if name.startswith(brand):
            return brand
    return None

def related_designs(d):
    """(other formats, same artist/series): indexable design pages only, never this one."""
    pool = [x for x in DESIGNS if x is not d and not design_is_link_only(x) and design_listings(x)]
    fmt = [x for x in pool if design_format_key(x) == design_format_key(d)]
    ser = design_series(d)
    same = [x for x in pool if ser and x not in fmt and (design_series(x) or "").lower() == ser.lower()]
    return fmt, same, ser

def design_history_html(d, ls, parent):
    evs = design_events(ls)
    shop_of = {l["url"]: l["store"] for l in ls}  # today's shop name (older log rows can carry an earlier spelling)
    first = min((l for l in ls if l.get("first_seen")), key=lambda l: l["first_seen"], default=None)
    out = []
    if first:
        out.append(f'<p>We started tracking {E(d["name"])} on {time_tag(first["first_seen"])} at {E(first["store"])}.</p>')
    if evs:
        rs = [c for c in evs if is_restock_event(c)]
        so = [c for c in evs if c["from"] in BUYABLE and c["to"] in NOT_BUYABLE]
        other = len(evs) - len(rs) - len(so)
        shops_ = sorted({shop_of.get(c["url"], c["store"]) for c in evs})
        bits = [_plural(len(rs), "restock"), _plural(len(so), "sell-out")] + ([_plural(other, "other change")] if other else [])
        out.append(f'<p>Since then we\'ve recorded {_plural(len(evs), "status change")} at {E(names_and(shops_))}: {names_and(bits)}.</p>')
        pairs = restock_sellout_pairs(evs)
        if pairs:
            mins = sorted(_minutes(a["at"], b["at"]) for a, b in pairs)
            span = f"{mins[0]} minutes" if mins[0] == mins[-1] else f"{mins[0]} to {mins[-1]} minutes"
            lead = ("Each time we recorded it coming back, we recorded it sold out again" if len(pairs) == len(rs)
                    else f"For {len(pairs)} of the {_plural(len(rs), 'restock')}, we recorded it sold out again")
            out.append(f'<p>{lead} {span} later (we check {CHECK_FREQ}).</p>')
        per_shop = {}
        for l in ls:
            per_shop[l["store_id"]] = per_shop.get(l["store_id"], 0) + 1
        label = {l["url"]: (l.get("title") or l["label"]) for l in ls}
        who = lambda c: E(shop_of.get(c["url"], c["store"])) + (f' ({E(label.get(c["url"], c["label"]))})' if per_shop.get(c["store_id"], 0) > 1 else "")
        items = "".join(
            f'<li>{time_tag(c["at"])} · {who(c)}: {_STATUS_LOW.get(c["from"], c["from"])} → {_STATUS_LOW.get(c["to"], c["to"])}</li>'
            for c in reversed(evs[-12:]))
        more = f'<p class="muted small">The latest 12 of {len(evs)} changes.</p>' if len(evs) > 12 else ""
        out.append(f'<ul class="link-list">{items}</ul>{more}')
    elif first:
        out.append(f'<p>We haven\'t recorded a status change at any shop we check since then.</p>')
    log = design_restock_log_html(d, ls)
    if log:
        out.append(log)
    # one comparison across the parent's design pages, from the same run
    sibs = [x for x in designs_of(parent["slug"]) if not design_is_link_only(x) and design_listings(x)]
    if len(sibs) > 1:
        buyable = lambda x: any(l["status"] in BUYABLE for l in design_listings(x))
        if any(l["status"] in BUYABLE for l in ls):
            n = sum(buyable(x) for x in sibs)
            out.append(f'<p class="muted small">At the last check, {n} of the {len(sibs)} designs with their own page under {E(parent["short"])} were in stock or on preorder at one or more shops, this one included.</p>')
        else:
            none_ = [x for x in sibs if not buyable(x)]
            if len(none_) == 1:
                out.append(f'<p class="muted small">At the last check, this was the only one of the {len(sibs)} designs with their own page under {E(parent["short"])} that no shop we could check had in stock or on preorder.</p>')
            else:
                others = names_and([x["name"] for x in none_ if x is not d])
                out.append(f'<p class="muted small">At the last check, this was one of {len(none_)} designs (of {len(sibs)} with their own page under {E(parent["short"])}) that no shop we could check had in stock or on preorder. The {"other is" if len(none_) == 2 else "others are"} {E(others)}.</p>')
    return f'<section class="card" id="history"><h2>Stock history</h2>{"".join(out)}</section>' if out else ""

def design_restock_log_html(d, ls):
    """Every restock in changes.json for this design's listings, oldest first, grouped by shop.
    Only logged events. Each time is the check that saw the change (about every 30 minutes), so it is approximate."""
    if not d.get("restock_log"):
        return ""
    shop_of = {l["url"]: l["store"] for l in ls}
    rs = [c for c in design_events(ls) if is_restock_event(c)]
    if not rs:
        return ""
    groups = {}
    for c in rs:
        groups.setdefault(shop_of.get(c["url"], c["store"]), []).append(c)
    rows = "".join(
        f'<li><strong>{E(shop)}</strong> ({len(cs)}): ' + ", ".join(time_tag(c["at"]) for c in cs) + "</li>"
        for shop, cs in sorted(groups.items(), key=lambda kv: kv[1][0]["at"]))
    first, last = rs[0]["at"], rs[-1]["at"]
    return (f'<details class="feed-history" id="restock-log"><summary>All {len(rs)} recorded restocks, {E(fmt_et(first).split(",")[0])} to {E(fmt_et(last).split(",")[0])}</summary>'
            f'<p class="muted small">Each time is when one of our checks saw the listing come back in stock or on preorder. We check {CHECK_FREQ}, '
            f'so the real restock was at or a little before that time. Only changes our checks recorded are listed.</p>'
            f'<ul class="link-list">{rows}</ul></details>')

def recent_restock_table_html(still_rows, names):
    """After-Christmas recent Hobonichi restocks. Empty input is a sentence, not a table."""
    if not still_rows:
        return "<p>No Hobonichi restock from the last 7 days is still in stock right now.</p>"
    rows = "".join(
        f'<tr><td>{E(p["label"])}</td>'
        f'<td data-label="Shop">{E(names.get(c["store_id"], c["store"]))}</td>'
        f'<td data-label="Back in stock">{time_tag(c["at"])}</td></tr>'
        for c, p in still_rows)
    return ('<div class="table-wrap"><table class="stock restock-recent"><thead><tr><th>Hobonichi item</th><th>Shop</th><th>Back in stock</th></tr></thead><tbody>'
            + rows + "</tbody></table></div>")

def design_where_html(ls, lsl):
    by = {}
    for l in ls:
        by.setdefault(l["store_id"], []).append(l)
    rows = []
    for sid, xs in sorted(by.items(), key=lambda kv: (shop_priority(kv[0]), min(l["first_seen"] for l in kv[1] if l.get("first_seen")) if any(l.get("first_seen") for l in kv[1]) else "~", kv[1][0]["store"])):
        since = min((l["first_seen"] for l in xs if l.get("first_seen")), default=None)
        if len(xs) == 1:
            l = xs[0]
            if listing_gone(l):
                cur = GONE_LABEL
            elif l["status"] == "unknown":
                cur = "Couldn't check this run"
            elif l.get("status_since") and l.get("status_since") == l.get("first_seen"):
                cur = f'{STATUS[l["status"]]} at every check since we started tracking it'
            elif l.get("status_since"):
                cur = f'{STATUS[l["status"]]} at every check since {time_tag(l["status_since"])}'
            else:
                cur = STATUS[l["status"]]
        else:
            cur = E(count_line(xs).capitalize())
        country = REGION_NAME.get(REGION.get(sid, ""), "")
        country_html = E(country)
        since_html = time_tag(since) if since else ""
        country_label = ' data-label="Country"' if country_html else ""
        since_label = ' data-label="Tracking since"' if since_html else ""
        rows.append(
            f'<tr><td>{E(xs[0]["store"])}</td>'
            f'<td{country_label}>{country_html}</td>'
            f'<td{since_label}>{since_html}</td>'
            f'<td data-label="Status">{cur}</td></tr>'
        )
    lo = names_by_shop(lsl)
    lo_html = f'<p class="muted small">Also linked, stock not checked: {E(names_and(lo))}.</p>' if lo else ""
    return (f'<section class="card" id="where"><h2>Where we track it</h2><div class="table-wrap"><table class="stock where-tracked">'
            f'<thead><tr><th>Shop</th><th>Country</th><th>Tracking since</th><th>Status</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>{lo_html}</section>')

def design_formats_html(ls):
    def tally(fn, missing):
        c = {}
        for l in ls:
            k = fn(l) or missing
            c[k] = c.get(k, 0) + 1
        return " · ".join(f"{E(k)} ({v})" for k, v in sorted(c.items(), key=lambda kv: (kv[0] == missing, -kv[1], kv[0])))
    rows = [("Type", tally(lambda l: l.get("type"), "not stated")),
            ("Size", tally(listing_size, "not stated")),
            ("Language named in the listing", tally(listing_language, "not named"))]
    lis = "".join(f"<li><strong>{k}:</strong> {v}</li>" for k, v in rows)
    return (f'<section class="card" id="formats"><h2>Formats and versions</h2>'
            f'<p class="muted small">From the {_plural(len(ls), "listing")} we track. Size and language come only from what each shop\'s own label or title says; each title is listed under Sources.</p>'
            f'<ul class="link-list">{lis}</ul></section>')

def design_related_html(d):
    fmt, same, ser = related_designs(d)
    def li(x):
        return f'<li><a href="{design_fname(x)}">{E(x["full"])}</a> <span class="muted small">· {E(count_line(design_listings(x)))}</span></li>'
    parts = []
    if fmt:
        parts.append(f'<h3>Same design, other formats</h3><ul class="link-list">{"".join(li(x) for x in fmt)}</ul>')
    if same:
        parts.append(f'<h3>More {E(ser)} designs we track</h3><ul class="link-list">{"".join(li(x) for x in same)}</ul>')
    return f'<section class="card" id="related"><h2>Related designs</h2>{"".join(parts)}<p class="muted small">Counts are from the same check as this page.</p></section>' if parts else ""

def design_versions_answer(ls, shops):
    """Short FAQ answer: listing count, then where the shop titles live. Titles stay in the table."""
    if not ls:
        return "None right now."
    n = len(ls)
    listing = "listing" if n == 1 else "listings"
    if shops == 1:
        return f"We track {n} {listing}. The table on this page lists the shop and the shop's own product title."
    return f"We track {n} {listing}. The table on this page lists each shop and that shop's own product title."

def design_extra_qa(d, ls):
    """Two FAQ answers from the change log. The second only when at least 2 restock/sell-out pairs exist."""
    evs = design_events(ls)
    buy = [l for l in ls if l["status"] in BUYABLE]
    run = fmt_et(stock["run_finished"])
    if buy:
        a = f"At the last check ({run}) it was in stock or on preorder at {names_and(names_by_shop(buy)).rstrip('.')}."
    else:
        out_ = [c for c in evs if c["from"] in BUYABLE]
        if out_:
            c = out_[-1]
            back = next((x for x in reversed(evs) if x["url"] == c["url"] and x["at"] < c["at"] and is_restock_event(x)), None)
            shop_now = next((l["store"] for l in ls if l["url"] == c["url"]), c["store"])
            a = (f"The last time we recorded it in stock or on preorder was at {shop_now}"
                 + (f", from {fmt_et(back['at'])}" if back else "")
                 + f" until {fmt_et(c['at'])}, when it was {_STATUS_LOW.get(c['to'], c['to'])}.")
        else:
            start = tracking_start(ls)
            a = f"We haven't recorded it in stock or on preorder at any shop we check since we started tracking it on {fmt_et(start)}."
    qa = [(f'When was {d["full"]} last in stock?', a)]
    pairs = restock_sellout_pairs(evs)
    if len(pairs) >= 2:
        mins = sorted(_minutes(x["at"], y["at"]) for x, y in pairs)
        qa.append((f'How fast does {d["full"]} sell out?',
                   f"The {len(pairs)} times we recorded it coming back and then selling out again, we recorded the sell-out {mins[0]} to {mins[-1]} minutes later. "
                   f"We check {CHECK_FREQ}, so a faster sell-out shows up at the next check."))
    return qa

# Design pages in the Dec 16 indexing batch. The stock sentence is the same answer the FAQ already gives.
ANSWER_LEAD_DESIGNS = {
    ("hobonichi-weeks-2027", "moomin-a-day-in-the-life-of-snufkin"),
    ("hobonichi-weeks-mega-2027", "candy-dream"),
    ("hobonichi-weeks-2027", "once-in-spring"),
    ("hobonichi-weeks-2027", "meteor-shower-in-the-light-blue-forest"),
    ("hobonichi-weeks-2027", "leather-forest-green"),
}

def design_answer_lead(d, ls):
    """One sentence of live stock for the indexing-batch design pages. Counts come from this run's listings."""
    if (d["parent"], d["slug"]) not in ANSWER_LEAD_DESIGNS or not ls:
        return ""
    when = time_tag(stock["run_finished"])
    checked = {l["store_id"] for l in ls if l["status"] != "unknown"}
    buy = {l["store_id"] for l in ls if l["status"] in BUYABLE}
    in_stock = {l["store_id"] for l in ls if l["status"] == "in_stock"}
    if not checked:
        return f"We couldn't check the shops that list it (checked {when}). "
    m = len(checked)
    if not buy:
        if any(l["status"] == "unknown" for l in ls):
            return f"No checked listing was in stock or on preorder. Other listings remain unverified (checked {when}). "
        return f"Not in stock or on preorder at any of the {m} shops we could check (checked {when}). "
    n = len(buy)
    if buy <= in_stock:
        word = "In stock"
    elif not in_stock:
        word = "On preorder"
    else:
        word = "In stock or on preorder"
    return f"{word} at {n} of {m} shops (checked {when}). "

def build_design(d, oe=None):
    parent = next(g for g in GROUPS if g["slug"] == d["parent"])
    ls = design_listings(d)
    lsl = link_listings(d["match"])
    pids = {id(x) for x in group_listings(parent)}
    if not all(id(l) in pids for l in ls):  # a design page must count only listings its parent tracker shows
        raise SystemExit(f"design page {design_fname(d)} has listings its parent tracker doesn't show")
    fname = design_fname(d)
    shops = len({l["store_id"] for l in ls})
    gone = [l for l in ls if listing_gone(l)]
    active = [l for l in ls if not listing_gone(l)]
    buy = [l for l in active if l["status"] in BUYABLE]
    unk = [l for l in active if l["status"] == "unknown"]
    run = stock["run_finished"]
    sec = g_sec(parent)
    ey = parent.get("eyebrow", "Hobonichi Techo 2027")
    h1 = f'{d["full"]} restock tracker'
    thanks = ('<p class="suggest">Thank you to our follower Angela for suggesting we track these restocks.</p>'
              if d["slug"] in {"nothing-to-hide-green", "nothing-to-hide-pink", "nothing-to-hide-yellow"} else "")
    buy_first = ""
    if ls:
        buy_names = names_and(names_by_shop(buy)) if buy else ""
        if buy:
            availability = ("In stock" if all(l["status"] == "in_stock" for l in buy) else
                            "On preorder" if all(l["status"] == "preorder" for l in buy) else "In stock or on preorder")
            buy_first = f'<p class="buy-decision"><strong>{availability} at {E(buy_names.rstrip("."))}.</strong> Confirm on the shop page before you buy.</p>'
        elif not active:
            buy_first = '<p class="buy-decision empty-unresolved">All listings are unavailable and under review.</p>'
        elif len(unk) == len(active):
            last_ok = max((l["last_successful_at"] for l in active if l.get("last_successful_at")),
                          key=dt.datetime.fromisoformat, default=None)
            history = f' Last successful observation: {time_tag(last_ok)}.' if last_ok else ""
            buy_first = (f'<p class="buy-decision empty-unresolved"><strong>Stock data is unavailable.</strong> '
                         f'We could not check this run.{history}</p>')
        elif not buy and any(l["status"] == "coming_soon" for l in ls):
            buy_first = ('<p class="buy-decision"><strong>Not yet on sale at some shops.</strong> '
                         'See the status of each listing below.</p>')
        elif not buy and not unk:
            watch = item_alert_button((design_canonical_ids(d) or [""])[0], d["full"]) if design_canonical_ids(d) else ""
            buy_first = (f'<div class="empty buy-decision"><p><strong>Sold out at every shop we could check.</strong> '
                         f'Add it to your watchlist or view other editions.</p>{watch}</div>')
        elif not buy:
            buy_first = ('<p class="buy-decision empty-unresolved"><strong>No shop we could check has it in stock.</strong> '
                         'Availability at the other shops is unknown.</p>')
    table = (f"""<section class="card group-sec" id="stock"{listings_attr(ls + lsl)}>
  <div class="section-head"><h2>Where to buy</h2><p class="muted small">{E(count_line(ls).capitalize())} · {checked_line(ls)}</p></div>
  {buy_first}
  {list_filter(ls + lsl, "Shop name", sort_products=False)}
  {sold_everywhere_html(ls)}
  {collapsed_status_table(ls, lsl, hint="Open a shop's name to go straight to its listing.")}
  {link_note(lsl)}
  <p class="muted small card-empty" hidden>Nothing on this page matches those filters.</p>
  {region_legend(l["store_id"] for l in ls)}
</section>""" if ls else f'<section class="card group-sec" id="stock"><h2>Stock by shop</h2><div class="empty"><p>No shop we check lists this design right now. See the <a href="{parent["slug"]}/">{E(parent["short"])} restock page</a> for everything we track.</p></div></section>')
    urls = {l["url"] for l in ls}
    rs = sorted([c for c in changes if c["url"] in urls and is_restock_event(c)],
                key=lambda c: c["at"], reverse=True)[:10]
    if rs:
        restock_html = f'<p class="muted small">{RESTOCK_APPROX_NOTE if d.get("restock_log") else RESTOCK_NOW_NOTE}</p>' + restock_feed(rs, feed_id=d["parent"] + "-" + d["slug"] + "-restocks")
    else:
        start = tracking_start(ls) if ls else stock["run_started"]
        restock_html = f'''<div class="empty"><p><strong>No restocks spotted yet.</strong> Tracking started {time_tag(start)}.
  A restock shows up here the moment a sold-out listing flips back to in stock or preorder between two checks.</p></div>'''
    # short FAQ, answered from this run's data
    names = lambda xs: ", ".join(names_by_shop(xs)) or "none"
    when = fmt_et(run)
    if not ls:
        a1 = f"At the last check ({when}) none of the shops we track listed it."
    elif not active:
        a1 = f"At the last check ({when}) all listings at {names(gone).rstrip('.')} were unavailable and under review."
    elif len(unk) == len(active):
        a1 = f"We don't know. At the last check ({when}) we couldn't verify stock for any active listing."
    else:
        chk = len({l["store_id"] for l in active if l["status"] != "unknown"})
        of = f"{nshops(chk)} we could check" if unk or gone else nshops(shops)
        if not buy:
            if unk:
                a1 = (f"We couldn't confirm availability at the last check ({when}). "
                      "None of the listings we could check was in stock or on preorder.")
            elif gone:
                a1 = f"No checked listing was in stock or on preorder at the last check ({when})."
            elif shops == 1:
                a1 = f"No. At the last check ({when}) {names(ls)} didn't have it in stock or on preorder."
            else:
                a1 = (f"Not at the shops we track. At the last check ({when}) none of the {of} had it in stock or on preorder." if chk > 1 else
                      f"Not at the shops we track. At the last check ({when}) the {'one shop we could check' if unk else 'one shop we track'} didn't have it in stock or on preorder.")
        elif shops > 1 and all(l["status"] == "preorder" for l in buy):
            a1 = f"On preorder at {names(buy).rstrip('.')} at the last check ({when}). No checked listing was in stock."
        elif shops == 1:
            avail = ("in stock" if any(l["status"] == "in_stock" for l in buy) else "on preorder")
            a1 = f"Yes, {avail} at {names(buy)} at the last check ({when}). Stock can change within minutes, so confirm on the shop's page."
        else:
            available = [l for l in buy if l["status"] == "in_stock"]
            preorders = [l for l in buy if l["status"] == "preorder"]
            a1 = f"Yes, at {len({l['store_id'] for l in available})} of {of} at the last check ({when}): {names(available).rstrip('.')}."
            if preorders:
                a1 += f" On preorder at {names(preorders).rstrip('.')}."
            a1 += " Stock can change within minutes, so confirm on the shop's page."
        if unk:
            a1 += (f" We couldn't check {nshops(len(unk), 'listing')} at {names(unk)} this run, so we don't know {'its' if len(unk) == 1 else 'their'} status."
                   if shops == 1 else f" We couldn't check {names(unk)} this run, so we don't know their status.")
    if gone and active:
        subject = "The listing" if len(gone) == 1 else "The listings"
        verb = "is" if len(gone) == 1 else "are"
        a1 += f" {subject} at {names(gone).rstrip('.')} {verb} unavailable and under review."
    a2 = (f"We track it at {shops} {'shop' if shops == 1 else 'shops'}: {names(ls).rstrip('.')}. Each name in the table above opens that shop's own listing."
          if ls else "No shop we check lists it right now.")
    if gone:
        a2 = f"We track it at {nshops(shops)}: {names(ls).rstrip('.')}. Unavailable listings are under review."
    lo = names_by_shop(lsl)
    if lo and ls:  # link-only rows are in the table and Store filter above, so the answer names them too
        one = len(lo) == 1
        who = lo[0] if one else ", ".join(lo[:-1]) + " and " + lo[-1]
        a2 += (f" We also link to {who} (link only, so check stock on the shop's page)." if one else
               f" We also link to {who} (links only, so check stock on each shop's page).")
    a_v = design_versions_answer(ls, shops)
    qa = [(f'Is {d["full"]} in stock?', a1),
          (f'Which sizes and versions of {d["full"]} do you track?', a_v),
          (f'Where can I buy {d["full"]}?', a2),
          *(design_extra_qa(d, ls) if ls else []),
          ("Can I get restock alerts?",
           f"Yes, sign up above. We'll email you a confirmation link; you aren't on the list until you click it. Once you confirm, you'll get free restock emails for the trackers you pick (Hobonichi, dot grid journals, limited-edition inks, everyday notebooks, Field Notes, Tomoe River planners), plus an occasional update when we add a tracker or release something new, not just {d['full']}. You can unsubscribe anytime.")]
    when_html = time_tag(run)
    faq_html = '<section class="card faq" id="faq"><h2>Questions</h2>' + "".join(
        f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a).replace(E(when), when_html, 1)}</p></details>' for q, a in qa) + "</section>"
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in qa]}
    sources = "".join(f'<li><a href="{E(l["url"])}" rel="noopener" target="_blank">{E(l["store"])}: {E(l.get("title") or l["label"])}</a></li>' for l in sorted(ls, key=lambda l: (shop_priority(l["store_id"]), l["store"].lower(), l.get("title") or l["label"])) if not listing_gone(l))
    extra_links = UNCHECKED_LINKS.get(d["parent"] + "/" + d["slug"], []) + [
        dict(store=l["store"], url=l["url"], note="Link to the shop's own page. We don't check this shop's stock.") for l in sorted(lsl, key=lambda l: (shop_priority(l["store_id"]), l["store"].lower()))]
    extra_html = ""
    if extra_links:
        items = "".join(
            f'<li><a href="{E(x["url"])}" rel="noopener" target="_blank">{E(x["store"])}</a> '
            f'<span class="muted small">{E(x["note"])}</span></li>' for x in extra_links)
        extra_html = f'<p class="muted small">Not checked</p><ul class="link-list">{items}</ul>'
    sources_html = f"""<section class="card" id="sources"><h2>Sources</h2>
  <p class="muted small">Statuses come from each shop's own public product page, read by our checker at the time shown. Each status links to the shop's own page, so you can confirm it there.</p>
  <ul class="link-list">{sources}</ul>{extra_html}</section>""" if ls or extra_links else ""
    sibs = "".join(f'<li><a href="{design_fname(x)}">{E(x["name"])}</a></li>' for x in designs_of(d["parent"]) if x is not d)
    others = (f'<li><a href="{parent["slug"]}/">All {E(parent["short"])} designs</a></li>' + sibs
              + (f'<li><a href="{HOBO_TRACKER}#tracker">Hobonichi tracker (every listing)</a></li>' if sec == "hobonichi" else f'<li><a href="{parent["slug"]}/#tracker">Every listing on the {E(parent["short"])} page</a></li>'))
    intro = (f'{design_answer_lead(d, active)}{E(design_about(d))} This page shows its stock at every shop we track, checked {CHECK_FREQ}. '
             f'For every design, see the <a href="{parent["slug"]}/">{E(parent["short"])} restock page</a>.')
    if d["slug"].startswith("leuchtturm1917-") and everyday_see_also():
        intro += " " + everyday_see_also(tag="")
    eyebrow_html = eyebrow(ey, nshops(shops), f"checked {CHECK_FREQ}")
    facts_html = hero_facts(ls) + unchecked_detail(ls)
    restock_card = f'<section class="card"><h2>Recent restocks</h2>{restock_html}</section>'
    enrich_html = (design_history_html(d, ls, parent) + design_where_html(ls, lsl) + design_formats_html(ls)
                   + design_related_html(d)) if ls else ""
    if not ls and lsl:
        # Every shop that lists this design is link-only (Notebook Therapy since Nov 23, 2026): no stock claim at all.
        lo_shops = names_and(names_by_shop(lsl))
        one = len({l["store_id"] for l in lsl}) == 1
        h1 = f'{d["full"]}: link only'
        eyebrow_html = eyebrow(ey, "link only", "stock not checked")
        intro = (f'{E(design_about(d))} We list it as a link only: we don\'t check its stock at {E(lo_shops)}, so no status is shown. '
                 f'Open the shop\'s page to see what it has. For the designs we do check, see the <a href="{parent["slug"]}/">{E(parent["short"])} restock page</a>.')
        facts_html = ""
        restock_card = ""
        enrich_html = ""
        table = (f'<section class="card group-sec" id="stock"{listings_attr(lsl)}><h2>Where to find it</h2>'
                 f'<p class="muted">Automatic stock alerts aren\'t available for link-only shops. Open the shop\'s page to check stock yourself.</p>'
                 f'{list_filter(lsl, "Shop name", sort_products=False)}'
                 f'{shop_table(link_status_rows(lsl), "Shops to check directly")}{link_note(lsl)}'
                 f'<p class="muted small card-empty" hidden>Nothing on this page matches those filters.</p></section>')
        lo_answer = (f"We don't check. {lo_shops} {'is' if one else 'are'} listed as {'a link only' if one else 'links only'}, so no status is shown. "
                     "Open the shop's page to see what it has.")
        qa = [(f'Is {d["full"]} in stock?', lo_answer),
              (f'Where can I buy {d["full"]}?', f"{lo_shops} {'sells' if one else 'sell'} it. The link above opens {'the shop' if one else 'each shop'}'s own page. We don't check {'its' if one else 'their'} stock.")]
        faq_html = '<section class="card faq" id="faq"><h2>Questions</h2>' + "".join(
            f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a)}</p></details>' for q, a in qa) + "</section>"
        faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in qa]}
        sources_html = f'<section class="card" id="sources"><h2>Shop links</h2>{extra_html}</section>' if extra_html else ""
    body = f"""
<div class="product-page">
{crumbs(*hub_trail(parent), (parent["slug"] + "/", parent["short"]), (fname, d["name"]))}
<section class="hero hero-compact">
  {eyebrow_html}
  <h1>{E(h1)}</h1>
  <p class="lede">{intro}</p>
  {thanks}
  {signup_for(section=sec, compact=True)}
  {design_item_alert_html(d)}
  {facts_html}
</section>
{restock_count_line_html(ls)}
<div class="layout">
  <div class="main-col">
    <div class="m-lead">{table}</div>
    {restock_card}
    {enrich_html}
    {faq_html}
    {sources_html}
  </div>
  <aside class="side-col">
    <section class="card"><p class="eyebrow">More restock pages</p><ul class="link-list">{others}</ul></section>
    {section_guides(sec)}
  </aside>
</div>
</div>"""
    items = listing_item_list(
        h1.replace(" restock tracker", "").replace(": link only", "") + (": listings we track" if ls or not lsl else ": shop links (stock not checked)"),
        sorted(ls, key=lambda l: l["store"]))
    title = design_seo_title(d)
    desc = design_seo_desc(d, shops)
    if not ls and lsl:
        title = f'{d["name"]} · link only'
        desc = f"{d['name']}: we list it as a link only and don't check its stock. Open the shop's own page to see what it has."[:DESC_LIMIT]
    breadcrumb = crumbs_ld(*hub_trail(parent), (parent["slug"] + "/", parent["short"]), (fname, d["name"]))
    # Link-only designs have no monitored offers. Keep the visible links and omit the empty list.
    schemas = (breadcrumb, items, faq_ld) if items["itemListElement"] else (breadcrumb, faq_ld)
    return fname, page(fname, title, desc, body, ld=schemas,
                       og_image=parent.get("og_image", OG_IMAGE), og_alt=parent.get("og_alt", OG_ALT), noindex=design_is_link_only(d))

def design_lastmod(d):
    ls = design_listings(d)
    return latest(*[l.get("status_since") for l in ls], *[l.get("first_seen") for l in ls], DESIGNS_LASTMOD, CONTENT_LASTMOD)

FAQ = [
    ("How often do you check the shops?",
     "About every 30 minutes. A scheduled job reads each shop's public product data, then rebuilds this site with what it found. "
     "Restock times and last-check times are written as Eastern Time. A browser that can read them shows your local time zone instead and names that zone. "
     "If it cannot, the Eastern Time label stays. Guide dates and the 2027 calendar dates stay as written."),
    ("Which shops do you check?",
     "We check {n} shops across all trackers. Hobonichi: {nh} shops, the official Hobonichi Online Store and independent stationery shops. {secs}. Each listing links to the shop's own page. {unchecked}"),
    ("What do you track?",
     "Hobonichi Techo 2027: the Original A6 and Cousin A5 books, the English Planner A6 book, HON, Weeks and Weeks Mega, and @@COVERS@@. {tracks} @@PENS@@"),
    ('What do "Not yet on sale" and "Couldn\'t check" mean?',
     '"Not yet on sale" means the shop has a preview page up but isn\'t taking orders yet. That\'s different from sold out. '
     '"Couldn\'t check" means our check failed, for example because the shop\'s site didn\'t respond, so we don\'t know. '
     "We show that instead of guessing whether it's in stock."),
    ("Do you sell planners?",
     "Yes, our own: we make planners and journals and sell them on our shop page ({shop}), printed on Amazon, as printable PDFs on Etsy, and as classroom printables on Teachers Pay Teachers. "
     "The stationery we track is sold by the shops themselves; we just link you to them. "),
    ("How do restock alerts work?",
     "Sign up with your email and we'll send a confirmation link. Once you confirm, you'll get free restock emails for the trackers you pick: Hobonichi, dot grid journals, limited-edition inks, everyday notebooks, Field Notes and Tomoe River planners. "
     "You choose Instant alerts (every restock right away, which can mean multiple emails per day when items drop) or Daily roundup (once-a-day evening roundup at 8:30 PM ET: a single email covering only the trackers you picked, with what's still in stock and what's already sold out). "
     "You can switch later from a link in a restock email. "
     "We also send an occasional update when we add a tracker or release something new. "
     "Ink restocks also show on the inks page. "
     "You can unsubscribe anytime."),
    ("Can I use alerts for reselling?",
     "No. Stationery Drop Watch is for people buying for their own use. Our {terms} prohibit using the site, its alerts or its data for reselling, scalping or bot purchasing."),
]

FAQ_TRACKS = {  # one sentence per live section for "What do you track?"
    "dotgrid": "Dot grid journals: {dg}, and Archer and Olive refills.{dg_lo}",
    "everyday": "Everyday notebooks: Leuchtturm1917, Rhodia, Archer and Olive, Hobonichi, Stalogy, Maruman Mnemosyne, Tomoe River, Sterling Ink, Aura Estelle, Wonderland 222, Nakabayashi Yu-Sari, Sakae Iroful and LIFE, and 2027 planners.",
    "fieldnotes": "On a separate Field Notes page: memo books, notebooks and planners.",
    "tomoe": "Indie Tomoe River planners: Sterling Ink, TAKE A NOTE, Aura Estelle and Wonderland 222.",
}

HOBO_NOTE_Q = "Where are launch dates and how restocks usually go?"
HOBO_NOTE = ('For launch dates and how restocks usually go, see the '
             '<a href="hobonichi-2027/">Hobonichi 2027 launch &amp; restock calendar</a>.')
TRACKER_FAQ = (
    ("What do the statuses mean?",
     "Statuses are exactly what each shop's public product data said at the time shown. Always confirm on the shop's page before you buy."),
    ('What do "Not yet on sale" and "Couldn\'t check" mean?',
     '"Not yet on sale" means the shop has a preview page up but isn\'t taking orders yet. "Couldn\'t check" means our check failed, so we don\'t know.'),
    ("Why don't you show prices?",
     "We don't show prices, because they change and differ by shop. Check the shop's page."),
)

def everyday_stock_faq():
    """Two stock questions for Everyday notebooks, answered from this run's listings. No hardcoded counts."""
    when = fmt_et(stock["run_finished"])
    stamp = time_tag(stock["run_finished"])

    def rows(cids):
        return [p for p in stock["products"] if p.get("canonical") in cids and section_of(p) == "everyday"]

    def answer(ls):
        checked = [l for l in ls if l["status"] != "unknown"]
        shops = {l["store_id"] for l in checked}
        inn = [l for l in checked if l["status"] == "in_stock"]
        pre = [l for l in checked if l["status"] == "preorder" and l["store_id"] not in {x["store_id"] for x in inn}]
        n, m = len({l["store_id"] for l in inn}), len(shops)
        if not m:
            plain = f"We couldn't check the shops that list it at the last check ({when})."
        elif n:
            plain = f"Yes, at {n} of {m} shops at the last check ({when}): {names_and(names_by_shop(inn))}."
            if pre:
                plain += f" On preorder, and not in stock, at {names_and(names_by_shop(pre))}."
        elif pre:
            plain = (f"Not in stock. On preorder at {len({l['store_id'] for l in pre})} of {m} shops "
                     f"at the last check ({when}): {names_and(names_by_shop(pre))}.")
        else:
            plain = f"No. At the last check ({when}) none of the {m} shops had it in stock or on preorder."
        if m and len(checked) != len(ls):
            if not n and not pre:
                plain = f"We couldn't confirm availability at the last check ({when}). No checked listing was in stock or on preorder."
            elif not n:
                plain = plain.replace("Not in stock.", "No checked listing was in stock.")
            plain += " Some listings could not be checked."
        return E(plain).replace(E(when), stamp, 1), plain

    out = []
    ruled = rows({"lt-hardcover-a5-ruled"})
    if ruled:
        html_a, plain = answer(ruled)
        out.append(("Is the Leuchtturm1917 Hardcover Medium (A5) ruled notebook in stock?", html_a, plain))
    webbies = rows({"rhodia-webbie-a5-lined", "rhodia-webbie-a5-blank"})
    if webbies:
        html_a, plain = answer(webbies)
        out.append(("Are Rhodia Classic Webnotebooks in stock?", html_a, plain))
    return out

def tracker_good_to_know(question, answer_html, extra=()):
    """The same three questions on every tracker, then that tracker's own note. All closed.
    extra is (question, html answer, plain answer) from live data, shown first."""
    plain = html.unescape(re.sub(r"<[^>]+>", "", answer_html))
    pairs = list(extra) + [(q, E(a), a) for q, a in TRACKER_FAQ] + [(question, answer_html, plain)]
    html_ = "".join(f'<details class="faq-item"><summary>{E(q)}</summary><p>{body}</p></details>' for q, body, _plain in pairs)
    ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain_a}} for q, _body, plain_a in pairs]}
    return f'<section class="card faq" id="faq"><h2>Good to know</h2>{html_}</section>', ld

def faq_block(only=None, sid="faq"):
    """only: questions to show, in that order. None shows the full list."""
    n = len({p["store_id"] for p in stock["products"]} | ({r["store_id"] for r in LINK_ROWS} if COUNT_LINK_ONLY_IN_SHOP_TOTALS else set()))
    # {shop} is a link in the page and the plain URL in the FAQ structured data
    # rstrip the coverage sentence so the ". " join does not add a second period after "shops."
    secs = ". ".join(f'{SECTIONS[k]["foot"]}: {N_SEC[k]} shops' + ((". " + dotgrid_where_checked().rstrip(".")) if k == "dotgrid" else "") for k in LIVE)
    if INK_LIVE:
        secs += f". Limited-edition inks: {N_INK} shops, each on the brand's own dealer list"
    secs += ". Some shops sell more than one brand, so they're counted once in the total"
    tracks = " ".join(FAQ_TRACKS[k] for k in LIVE) + ((" " + INK_FAQ_TRACK) if INK_LIVE else "")
    _cn = [p.get("canonical", "") for p in stock["products"]]
    _cv = {c for c in _cn if c.startswith(("cover-a6-", "cover-a5-", "weeks-cover-"))}
    _n6 = sum(c.startswith("cover-a6-") for c in _cv)
    _n5 = sum(c.startswith("cover-a5-") for c in _cv)
    _nw = sum(c.startswith("weeks-cover-") for c in _cv)
    covers_txt = f"{_n6} A6 covers, {_n5} A5 covers and {_nw} Weeks covers"
    # The Sailor x Pentel advent box (ink tracker) includes "limited edition writing instruments" (Yoseka's listing).
    pens_txt = ("We don't track pens on their own; the Sailor x Pentel advent box includes writing instruments."
                if INK_LIVE and any(r.get("ink_id") == "sailor-advent-2026" for r in INK_ROWS) else "We don't track pens.")
    if LAMY_LIVE:
        pens_txt += " Our Lamy release calendar lists special and limited edition pens, without stock checks."
    answers = []
    for q, a in FAQ:
        a = a.replace("@@COVERS@@", covers_txt).replace("@@PENS@@", pens_txt)
        if q == "Do you sell planners?" and shop_inserts_public():
            a = ("Yes, our own: we make planners, journals, and printable planner inserts, and sell them on our shop page ({shop}). "
                 "Printed books are on Amazon. Printable PDFs, including undated paper tip-ins, are on Etsy. "
                 "Classroom printables are on Teachers Pay Teachers. "
                 "The stationery we track is sold by the shops themselves; we just link you to them. ")
        answers.append((q, a))
    if only is None:
        pairs = answers
    else:
        by_q = dict(answers)
        pairs = [(q, by_q[q]) for q in only]
    unchecked = link_only_clause()
    # Keep the homepage FAQ under 1,000 characters: name the link-only maker, and leave the longer stock caveat to the shops answer.
    dg_lo = ""
    if dotgrid_link_only_clause():
        lo = [bare_shop_name(s["name"]) for s in DOTGRID_SHOPS if s.get("link_only")]
        dg_lo = f" {names_and(lo)} {'is' if len(lo) == 1 else 'are'} link only."
    qa = [(q, a.format(n=n, nh=N_HOBO, secs=secs, tracks=tracks.format(dg=dotgrid_checked_brand_names(), dg_lo=dg_lo), shop=url_for("shop/"), unchecked=unchecked, terms="Terms of Use (" + url_for("terms/") + "#prohibited-uses)"),
           E(a).format(n=n, nh=N_HOBO, secs=E(secs), tracks=E(tracks.format(dg=dotgrid_checked_brand_names(), dg_lo=dg_lo)), shop=f'<a href="shop/">{E(SHOP_NAME.lower())}</a>', unchecked=E(unchecked), terms='<a href="terms/#prohibited-uses">Terms of Use</a>')) for q, a in pairs]
    html_ = "".join(f"<details class=\"faq-item\"><summary>{E(q)}</summary><p>{h}</p></details>" for q, a, h in qa)
    ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a, h in qa]}
    return f'<section class="card faq" id="{sid}"><h2>Good to know</h2>{html_}</section>', ld

def hobo_design_nav():
    """Closed design-page list for the Hobonichi tracker, in the same slot as the other trackers."""
    links = []
    for g in GROUPS:
        if g_sec(g) != "hobonichi":
            continue
        for d in designs_of(g["slug"]):
            links.append(f'<li><a href="{design_fname(d)}">{E(d["name"])}</a></li>')
    if not links:
        return ""
    return (f'<details class="design-fold" id="by-product"><summary>Design pages ({len(links)})</summary>'
            f'<ul class="link-list">{"".join(links)}</ul></details>')

STATIC_LASTMOD = {"about/": PRINT_DROP_LASTMOD, "privacy/": "2026-12-31", "terms/": TERMS_UPDATED_ISO, "transparency/": TRANSPARENCY_LASTMOD, TPT_PAGE_PATH: TPT_PAGE_DATE, FOR_SHOPS_SLUG + "/": FOR_SHOPS_DATE}

def build_sitemap():
    home_mod = latest(*[p.get("status_since") for p in stock["products"]], *[c["at"] for c in changes], CONTENT_LASTMOD)
    urls = [(url_for("index.html"), home_mod), (url_for(HOBO_TRACKER), latest(*[p.get("status_since") for p in hobo_products()], *[c["at"] for c in changes], CONTENT_LASTMOD))]
    urls += [(url_for(g["slug"] + "/"), group_lastmod(g)) for g in GROUPS]
    if "everyday" in LIVE:
        g_everyday = next(g for g in GROUPS if g["slug"] == EVERYDAY_SLUG)
        everyday_ls = group_listings(g_everyday)
        for bid, slug, _name in EVERYDAY_BRAND_PAGES:
            rows = [l for l in everyday_ls if dotgrid_brand_of(l.get("canonical") or "") == bid]
            if rows:
                urls.append((url_for(EVERYDAY_SLUG + "/" + slug + "/"), brand_listings_lastmod(rows)))
    urls += [(url_for(design_fname(d)), design_lastmod(d)) for d in DESIGNS if not design_is_link_only(d)]
    if INK_LIVE:
        urls.append((url_for(INK_SLUG + "/"), ink_lastmod()))
        for bid, slug, _name in INK_BRAND_PAGES:
            rows = [r for r in INK_ROWS if r["brand"] == bid]
            if rows:
                urls.append((url_for(INK_SLUG + "/" + slug + "/"), brand_listings_lastmod(rows)))
    if LAMY_LIVE:
        urls.append((url_for(LAMY_SLUG + "/"), lamy_lastmod()))
    urls.append((url_for("hobonichi-2027/"), guide_modified(build_hobonichi)))  # same day as the visible "updated" line
    urls += [(url_for(f), d) for f, d in STATIC_LASTMOD.items()]
    urls += [(url_for(slug + "/"), TAKEDOWN_DATE) for slug in (TN_SLUG,)]  # the indexed takedown notices
    hobo_mod = latest(*[p.get("status_since") for p in hobo_products()], GUIDES_LASTMOD)
    urls += [(url_for(WTB_SLUG + "/"), latest(hobo_mod, CONTENT_LASTMOD)), (url_for(VS_SLUG + "/"), latest(GUIDES_LASTMOD, CONTENT_LASTMOD, guide_modified(build_vs))), (url_for(JAN_APR_SLUG + "/"), latest(JAN_APR_MODIFIED, guide_modified(build_january_april))), (url_for(JP_SLUG + "/"), latest(JP_PUBLISHED, guide_modified(build_japanese_edition))), (url_for(DG_GUIDE_SLUG + "/"), latest(*[p.get("status_since") for p in section_products("dotgrid")], DG_GUIDE_LASTMOD, CONTENT_LASTMOD, guide_modified(build_dotgrid_guide))), (url_for(GIFT_SLUG + "/"), latest(*[p.get("status_since") for k in GIFT_PICKS for p in gift_listings(k)], guide_modified(build_gift_guide))), (url_for(INKVENT_SLUG + "/"), latest(*[r.get("status_since") for r in INK_ROWS if r["brand"] == "diamine"], INKVENT_PUBLISHED, guide_modified(build_inkvent))), (url_for(XMAS_SLUG + "/"), latest(XMAS_PUBLISHED, guide_modified(build_christmas_cutoffs))), (url_for(FN_GUIDE_SLUG + "/"), latest(*[p.get("status_since") for p in section_products("fieldnotes")], FN_GUIDE_PUBLISHED, guide_modified(build_field_notes_guide))), (url_for(ADHD_GUIDE_SLUG + "/"), latest(ADHD_GUIDE_PUBLISHED, guide_modified(build_adhd_guide))), (url_for(ACW_SLUG + "/"), latest(ACW_PUBLISHED, guide_modified(build_after_christmas_watch))), (url_for("guides/"), latest(DG_GUIDE_LASTMOD, TAKEDOWN_DATE, CONTENT_LASTMOD, INKVENT_PUBLISHED, XMAS_PUBLISHED, FN_GUIDE_PUBLISHED, ADHD_GUIDE_PUBLISHED, ACW_PUBLISHED)), (url_for(REPORTS_SLUG + "/"), REPORT_NOV_PUBLISHED), (url_for(REPORT_NOV_SLUG + "/"), REPORT_NOV_PUBLISHED), (url_for("shop/"), shop_lastmod()), (url_for("follow/"), PRINT_DROP_LASTMOD), (url_for("contact/"), "2026-11-20"), (url_for(SOLDOUT_SLUG + "/"), latest(*[p.get("status_since") for p in stock["products"]], ink_lastmod(), CONTENT_LASTMOD))]
    urls += [(url_for(b["path"]), BOOK_PAGE_DATE) for b in BOOK_PAGES]
    def w3c(iso):
        """Every sitemap lastmod is a full W3C datetime, including dates that were stored as YYYY-MM-DD."""
        if len(iso) == 10:
            iso = iso + "T00:00:00+00:00"
        when = dt.datetime.fromisoformat(iso)
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    body = "".join(f"  <url><loc>{E(u)}</loc><lastmod>{w3c(m)}</lastmod></url>\n" for u, m in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}</urlset>\n'

def redirect_page(target):
    u = BASE + target
    c = u.split("#")[0]
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Moved: {E(u)}</title>
<meta name="robots" content="noindex">
<link rel="canonical" href="{E(c)}">
<meta http-equiv="refresh" content="0; url={E(u)}">
</head><body>
<p>This page moved to <a href="{E(u)}">{E(u)}</a>.</p>
<footer class="foot"><p class="muted">{independent_note()}</p></footer>
</body></html>
"""

ROBOTS = f"""# Stationery Drop Watch is for personal shopping only.
# Using this site or its data for reselling, bulk buying,
# or automated purchasing is not allowed.
# See {BASE}terms/#prohibited-uses
User-agent: *
Allow: /

Sitemap: {BASE}sitemap.xml
"""

def build_404():
    """Cloudflare Pages serves this for any unknown path, so every link is root-relative (see _page)."""
    hobo = "".join(f'<li><a href="{g["slug"]}/">{E(g["short"])}</a></li>' for g in GROUPS if g_sec(g) == "hobonichi")
    body = f"""
<article class="prose notfound">
{crumbs(("404.html", "Page not found"))}
{eyebrow("404", "page not found")}
<h1>This page sold out. Or it never existed.</h1>
<p class="lede">The link may be old or mistyped. Every tracker is still here and checked {CHECK_FREQ}.</p>
<p><a class="btn" href="{HOBO_TRACKER}">Go to the Hobonichi tracker</a> {" ".join([f'<a class="btn-ghost" href="{SECTIONS[k]["slug"]}/">{E(SECTIONS[k]["nav"])}</a>' for k in LIVE] + ([f'<a class="btn-ghost" href="{INK_SLUG}/">{E(INK_NAV)}</a>'] if INK_LIVE else []) + ([f'<a class="btn-ghost" href="{LAMY_SLUG}/">{E(LAMY_NAV)}</a>'] if LAMY_LIVE else []))}</p>
<section class="card"><h2>Restock pages</h2>
  <p class="eyebrow">Hobonichi Techo 2027</p><ul class="link-list"><li><a href="{HOBO_TRACKER}">Hobonichi tracker</a></li>{hobo}</ul>
{"".join(f'  <p class="eyebrow">{E(SECTIONS[k]["foot"])}</p><ul class="link-list"><li><a href="{SECTIONS[k]["slug"]}/">{E(SECTIONS[k]["nav"])}</a> <span class="muted small">· {E(shop_names(k))}</span></li></ul>' + chr(10) for k in LIVE)}{f'  <p class="eyebrow">Limited-edition fountain pen ink</p><ul class="link-list"><li><a href="{INK_SLUG}/">{E(INK_NAV)}</a> <span class="muted small">· {E(ink_shop_names())}</span></li></ul>' + chr(10) if INK_LIVE else ""}
  <p class="eyebrow">Guides</p><ul class="link-list">{"".join(f'<li><a href="{h}">{E(t)}</a></li>' for h, t in GUIDES)}</ul>
</section>
</article>"""
    return page("404.html", "Page not found",
                "This page doesn't exist. The link may be old or mistyped. Every restock tracker is linked here. Pick one below.", body, noindex=True)

# --- SEO guides (Hobonichi section) -------------------------------------------------------------
# Editorial pages. Every stock status on them comes from data/stock.json (rebuilt about every 30 minutes by the
# workflow); product facts come only from the sources listed on each page. No prices: the checker
# doesn't record them.
WTB_SLUG = "where-to-buy-hobonichi-2027"
VS_SLUG = "hobonichi-techo-vs-cousin-vs-weeks"
JAN_APR_SLUG = "hobonichi-january-start-vs-april-start"
JAN_APR_PUBLISHED = "2026-11-12"  # owner-approved publication date
JAN_APR_MODIFIED = "2026-11-19"  # official 2027 Spring launch date added from the shopping guide
DG_GUIDE_SLUG = "best-dot-grid-journals"
JP_SLUG = "hobonichi-japanese-edition-for-english-speakers"
HOBO_GUIDES = [(WTB_SLUG + "/", "Where to buy the Techo 2027"), (VS_SLUG + "/", "Techo vs Cousin vs Weeks"), (JAN_APR_SLUG + "/", "January-start vs April-start"), (JP_SLUG + "/", "April-start Japanese-edition Hobonichi"), ("hobonichi-2027/", "2027 launch & restock calendar")]
INKVENT_SLUG = "where-to-buy-diamine-inkvent-2026"
INKVENT_PUBLISHED = "2026-11-28"  # planned live date; move it if the PR merges later
XMAS_SLUG = "last-day-to-order-for-christmas-delivery-2026"
XMAS_LINK_THROUGH = dt.date(2026, 12, 24)  # the guide is for 2026 Christmas delivery; drop the promo line after Dec 24

def christmas_order_line(today=None):
    """Short link to the Christmas cutoff guide, through Dec 24, 2026 (America/Detroit)."""
    today = today or dt.datetime.now(DETROIT).date()
    if today > XMAS_LINK_THROUGH:
        return ""
    return f'<p class="small">Christmas delivery: <a href="{XMAS_SLUG}/">last day to order, shop by shop</a>.</p>'


# Post-Christmas switch (owner approved Dec 21, 2026; merge on Dec 26 after owner review).
# From Dec 26, 2026 (America/Detroit) the Christmas cutoff guide stays up as an archived 2026
# reference: a notice at the top links to the Hobonichi tracker and the January vs April guide,
# and the home, /guides/, llms.txt and search blurbs stop describing current cutoffs.
XMAS_ARCHIVE_FROM = dt.date(2026, 12, 26)
XMAS_ARCHIVE_BLURB = ("Archived 2026 reference: the shop and carrier last-order dates we recorded "
                     "for Christmas delivery 2026. The 2026 cutoffs have passed.")


def christmas_archived(today=None):
    """True from Dec 26, 2026 (America/Detroit), when the Christmas cutoff guide becomes an archive."""
    today = today or dt.datetime.now(DETROIT).date()
    return today >= XMAS_ARCHIVE_FROM


def christmas_archive_notice(today=None):
    """Notice at the top of the Christmas cutoff guide from Dec 26, 2026; empty before then."""
    if not christmas_archived(today):
        return ""
    return """<aside class="gift-note xmas-archive-notice" id="after-christmas" aria-label="After Christmas 2026">
  <p><strong>The 2026 Christmas shipping cutoffs have passed.</strong> We're keeping this page as an archived reference to the 2026 shop and carrier dates, so the dates below are no longer current. Shopping with a gift card? See the <a href="/hobonichi-restock-tracker/">Hobonichi restock tracker</a> for live restocks. Planning for a Spring or April start? See <a href="/hobonichi-january-start-vs-april-start/">Hobonichi January-start vs April-start</a>.</p>
</aside>
"""


def guide_blurb(h, today=None):
    """A guide's blurb on the home Guides card, /guides/, llms.txt and search."""
    if h == XMAS_SLUG + "/" and christmas_archived(today):
        return XMAS_ARCHIVE_BLURB
    return GUIDE_BLURBS[h]


FN_GUIDE_SLUG = "field-notes-quarterly-editions"
ACW_SLUG = "after-christmas-stationery-restock-watch"  # draft guide, Dec 2026
FN_GUIDE_PUBLISHED = "2026-12-13"  # planned live date; move it if the PR merges later
ADHD_GUIDE_SLUG = "adhd-neurodivergent-journals"
ADHD_GUIDE_PUBLISHED = "2026-12-23"  # planned live date; move it if the PR merges later
XMAS_PUBLISHED = "2026-12-01"  # planned live date; move it if the PR merges later
XMAS_CHECKED = "2026-12-24T07:19:00-05:00"  # Dec 24 7:19 AM ET morning refresh: shop and carrier pages reopened around this instant; go-live recheck was Dec 1, 8:10 AM ET
GUIDES = HOBO_GUIDES + [(DG_GUIDE_SLUG + "/", "Best dot grid journals compared"),
                        ("holiday-stationery-gift-guide-2026/", "Holiday gift guide 2026"),
                        (XMAS_SLUG + "/", "Christmas delivery order dates (2026)"),
                        (INKVENT_SLUG + "/", "Where to buy Diamine Inkvent 2026"),
                        (FN_GUIDE_SLUG + "/", "Field Notes Quarterly Editions and where to buy"),
                        (ADHD_GUIDE_SLUG + "/", "ADHD and neurodivergent journals"),
                        (ACW_SLUG + "/", "After-Christmas restock watch")]  # footer, /guides/, 404, related block; Hobonichi pages use HOBO_GUIDES
GUIDES_LASTMOD = "2026-10-29"
GIFT_PUBLISHED = "2026-11-20"  # PR #52 merged Fri Nov 20, 2026, 9:13 AM ET
DG_GUIDE_LASTMOD = "2026-11-20"  # STM Pro sizes, Leuchtturm formats, and TN wording (America/Detroit)
GUIDE_BLURBS = {WTB_SLUG + "/": "Which shops have each 2027 Original A6, Planner A6, Cousin A5, Weeks, Weeks Mega, HON and covers in stock right now, checked about every 30 minutes, plus tips for catching a restock.",
                VS_SLUG + "/": "Size, weight, daily vs weekly layout and pages for the three most popular Hobonichi books, from Hobonichi's own specs, and who each one suits.",
                JAN_APR_SLUG + "/": "Hobonichi's April-start (Spring) techo comes in fewer versions than the January-start edition and goes on sale on February 1.",
                JP_SLUG + "/": "April-start Hobonichi books come only in Japanese. What matches the English edition, what doesn't, and how people who don't read Japanese cope, from Hobonichi's own pages.",
                "hobonichi-2027/": "When the 2027 planners launched, the October wave, and when restocks usually land, with sources.",
                DG_GUIDE_SLUG + "/": "Archer and Olive vs Leuchtturm1917 vs Scribbles That Matter vs Notebook Therapy: paper gsm, pages, size and features from each maker's own page, with live stock where we check it.",
                "holiday-stationery-gift-guide-2026/": "Hobonichi, Leuchtturm1917, Archer and Olive and other dot grid gifts, each with live stock from our last check, plus planners and printables we make.",
                XMAS_SLUG + "/": "Last day to order for Christmas 2026: which tracked shops have posted a cutoff, and USPS, UPS and FedEx ship-by dates.",
                INKVENT_SLUG + "/": "Which shops have Diamine's 2026 Inkvent calendar and last year's Teal Edition 50 ml bottles right now, with what's inside and pen-care notes.",
                FN_GUIDE_SLUG + "/": "What a Field Notes Quarterly Edition is, the current Daybook, recent editions and which are still in shops, how the subscription works, and where to buy, with live stock.",
                ADHD_GUIDE_SLUG + "/": "Short, no-pressure guide to ADHD and neurodivergent journals: brain dumps, evening wind-downs, trackers and dot grid, plus why skipped days don't count."}  # last copy change on the guide pages (sitemap lastmod floor)
H_SRC = {  # official Hobonichi pages used for product facts
    "orig": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/ob27_jan_en/", "English Original Book A6 (2027), specifications"),
    "cousin": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/cb27_jan_en/", "English Cousin Book A5 (2027), specifications"),
    "weeks": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/wb27_colorsmblue/", "Weeks, Colors: Midnight Blue (2027), specifications"),
    "mega": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/wb27_m_tiecandy/", "Weeks Mega, Bow & Tie: Candy Dream (2027), specifications"),
    "g_orig": ("https://www.1101.com/store/techo/en/2027/all_about/original/", "Techo Type Guide: Original"),
    "g_cousin": ("https://www.1101.com/store/techo/en/2027/all_about/cousin/", "Techo Type Guide: Cousin"),
    "g_weeks": ("https://www.1101.com/store/techo/en/2027/all_about/weeks/", "Techo Type Guide: Weeks"),
    "shop": ("https://www.1101.com/store/techo/en/2027/pc/shopping_guide/", "Hobonichi Techo 2027 shopping guide"),
}

def design_links_block(sec="hobonichi", hx="h2"):
    """Design pages of one section (or every section with sec=None), for guides and the guides index."""
    def sec_of(d):
        return next(g_sec(g) for g in GROUPS if g["slug"] == d["parent"])
    items = "".join(f'<li><a href="{design_fname(d)}">{E(d["full"])}</a></li>' for d in DESIGNS if sec is None or sec_of(d) == sec)
    return f'<{hx}>Restock pages for single designs</{hx}><ul class="link-list">{items}</ul>' if items else ""

def design_index_block():
    """Every design page, grouped by family: the design-pages index on /guides/."""
    fam = [("hobonichi", "Hobonichi"), ("dotgrid", "Dot grid journals")]
    out = []
    for k, t in fam:
        ds = [d for d in DESIGNS if next(g_sec(g) for g in GROUPS if g["slug"] == d["parent"]) == k]
        if ds:
            out.append(f'<h3>{E(t)}</h3><ul class="link-list">' + "".join(
                f'<li><a href="{design_fname(d)}">{E(d["full"])}</a> <span class="muted small">· {E(count_line(design_listings(d)) if design_listings(d) or not link_listings(d["match"]) else "link only, stock not checked")}</span></li>' for d in ds) + "</ul>")
    return f'<section class="card" id="design-pages"><h2>Restock pages for single designs</h2><p class="muted small">{len(DESIGNS)} pages, one per planner or journal design we track. Counts come from the same checks as the trackers.</p>{"".join(out)}</section>'

def _fmt_head(icon, label):
    """Drawing above the column name. The label already names it, so the drawing is hidden from assistive tech."""
    return f'<span class="fmt-head"><span class="fmt-art">{icon}</span><span>{label}</span></span>'

def book_icon(kind):
    """Closed book at the same relative scale as the format guide: A6 smaller, A5 larger, Weeks tall and narrow."""
    w, h = {"a6": (99, 142), "a5": (142, 204), "weeks": (88, 182)}[kind]
    scale = 85 / 204
    dw, dh = round(w * scale), round(h * scale)
    spine = round(w * 0.12)
    return (f'<svg class="fmt-icon" style="--iw:{dw}px;--ih:{dh}px" viewBox="0 0 {w} {h}" width="{dw}" height="{dh}" aria-hidden="true" focusable="false">'
            f'<rect x="3" y="3" width="{w - 6}" height="{h - 6}" fill="#e9ddc5"/>'
            f'<rect x="3" y="3" width="{spine}" height="{h - 6}" fill="#c5baa0"/>'
            f'<rect x="3" y="3" width="{w - 6}" height="{h - 6}" fill="none" stroke="#699173" stroke-width="6"/>'
            f'</svg>')

def cover_icon(kind):
    """Leather cover with a dashed refill inside, sized from the maker's cover measurements."""
    height, width, fill = {
        "regular": (220, 120, "#b2522f"),
        "passport": (134, 98, "#5e7f62"),
        "card": (110, 75, "#d1992e"),
    }[kind]
    scale = 92 / 220
    dw, dh = round(width * scale), round(height * scale)
    # The real refill sits only a few millimetres inside the cover. At icon size that
    # line would fall on the edge, so the dash is inset enough to read as the refill.
    x, y = width * 0.14, height * 0.1
    rw, rh = width - 2 * x, height - 2 * y
    return (f'<svg class="fmt-icon" style="--iw:{dw}px;--ih:{dh}px" viewBox="0 0 {width} {height}" width="{dw}" height="{dh}" aria-hidden="true" focusable="false">'
            f'<rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="4" fill="{fill}"/>'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{rw:.1f}" height="{rh:.1f}" rx="2" fill="none" stroke="#f4efe4" stroke-width="4" stroke-dasharray="7 5"/>'
            f'</svg>')


def guides_block():
    return ('<section class="card"><p class="eyebrow">Guides</p><ul class="link-list">'
            + "".join(f'<li><a href="{h}">{E(t)}</a></li>' for h, t in HOBO_GUIDES) + "</ul></section>")

def section_guides(sec):
    """Guide links on a design page. Hobonichi keeps its guides; dot grid links its own."""
    if sec == "hobonichi":
        return guides_block()
    link = {"dotgrid": (DG_GUIDE_SLUG + "/", "Best dot grid journals compared")}.get(sec)
    if not link:
        return ""
    h, t = link
    return f'<section class="card"><p class="eyebrow">Guide</p><ul class="link-list"><li><a href="{h}">{E(t)}</a></li></ul></section>'

def _group(slug):
    return next(g for g in GROUPS if g["slug"] == slug)

def _buy_shops(ls):
    seen = {}
    for l in ls:
        if l["status"] in BUYABLE:
            seen.setdefault(l["store_id"], l["store"])
    return [seen[s] for s in sorted(seen, key=lambda s: (shop_priority(s), seen[s].casefold()))]

def _names(xs):
    xs = list(xs)
    return ", ".join(xs[:-1]) + " and " + xs[-1] if len(xs) > 1 else "".join(xs)

_EDITION_SUFFIX = re.compile(r" \((?:English|Japanese) edition\)$")

def _shop_item_name(l, canon):
    """Design name for one shop row. A row that is one edition of a two-edition official listing keeps its edition
    label, so the English and Japanese lines at the same shop never read the same (Dec 8, 2026)."""
    name = canon.get(l.get("canonical") or "") or l.get("title") or l["label"]
    m = _EDITION_SUFFIX.search(l.get("label") or "")
    return name + m.group(0) if m and not name.endswith(m.group(0)) else name

def _shop_table(ls, links=()):
    rank = {s["id"]: i for i, s in enumerate(stores["stores"])}
    canon = {c["id"]: c["label"] for c in stores["canonical"]}
    order = {"in_stock": 0, "preorder": 1, "coming_soon": 2, "sold_out": 3, "unknown": 4, "link_only": 5}
    by = {}
    for l in list(ls) + list(links):
        by.setdefault(l["store_id"], []).append(l)
    rows = []
    for sid in sorted(by, key=lambda s: (min(order[l["status"]] for l in by[s]), shop_priority(s), rank.get(s, 99))):
        items = "".join(
            f'<li>{listing_link(l["url"], _shop_item_name(l, canon), display_status(l))} '
            f'{status_badge(display_status(l))}</li>'
            for l in sorted(by[sid], key=lambda l: (order[l["status"]], l["label"])))
        rows.append(f'<tr><td>{E(by[sid][0]["store"])}{region_tag(sid)}</td><td><ul class="wtb-items">{items}</ul></td></tr>')
    return f'''<div class="table-wrap"><table class="stock"><thead><tr><th>Shop</th><th>What we track there · status at last check</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></div>'''

def build_where_to_buy():
    guide_updated(build_where_to_buy)  # template date; Article dateModified is the later of this and the stock check
    fname = WTB_SLUG + "/"
    hobo = hobo_products()
    groups = [g for g in GROUPS if g_sec(g) == "hobonichi"]
    last = time_tag(stock["run_finished"])
    quick, secs, formats = [], [], []
    for g in groups:
        ls = group_listings(g)
        if not ls:
            continue
        formats.append(g["short"])
        shops = len({l["store_id"] for l in ls})
        buy = _buy_shops(ls)
        quick.append(f'<li><a href="#{E(g["slug"])}">{E(g["short"])}</a>: in stock or on preorder at '
                     f'<strong>{len(buy)} of {shops}</strong> {"shop" if shops == 1 else "shops"} we track'
                     f'{" (" + E(_names(buy)) + ")" if 0 < len(buy) <= 4 else ""}.</li>')
        secs.append(f'''<details class="card group-fold" id="{E(g["slug"])}">
  <summary><h2 class="fam-name">{E(g["product"])}</h2><span class="fam-meta">{E(count_line(ls).capitalize())}</span></summary>
  <div class="group-body">
  {_shop_table(ls, link_listings(g["match"]))}
  <p class="small"><a href="{g["slug"]}/">Full {E(g["short"])} restock page</a> <span class="muted">· every listing, when it last changed, and recent restocks</span></p>
  </div>
</details>''')
    unchecked = listed_unchecked() + listed_link_only()
    not_checked = "".join(f'<li><a href="{E(n["url"])}" rel="noopener" target="_blank">{E(n["name"])}</a> <span class="muted">· {E(n["reason"] or "")}</span></li>' for n in unchecked)
    if len(unchecked) == 1:
        unchecked_head, unchecked_blurb = "Shop we list but can't check", "Its site blocks automated checks, so we link to it without a status."
    else:
        unchecked_head, unchecked_blurb = "Shops we list but don't check", "We link to these without a status. Some sites block automated checks, and some shops are link only for now."
    # Live, data-driven tip: products sold out at one shop we track while another shop has them.
    split = {}
    for l in hobo:
        if l.get("canonical"):
            split.setdefault(l["canonical"], set()).add(l["status"])
    n_split = sum(1 for s in split.values() if "sold_out" in s and s & set(BUYABLE))
    tip_split = (f" Right now, {n_split} of the products we track are sold out at one shop but still available at another." if n_split else "")
    n_buy_shops = len(_buy_shops(hobo))
    n_shops = len({l["store_id"] for l in hobo})
    format_list = names_and(formats)
    faq = [
        ("Where can I buy the Hobonichi Techo 2027?",
         f"At the official Hobonichi Online Store and at independent stationery shops. At our last check ({fmt_et(stock['run_finished'])}), "
         f"{n_buy_shops} of the {n_shops} shops we track had at least one 2027 Hobonichi item in stock or on preorder. This page lists them by book and edition."),
        ("Is the Hobonichi Techo 2027 sold out?",
         "It depends on the book, the cover design and the shop. A listing that's sold out at one shop is often still available at another, so check the tables on this page or the restock pages for each book."),
        ("Does Hobonichi send restock emails?",
         "Yes, on its own store: you can sign up for a restock notification email when a product is sold out. Hobonichi says the service covers the Hobonichi Techo and the Drawer Pouch only, not accessories, and that the email doesn't guarantee you'll be able to buy one."),
        ("Will sold-out 2027 books come back?",
         "Often, but not always. The Paper Mouse says almost all items have been restocked at least once after launch in past years, but it can't guarantee restocks."),
        ("How do I get told when something restocks?",
         "Sign up for Stationery Drop Watch alerts. We'll email you a confirmation link. Once you confirm, we send free restock emails for the trackers you pick (Hobonichi, dot grid journals, limited-edition inks, everyday notebooks, Field Notes and Tomoe River planners), plus an occasional update when we add a tracker or release something new. We check the shops about every 30 minutes. You can unsubscribe anytime."),
    ]
    checked_at = fmt_et(stock["run_finished"])
    faq_html = "".join(
        f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a).replace(E(checked_at), time_tag(stock["run_finished"]), 1)}</p></details>'
        for q, a in faq)
    body = f"""
<article class="prose guide">
{crumbs(("guides/", "Guides"), (fname, "Where to buy"))}
{eyebrow("Guide", "Hobonichi Techo 2027", f"live stock from {n_shops} shops")}
<h1>Where to buy the Hobonichi Techo 2027</h1>
<p class="lede">Right now, {n_buy_shops} of the {n_shops} shops we track have at least one 2027 Hobonichi item in stock or on preorder (last check {last}). Below is each edition, shop by shop: {E(format_list)}. Every status below is what the shop's own product data said at that check.</p>
{guide_meta_html("Hobonichi", "2026-10-29", guide_updated(build_where_to_buy), "", HOBO_TRACKER, "Hobonichi restock tracker")}
{christmas_order_line()}
{signup()}
    <section class="card" id="quick">
      <h2>Where can you buy the Hobonichi Techo 2027 right now?</h2>
      <ul>{"".join(quick)}</ul>
      <p class="muted small">"Not yet on sale" means a preview page is up but the shop isn't taking orders. "Couldn't check" means our check failed, so we don't know. Always confirm on the shop's page before you buy. We don't show prices; check the shop.</p>
    </section>
    {region_legend(l["store_id"] for l in hobo)}
    {"".join(secs)}
    <section class="card"><h2>{unchecked_head}</h2>
      <p class="muted small">{unchecked_blurb}</p>
      <ul>{not_checked}</ul></section>
    <section class="card" id="tips"><h2>How do you catch a Hobonichi restock?</h2>
      <ul>
        <li><strong>Check more than one shop.</strong> When one store sells out, another often still has it.{tip_split} The <a href="{HOBO_TRACKER}#tracker">full tracker</a> puts every shop side by side.</li>
        <li><strong>Watch for preorders.</strong> Restocks don't always show up as "in stock". At the October 1 wave, some shops took preorders for earlier sell-outs. We count preorders as available. <a href="hobonichi-2027/">See the 2027 calendar</a>.</li>
        <li><strong>Don't mistake "not yet on sale" for sold out.</strong> Shops put up preview pages before items go on sale.</li>
        <li><strong>Sign up at the official store too.</strong> Hobonichi's restock notification emails cover the Techo books and the Drawer Pouch, not accessories, and don't guarantee you'll get one <a href="#src-shop">[Hobonichi]</a>. Many independent shops offer their own restock sign-ups on product pages <a href="#src-pm">[Paper Mouse]</a>.</li>
        <li><strong>Get our alerts.</strong> We check about every 30 minutes and send free restock emails for the trackers you pick. <a href="#alerts">Sign up above</a>.</li>
      </ul>
    </section>
<h2>Which one should you get?</h2>
<p>Not sure between the A6 Original, the A5 Cousin and the slim Weeks? Read <a href="{VS_SLUG}/">Hobonichi Techo vs Cousin vs Weeks</a>: sizes, layouts and who each one suits, from Hobonichi's own specs.</p>

<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>

<h2>Sources</h2>
<ol class="sources">
  <li id="src-shop"><a href="{H_SRC['shop'][0]}" rel="noopener" target="_blank">{E(H_SRC['shop'][1])}</a>, Hobonichi (official). Restock notification emails.</li>
  <li id="src-pm"><a href="https://www.thepapermouse.com/pages/hobonichi-faq" rel="noopener" target="_blank">Hobonichi FAQ</a>, The Paper Mouse. Restock history (restocks not guaranteed; almost all items restocked at least once after launch in past years), product-page restock sign-ups.</li>
  <li>Stock statuses: each shop's public product data, read by our checker; see <a href="about/">how it works</a>.</li>
</ol>
{design_links_block()}
{related_block(fname)}
</article>"""
    art = {"@context": "https://schema.org", "@type": "Article", "headline": "Where to buy the Hobonichi Techo 2027",
           "datePublished": "2026-10-29", "dateModified": article_modified(build_where_to_buy, stock["run_finished"]), "url": url_for(fname), "image": OG_IMAGE,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}
    title = f"Where to buy Hobonichi Techo 2027: live stock at {n_shops} shops"
    if len(title) + len(TITLE_SUFFIX) > 62:
        title = "Where to buy Hobonichi Techo 2027: live stock"
    desc = f"Where to buy the Hobonichi Techo 2027: {format_list} at {n_shops} shops, checked {CHECK_FREQ}."
    return fname, page(fname, title, desc,
                       body, ld=(crumbs_ld(("guides/", "Guides"), (fname, "Where to buy the Hobonichi Techo 2027")), art, faq_ld))

def build_vs():
    fname = VS_SLUG + "/"
    def s(k, label=None):
        return f'<a href="#src-{k}">[{E(label or "Hobonichi")}]</a>'
    def avail(slug):
        ls = group_listings(_group(slug))
        b = _buy_shops(ls)
        return f'{len(b)} of {nshops(len({l["store_id"] for l in ls}))} we track · <a href="{slug}/">live stock</a>'
    rows = [
        ("Size", "A6: 148 × 105 × 15 mm (5.8 × 4.1 × 0.6 in)", "A5: 210 × 148 × 18 mm (8.3 × 5.8 × 0.7 in)", "Tall and slim: 188 × 94 × 10 mm (7.4 × 3.7 × 0.4 in)"),
        ("Weight", "About 195 g", "About 445 g", "About 134 g (Colors cover; varies by cover)"),
        ("Main layout", "One page per day", "One page per day, plus vertical weekly pages", "Weekly: the week on the left page, grid memo page on the right"),
        ("Daily pages", "377 (Jan 1 – Dec 31, 2027)", "377 (Jan 1 – Dec 31, 2027)", "None"),
        ("Weekly pages", "Not included", "106 (vertical timeline)", "114 (Nov 30, 2026 – Jan 2, 2028)"),
        ("Monthly calendar", "Dec 2026 – Mar 2028 (32 pages)", "Dec 2026 – Mar 2028 (32 pages)", "Dec 2026 – Mar 2028 (32 pages)"),
        ("Memo pages", "17", "6", "75 (Weeks Mega: 219)"),
        ("Total pages", "464", "544", "240 (Weeks Mega: 384)"),
        ("Grid", "3.7 mm", "3.7 mm", "3.55 mm"),
        ("Paper and binding", "Tomoe River paper, thread-stitched, opens flat", "Tomoe River paper, thread-stitched, opens flat", "Tomoe River paper, thread-stitched"),
        ("Cover", "Book is meant to go in a separate A6 cover", "Book is meant to go in a separate A5 (Cousin) cover", "Comes as a light hardcover book; Weeks covers are optional"),
        ("Editions", "English (Monday start); Japanese (Monday or Sunday start); Avec two-book set", "English and Japanese", "English and Japanese; Weeks Mega with extra memo pages"),
    ]
    rows_html = "".join(f"<tr><th scope=\"row\">{E(r[0])}</th><td>{E(r[1])}</td><td>{E(r[2])}</td><td>{E(r[3])}</td></tr>" for r in rows)
    rows_html += f'<tr><th scope="row">In stock now</th><td>{avail("hobonichi-techo-2027-original-a6")}</td><td>{avail("hobonichi-techo-2027-cousin-a5")}</td><td>{avail("hobonichi-weeks-2027")}<br><span class="muted small">Weeks Mega: {avail("hobonichi-weeks-mega-2027")}</span></td></tr>'
    faq = [
        ("What's the difference between the Hobonichi Techo Original and the Cousin?",
         "Size and weekly pages. Both have one page per day for 2027. The Original is A6 (148 × 105 mm, about 195 g) and has no weekly pages. The Cousin is A5 (210 × 148 mm, about 445 g) and adds 106 pages of vertical weekly spreads, according to Hobonichi's specifications."),
        ("Is the Hobonichi Weeks a daily planner?",
         "No. Weeks has a weekly layout: each spread shows the week on the left page and a grid memo page on the right. It has no daily pages, plus 75 memo pages at the back in the English edition (219 in Weeks Mega)."),
        ("Which Hobonichi is the most portable?",
         "Weeks. Hobonichi describes it as a slim, long wallet-sized planner: 188 × 94 × 10 mm and about 134 g for the Colors version."),
        ("Do I need a cover?",
         "For the Original and the Cousin, Hobonichi says the book is designed to be used with a cover, sold separately in matching sizes. Weeks comes as a light hardcover book, and Weeks covers are optional."),
        ("What paper do they use?",
         "All three use Tomoe River paper, which Hobonichi describes as thin, light and durable, holding ink well. Hobonichi notes some inks may bleed through or dry slowly, and suggests testing pens first."),
    ]
    faq_html = "".join(f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a)}</p></details>' for q, a in faq)
    src_items = "".join(f'<li id="src-{k}"><a href="{u}" rel="noopener" target="_blank">{E(t)}</a>, Hobonichi (official).</li>' for k, (u, t) in H_SRC.items() if k != "shop")
    upd = guide_updated(build_vs)
    draft = f"""
<article class="prose guide vs-page">
{crumbs(("guides/", "Guides"), (fname, "Techo vs Cousin vs Weeks"))}
{eyebrow("Guide", "Hobonichi Techo 2027", upd)}
<h1>Hobonichi Techo vs Cousin vs Weeks: which 2027 planner fits you?</h1>
<p class="lede">The three most popular Hobonichi books, the Techo Original A6, the Hobonichi Cousin planner (A5) and Weeks, differ in size, layout and how much you carry. Here's an honest side-by-side from Hobonichi's own 2027 specifications, with live stock for each.</p>
"""
    meta = guide_meta_html("Hobonichi", "2026-10-29", upd, draft + rows_html,
                           HOBO_TRACKER, "Hobonichi restock tracker")
    body = draft + meta + f"""
<p class="muted small">Need printable inserts in matching sizes? Make <a href="{PRINT_DROP_URL}" rel="noopener" target="_blank">custom planner pages</a> at The Print Drop.</p>
{signup()}

<h2>Which Hobonichi should you get: Original, Cousin or Weeks?</h2>
<ul>
  <li><strong>Original (A6)</strong>: one page per day in a paperback-size book. The classic. {s("g_orig")}</li>
  <li><strong>Cousin (A5)</strong>: one page per day with twice the page size, plus vertical weekly pages. Hobonichi says many people use it as a desk planner. {s("g_cousin")}</li>
  <li><strong>Weeks</strong>: a slim, wallet-size weekly planner with a memo page beside every week and extra memo pages at the back. Lightest of the three. {s("g_weeks")}</li>
</ul>

<h2>How do the Original, Cousin and Weeks compare?</h2>
<p class="muted small">2027 English, January-start books. Specs from Hobonichi's product pages {s("orig", "Original")} {s("cousin", "Cousin")} {s("weeks", "Weeks")} {s("mega", "Weeks Mega")}; Hobonichi says specifications may vary slightly.</p>
<div class="table-wrap"><table class="stock compare">
<thead><tr><th scope="col"><span class="sr-only">Detail</span></th><th>{_fmt_head(book_icon("a6"), "Original (A6)")}</th><th>{_fmt_head(book_icon("a5"), "Cousin (A5)")}</th><th>{_fmt_head(book_icon("weeks"), "Weeks")}</th></tr></thead>
<tbody>{rows_html}</tbody></table></div>
<p class="muted small">Stock counts are what each shop's product data said at our last check, {time_tag(stock['run_finished'])}.</p>

<h2>Who is each Hobonichi for?</h2>
<h3>Original (A6): a page a day you can carry</h3>
<p>Pick the Original if you want daily room to write, plan, sketch or paste in tickets, but still want something you can carry every day. Each day gets a full page with a to-do list and a 24-hour timetable {s("g_orig")}. The trade-off: there are no weekly pages, so week-at-a-glance planning happens on the monthly calendars. You'll also want a cover, since the book is designed to go in one.</p>
<p><a href="hobonichi-techo-2027-original-a6/">Live Original A6 stock</a> · <a href="hobonichi-techo-2027-covers/">A6 covers</a></p>
<h3>Hobonichi Cousin (A5): the most room</h3>
<p>Pick the Cousin if a daily page in A6 feels cramped. Hobonichi made it for people who wanted more space to write and paste, or who write in larger letters, and suggests it for work notes, a parenting diary, a shared journal, or a desk planner {s("g_cousin")} {s("cousin", "Cousin")}. It's the only one of the three with both daily pages and vertical weekly pages. The trade-off is weight: at about 445 g it's more than twice the Original, so it's less of an everyday carry.</p>
<p><a href="hobonichi-techo-2027-cousin-a5/">Live Cousin A5 stock</a> · <a href="hobonichi-techo-2027-covers/nothing-to-hide-pink/">A5 cover</a></p>
<h3>Weeks: light and weekly</h3>
<p>Pick Weeks if you plan by the week and mostly want your schedule and short notes with you. It's slim and light, and each weekly spread pairs the week with a grid memo page {s("g_weeks")}. Weeks books come as a light hardcover in many designs, so you don't need a separate cover {s("weeks", "Weeks")}. The trade-off: there's no daily page, so it isn't for long daily entries. If you want more blank pages, Weeks Mega has about three times the memo pages (219 in English) at the same height and width {s("mega", "Weeks Mega")}.</p>
<p><a href="hobonichi-weeks-2027/">Live Weeks stock</a> · <a href="hobonichi-weeks-mega-2027/">Weeks Mega</a></p>

<h2>Where can you buy the Original, Cousin and Weeks?</h2>
<p>Stock changes fast, and one shop is often sold out while another has it. See <a href="{WTB_SLUG}/">where to buy the Hobonichi Techo 2027</a> for every shop we track, edition by edition, or <a href="#alerts">sign up above</a> for free restock emails for the trackers you pick. You can unsubscribe anytime.</p>

<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>

<h2>Sources</h2>
<ol class="sources">{src_items}</ol>
<p class="muted small">Hobonichi makes other types too, such as the A5 and A6 HON. This guide covers only the three above.</p>
{design_links_block()}
{related_block(fname)}
</article>"""
    art = {"@context": "https://schema.org", "@type": "Article", "headline": "Hobonichi Techo vs Cousin vs Weeks: which 2027 planner fits you?",
           "datePublished": GUIDES_LASTMOD, "dateModified": guide_modified(build_vs), "url": url_for(fname), "image": OG_IMAGE,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}
    return fname, page(fname, "Hobonichi Techo vs Cousin vs Weeks (2027): sizes, layouts, who each suits · Stationery Drop Watch",
                       "Hobonichi Techo Original A6 vs Cousin A5 vs Weeks for 2027: size, weight, daily vs weekly layout, pages and paper from Hobonichi's specs, plus live stock.",
                       body, ld=(crumbs_ld(("guides/", "Guides"), (fname, "Hobonichi Techo vs Cousin vs Weeks")), art, faq_ld))


def build_january_april():
    """Owner-approved January-start vs April-start guide, published 2026-11-12. Body wording is the approved article."""
    fname = JAN_APR_SLUG + "/"
    title = "Hobonichi Techo January-start vs April-start: which one should you buy?"
    desc = ("Hobonichi's April-start (Spring) techo for 2027 goes on sale February 1, in fewer versions than January-start. "
            "Sold-out covers may restock then.")
    faq = [
        ("When does the April-start Hobonichi go on sale?",
         "February 1, 2027 at 11:00 AM Japan time on the official Hobonichi Store (9:00 PM ET on January 31). Other shops start at their own opening hours. Hobonichi has not published the Spring 2027 cover and book lineup yet."),
        ("When will the Hobonichi Techo 2028 go on sale?",
         "Hobonichi says it plans to move its sales date from September 1 to August 1, starting with the Hobonichi Techo 2028 lineup going on sale in 2027. The April-start Spring edition stays on February 1. Hobonichi hasn't announced the 2028 lineup schedule yet."),
        ("Is there an English April-start Hobonichi?",
         "No. April-start editions are Japanese only."),
        ("Is there an April-start Weeks Mega or Day-Free?",
         "No."),
    ]
    faq_html = "".join(f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a)}</p></details>' for q, a in faq)
    sources = [
        ("https://www.1101.com/store/techo/en/faq/articles/4889929315230.html", "April-start editions"),
        ("https://www.1101.com/store/techo/en/faq/articles/4889951964190.html", "Spring lineup guidance"),
        ("https://www.1101.com/store/techo/en/faq/articles/4889935445534.html", "sale schedule"),
        ("https://www.1101.com/store/techo/en/faq/articles/4889951953566.html", "Sunday-start editions"),
        ("https://www.1101.com/store/techo/en/2027/pc/shopping_guide/", "Hobonichi Techo 2027 shopping guide"),
        ("https://www.1101.com/store/techo/en/information/#JUw3PAxKW2", "Notice Regarding a Change in Release Date of the Hobonichi Techo 2028 (updated October 20, 2026)"),
        ("https://www.1101.com/store/techo/en/information/#JvVidWHMnG", "Important Notice for Customers Shipping to the EU: Regarding the Purchase of Paper Products (December 1, 2026)"),
    ]
    src_items = "".join(
        f'<li><a href="{u}" rel="noopener" target="_blank">{E(t)}</a>, Hobonichi (official).</li>' for u, t in sources)
    body = f"""
<article class="prose guide">
{crumbs(("guides/", "Guides"), (fname, "January-start vs April-start"))}
{eyebrow("Guide", "Hobonichi Techo", guide_updated(build_january_april))}
<h1>Hobonichi Techo January-start vs April-start</h1>
<p class="lede">Hobonichi offers January-start planners and April-start editions called "Spring". Not every book comes in both versions. Which one suits you depends on when you want to begin planning and which book you want.</p>
{guide_meta_html("Hobonichi", JAN_APR_PUBLISHED, guide_updated(build_january_april), "", HOBO_TRACKER, "Hobonichi restock tracker")}
<p class="muted small">Need printable inserts in matching sizes? Make <a href="{PRINT_DROP_URL}" rel="noopener" target="_blank">custom planner pages</a> at The Print Drop.</p>
{spring_signup()}

<h2>January-start vs April-start at a glance</h2>
<p class="muted small">April-start editions are Japanese-only. The Spring 2027 official Hobonichi Store launch is February 1, 2027 at 11:00 AM Japan time (January 31, 2027 at 9:00 PM ET). Other shops start at their own opening hours.</p>
{report_table(
    ("Detail", "January-start", "April-start (Spring)"),
    (("Books",
      "Original (A6), Cousin (A5), Weeks, English editions, Planner, Avec, HON, Day-Free, Weeks Mega, and 5-Year Techo",
      "Original (A6), Cousin (A5), and Weeks"),
     ("Language", "English and Japanese editions", "Japanese only"),
     ("Official Hobonichi Store launch",
      "September 1, 2026 at 11:00 AM Japan time (August 31, 2026 at 10:00 PM ET)",
      "February 1, 2027 at 11:00 AM Japan time (January 31, 2027 at 9:00 PM ET)")))}

<h2>Should you get a January-start or April-start Hobonichi?</h2>
<ul>
  <li><strong>Choose January-start</strong> if you want an English edition, the Planner, Avec, HON, Day-Free, Weeks Mega or a 5-Year Techo. None of these comes in an April-start edition.</li>
  <li><strong>Choose April-start</strong> if your year turns over in spring (school, a fiscal year, a new job) and you're happy with a <a href="{JP_SLUG}/">Japanese-edition Original (A6), Cousin (A5) or Weeks</a>.</li>
</ul>

<h2>Which books come in April-start, and which don't?</h2>
<p>Hobonichi's help center says the <strong>Original (A6), Cousin (A5) and Weeks</strong> have April-start editions, <strong>all in Japanese</strong>.</p>
<p>The help center says there are <strong>no April-start editions</strong> of:</p>
<ul>
  <li>English editions of the Original, Cousin and Weeks</li>
  <li>the Planner</li>
  <li>Avec (Original or Cousin)</li>
  <li>Weeks Mega</li>
  <li>HON</li>
  <li>Day-Free</li>
  <li>the 5-Year Techo and Large 5-Year Techo</li>
  <li>some special editions (it names the One Piece Original and the Moomin Weeks)</li>
</ul>

<h2>When does the April-start edition go on sale? (Not in April)</h2>
<p>Hobonichi's help center says the April-start Spring edition <strong>"goes on sale every year on February 1st"</strong>, starting at <strong>11:00 AM Japan time</strong> on the Hobonichi Store (9:00 PM Eastern on January 31). Other shops start selling when they open.</p>
<p>The <a href="https://www.1101.com/store/techo/en/2027/pc/shopping_guide/" rel="noopener" target="_blank">2027 shopping guide</a> confirms this year's official Hobonichi Store launch: February 1, 2027 at 11:00 AM Japan time (January 31, 2027 at 9:00 PM ET). Hobonichi has not published the Spring 2027 cover and book lineup yet. See the <a href="hobonichi-2027/">2027 calendar</a>.</p>

<h2>Is the Spring lineup the same as January's?</h2>
<p>Not exactly. Hobonichi says many January-start products are offered again in April-start, and <strong>"even if an item sells out in the January-start edition, it may be restocked for the April-start release."</strong> Some products are Spring-only, and the lineup can change depending on fabric availability.</p>
<p>Hobonichi says Spring 2027 paper products, including Techo books, cannot be shipped to the EU and won't be sold through Amazon or retailers there <a href="https://www.1101.com/store/techo/en/information/#JvVidWHMnG" rel="noopener" target="_blank">[Hobonichi]</a>.</p>
<p>So if a cover you wanted sold out in the fall, the Spring release is worth watching. Hobonichi doesn't promise it will come back.</p>

<h2>Which Hobonichi has a Sunday-start option?</h2>
<p>According to Hobonichi, the Sunday-start option is available only for the <strong>Japanese Original (A6)</strong>, in both January-start and April-start editions.</p>

<h2>How do you choose between January-start and April-start?</h2>
<ol>
  <li><strong>When does your year start?</strong> If it's January, choose January-start. If it's April (school, work, a fiscal year), choose Spring.</li>
  <li><strong>Do you need English?</strong> Then it's January-start only.</li>
  <li><strong>Which format?</strong> Pick the format first. Our <a href="{VS_SLUG}/">Original vs Cousin vs Weeks guide</a> explains the differences.</li>
  <li><strong>Waiting for a sold-out cover?</strong> It may come back in the Spring release, but it isn't guaranteed.</li>
</ol>

<h2>Related</h2>
<ul>
  <li><a href="{HOBO_TRACKER}">Hobonichi Techo 2027 restock tracker</a></li>
  <li><a href="{WTB_SLUG}/">Where to buy the Hobonichi Techo 2027</a></li>
  <li><a href="{VS_SLUG}/">Original vs Cousin vs Weeks</a></li>
  <li><a href="hobonichi-techo-2027-covers/">Hobonichi Techo 2027 covers</a></li>
</ul>

<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>

<h2>Sources</h2>
<p class="muted small">Help-center pages read Nov 7, 2026. The 2027 shopping guide is the source for this year's February 1 launch. The 2028 release-date notice and the EU notice were read Dec 8, 2026.</p>
<ol class="sources">{src_items}</ol>
{design_links_block()}
{related_block(fname)}
</article>"""
    headline = "Hobonichi Techo January-start vs April-start"
    art = {"@context": "https://schema.org", "@type": "Article", "headline": headline,
           "datePublished": JAN_APR_PUBLISHED, "dateModified": guide_modified(build_january_april), "url": url_for(fname), "image": OG_IMAGE,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}
    return fname, page(fname, title, desc, body,
                       ld=(crumbs_ld(("guides/", "Guides"), (fname, "January-start vs April-start")), art, faq_ld))


JP_PUBLISHED = "2026-12-10"  # planned live date (owner approves the page first); move it if the PR merges later
JP_CHECKED = "December 10, 2026"  # day every cited Hobonichi page was reopened for this guide


def build_japanese_edition():
    """Guide for English speakers who want an April-start Hobonichi (Japanese editions only).
    Every spec is from Hobonichi's 2027 January-start pages (no Spring 2027 pages exist yet). Opinions are labeled as what users say."""
    fname = JP_SLUG + "/"
    headline = "Using an April-start Japanese-edition Hobonichi if you don't read Japanese"
    title = "April-start Japanese Hobonichi, English guide"
    desc = ("Thinking about an April-start Hobonichi? The Original, Cousin and Weeks are Japanese only. "
            "What matches the English edition, and how non-readers cope.")
    HB = "https://www.1101.com/store/techo/en/"
    u_faq = HB + "faq/articles/4889929315230.html"
    u_sun = HB + "faq/articles/4889951953566.html"
    u_sale = HB + "faq/articles/4889935445534.html"
    u_eu = "https://help.1101.com/hc/en-us/articles/5845229409054"
    u_shop = HB + "2027/pc/shopping_guide/"
    u_orig = HB + "2027/all_about/original"
    u_ob_jp = HB + "2027/pc/detail_cover/ob27_jan"
    u_ob_en = HB + "2027/pc/detail_cover/ob27_jan_en"
    u_cb_jp = HB + "2027/pc/detail_cover/cb27_jan"
    u_cb_en = HB + "2027/pc/detail_cover/cb27_jan_en"
    u_wk = HB + "2027/pc/detail_cover/wb27_whitelinebk"
    u_cavec = HB + "2027/pc/detail_cover/cb27_avec/"
    r_all = "https://www.reddit.com/r/hobonichi/comments/1vyag29/any_nonjapanese_speakers_use_a_japanese_version/"
    r_acc = "https://www.reddit.com/r/hobonichi/comments/1ux4jp0/accidentally_ordered_the_japanese_version/"
    r_use = "https://www.reddit.com/r/hobonichi/comments/wzs50o/if_youre_using_the_japanese_version/"
    r_wk = "https://www.reddit.com/r/hobonichi/comments/1iugfti/is_using_japanese_weeks_hard_if_you_only_know_a/"
    y_vid = "https://www.youtube.com/watch?v=OCr6N6NjOGo"
    b_wad = "https://www.wellappointeddesk.com/2024/02/mid-year-replacement-hobonichi-april-start/"

    def a(u, t):
        return f'<a href="{u}" rel="noopener" target="_blank">{E(t)}</a>'

    BOTH = '<span class="badge preorder">Both January- and April-start</span>'
    APR = '<span class="badge coming_soon">April-start only</span>'

    faq = [
        ("Is there an English April-start Hobonichi?",
         "No. Hobonichi's help page says the Original (A6), Cousin (A5) and Weeks have April-start editions in Japanese. "
         "It lists the English Original, English Cousin and English Weeks among the books with no April-start edition."),
        ("When do the Spring 2027 April-start books go on sale?",
         "Hobonichi says the April-start edition goes on sale every year on February 1 at 11:00 AM Japan time on the Hobonichi Store. "
         "For 2027 that is 9:00 PM Eastern on Sunday, January 31. Other shops start at their own opening hours."),
        ("Is the Japanese edition the same size and paper as the English edition?",
         "On Hobonichi's 2027 January-start books, yes. The Japanese and English editions have the same size, page count, paper and grid. "
         "Hobonichi hasn't published Spring 2027 specs yet, and it says specifications may vary slightly."),
        ("How do I tell the weekday if it's printed in Japanese?",
         "Users suggest learning the seven weekday characters: 月 Monday, 火 Tuesday, 水 Wednesday, 木 Thursday, 金 Friday, 土 Saturday, 日 Sunday. "
         "Others write English weekday letters under them or check the small monthly calendar on the page. These tips come from users, not Hobonichi."),
        ("Do I need to read Japanese to use one?",
         "Hobonichi doesn't say. Its specs for the January-start Japanese books show the daily quotes are in Japanese, and list extras only the Japanese edition has: Japan's holidays, the old lunar calendar, rokuyo and solar terms. "
         "Many users who don't read Japanese say they use these books without trouble. That's their opinion, not Hobonichi's."),
        ("Can I buy the Spring 2027 books in the EU?",
         "Not from Hobonichi. Its December 1, 2026 notice says paper products in the Spring 2027 lineup, including techo books, cannot be shipped to the EU region. "
         "It also says they won't be sold through Amazon or at retail stores in the EU."),
        ("Is there a Sunday-start April edition?",
         "Hobonichi's help page on Sunday-start books lists a Japanese Original (A6) April-start edition. That page was last updated August 20, 2025, "
         "and Hobonichi hasn't published the Spring 2027 product pages, so check them when they appear. The Cousin and Weeks start on Monday."),
    ]
    faq_html = "".join(f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(ans)}</p></details>' for q, ans in faq)

    official = [
        (u_faq, "Is there a Hobonichi Techo that begins in April?", "help page, updated Aug 28, 2026"),
        (u_sun, "What are the types of techo that begin starting Sunday?", "help page, updated Aug 20, 2025"),
        (u_sale, "When will the April-start edition go on sale?", "help page"),
        (u_shop, "Hobonichi Techo 2027 shopping guide", "release dates, shipping, customs duties"),
        ("https://www.1101.com/store/techo/en/information/#Ob5V6v0Hrm", "Notice of shipping and inquiries during the New Year Holidays", "December 16, 2026"),
        (u_eu, "Notice for Customers Shipping to the EU: Regarding the Purchase of Paper Products", "December 1, 2026"),
        (u_orig, "Original type guide, 2027", "daily quotes, holidays, month-opening pages"),
        (u_ob_jp, "Japanese Original book page, 2027 January-start", "specifications"),
        (u_ob_en, "English Original book page, 2027 January-start", "specifications"),
        (u_cb_jp, "Japanese Cousin book page, 2027 January-start", "specifications"),
        (u_cb_en, "English Cousin book page, 2027 January-start", "specifications"),
        (u_wk, "Weeks book page, 2027 January-start (English and Japanese)", "specifications"),
        (u_cavec, "Japanese Cousin Avec book page, 2027 January-start", "language: Japanese"),
    ]
    opinion = [
        (r_all, "Reddit: Any non-Japanese speakers use a Japanese version?", "r/hobonichi"),
        (r_acc, "Reddit: Accidentally ordered the Japanese version", "r/hobonichi"),
        (r_use, "Reddit: If you're using the Japanese version", "r/hobonichi"),
        (r_wk, "Reddit: Is using Japanese Weeks hard if you only know a little Japanese?", "r/hobonichi"),
        (b_wad, "Mid-Year Replacement: Hobonichi April Start", "The Well-Appointed Desk, February 5, 2024"),
        (y_vid, "krystalogue's Hobonichi Weeks setup video", "YouTube"),
    ]
    off_items = "".join(f'<li>{a(u, t)}, {E(n)}. Hobonichi (official).</li>' for u, t, n in official)
    op_items = "".join(f'<li>{a(u, t)}, {E(n)}. User opinion.</li>' for u, t, n in opinion)

    body = f"""
<article class="prose guide">
{crumbs(("guides/", "Guides"), (fname, "Japanese-edition Hobonichi"))}
{eyebrow("Guide", "Hobonichi Techo", guide_updated(build_japanese_edition))}
<h1>{E(headline)}</h1>
<p class="lede">Thinking about an April-start Hobonichi? The April-start Original (A6), Cousin (A5) and Weeks come only as Japanese editions. You can still use one. A few parts of the book will be in Japanese, and this guide shows which parts, what people do about them, and when and where to buy.</p>
{guide_meta_html("Hobonichi", JP_PUBLISHED, guide_updated(build_japanese_edition), "", HOBO_TRACKER, "Hobonichi restock tracker")}
<p class="muted small">How to read this page: {APR} marks what applies only to the Spring (April-start) books, such as the launch, the formats and the EU notice. {BOTH} marks what applies to the Japanese edition whichever month it starts, such as the Japanese-language parts and the tips. Hobonichi's Spring 2027 pages aren't out, so the specs come from its January-start Japanese pages.</p>
{signup()}

<h2>The short answer</h2>
<ul>
  <li>{APR} <strong>April-start comes only in Japanese.</strong> There is no English April-start Original, Cousin or Weeks.</li>
  <li>{APR} <strong>Launch:</strong> February 1, 2027 at 11:00 AM Japan time, which is 9:00 PM Eastern on January 31.</li>
  <li>{BOTH} <strong>The basics match the English edition.</strong> On the January-start books, the Japanese and English editions have the same size, page count, paper and grid, and the Original and Cousin have the same price.</li>
  <li>{BOTH} <strong>The words differ.</strong> The daily quotes and many back pages are in Japanese, and only the Japanese edition lists Japan's holidays, the old lunar calendar, rokuyo and solar terms.</li>
</ul>

<section class="card" id="not-published">
<h2>Spring 2027 details not published yet</h2>
<p>Hobonichi hasn't posted the Spring 2027 (April-start) product pages, prices, covers or specs. Every spec on this page is from Hobonichi's <strong>2027 January-start</strong> books, the closest official numbers we have. The April-start books may differ. Last checked against Hobonichi's pages on {JP_CHECKED}.</p>
</section>

<h2>Which Hobonichi books come in April-start?</h2>
<p>{APR} Only the Japanese Original (A6), Cousin (A5) and Weeks come in April-start {a(u_faq, "[Hobonichi]")}. Our <a href="{JAN_APR_SLUG}/">January-start vs April-start guide</a> lists every book that doesn't.</p>

<h2>How is the Japanese edition different from the English edition?</h2>
<p class="muted small">{BOTH} These are Hobonichi's specs for the <strong>2027 January-start</strong> Japanese and English books. Spring 2027 specs aren't published yet. Hobonichi says specifications may vary slightly.</p>
<h3>Original (A6)</h3>
<p class="muted small">Sources: {a(u_ob_jp, "Japanese book page")}, {a(u_ob_en, "English book page")}, {a(u_orig, "type guide")}.</p>
<div class="table-wrap"><table class="stock">
<thead><tr><th scope="col"><span class="sr-only">Detail</span></th><th>Japanese edition</th><th>English edition</th></tr></thead>
<tbody>
<tr><th scope="row">Size and weight</th><td>148 × 105 × 15 mm, about 195 g</td><td>Same</td></tr>
<tr><th scope="row">Pages</th><td>464, with 377 daily pages</td><td>Same</td></tr>
<tr><th scope="row">Paper and binding</th><td>Tomoe River paper, thread-stitched</td><td>Same</td></tr>
<tr><th scope="row">Grid</th><td>3.7 mm (3.45 mm on monthly pages)</td><td>Same</td></tr>
<tr><th scope="row">Week start</th><td>Monday or Sunday</td><td>Monday only</td></tr>
<tr><th scope="row">Daily quotes</th><td>One per day, in Japanese</td><td>One per two-page spread, in English</td></tr>
<tr><th scope="row">Holidays</th><td>Japan's holidays, printed in large, light-ink letters on that day's page</td><td>No holidays listed, for any country</td></tr>
<tr><th scope="row">Old Japanese calendar</th><td>Old lunar date under each day's date and solar terms; rokuyo (traditional Japanese lunisolar calendar) on the monthly calendars</td><td>Not included</td></tr>
<tr><th scope="row">Start-of-month page</th><td>A seasonal compendium (foods in season, seasonal events)</td><td>A note-taking page called "Remember This"</td></tr>
<tr><th scope="row">Memo pages</th><td>15</td><td>17</td></tr>
<tr><th scope="row">Back-of-book pages that only this edition has</th><td>Solar Terms, Emergency Preparedness, Conversion Chart, Age Table, Useful Sign Language Phrases to Know</td><td>Hard-to-Translate Japanese Words, Words to Remember, 365 Days Check-Off Sheet, Looking Back at the Year 2027</td></tr>
</tbody></table></div>
<p>The layout is the same in both: a to-do list, a 24-hour timetable, a mini calendar and a different color for each month {a(u_orig, "[Hobonichi]")}. The Sunday-start option is for the Japanese Original only {a(u_ob_jp, "[Hobonichi]")} {a(u_sun, "[Hobonichi]")}.</p>

<h3>Cousin (A5)</h3>
<p class="muted small">Sources: {a(u_cb_jp, "Japanese book page")}, {a(u_cb_en, "English book page")}.</p>
<ul>
  <li><strong>The same in both:</strong> 210 × 148 × 18 mm, about 445 g, 544 pages, Tomoe River paper, 3.7 mm grid, Monday start, 106 weekly pages and 6 memo pages.</li>
  <li><strong>Japanese only:</strong> a quote on every daily page (the English edition has one per spread), Japanese holidays, the old lunar calendar, rokuyo and solar terms, and the Japanese back-of-book pages.</li>
</ul>

<h3>Weeks</h3>
<p class="muted small">Source: {a(u_wk, "Weeks book page, which lists both editions")}.</p>
<ul>
  <li><strong>The same in both:</strong> 186 × 95 × 11 mm, about 133 g, 240 pages, Tomoe River paper, 3.55 mm grid, Monday start, 114 weekly pages and one quote per week.</li>
  <li><strong>Different:</strong> the Japanese edition has 71 memo pages and lists rokuyo, solar terms and Japanese holidays. The English edition has 75 memo pages.</li>
</ul>

<h2>Can you use a Japanese Hobonichi if you don't read Japanese?</h2>
<p>{BOTH} Hobonichi's pages say the daily quotes are in Japanese and the Japanese start-of-month pages carry a seasonal compendium. They also list extras only the Japanese edition has: Japan's holidays, the old lunar calendar, rokuyo and solar terms, plus Japanese back-of-book pages. Hobonichi doesn't say how the weekday and month labels are written. Here's what users say, and it's opinion, not Hobonichi's word.</p>
<aside class="card" id="our-experience">
<p><strong>Our experience:</strong> the person who built Drop Watch and his partner both use a Cousin Avec, which comes only in Japanese {a(u_cavec, "[Hobonichi]")}, and they love it. Note that Avec is a January-start book. Hobonichi doesn't make an April-start Avec {a(u_faq, "[Hobonichi]")}.</p>
</aside>
<h3>What users say is easy</h3>
<ul>
  <li>One user with a Japanese April-start book says the month is in numbers and so is the date, so you still know where you are {a(r_all, "[Reddit]")}.</li>
  <li>Several users say the Japanese Weeks shows the days and months in English too {a(r_wk, "[Reddit]")} {a(r_all, "[Reddit]")}. A blogger said the same about April-start books in 2024 {a(b_wad, "[The Well-Appointed Desk]")}.</li>
  <li>Some users prefer not reading the quotes. They find English quotes distracting, and say they can scribble over the Japanese ones {a(r_acc, "[Reddit]")}.</li>
</ul>
<h3>What users say is harder</h3>
<ul>
  <li>Two users say the weekday on the A6's daily pages is shown in Japanese {a(r_use, "[Reddit]")} {a(r_all, "[Reddit]")}. One says they've learned to recognize most of the characters. The other calls it "seven kanji to memorise" and says that isn't a big deal.</li>
  <li>Quotes and back-of-book pages can't be read without translating them {a(r_all, "[Reddit]")}.</li>
  <li>One user calls the Japanese book "definitely usable" but says it feels like "only getting half the experience" {a(r_all, "[Reddit]")}.</li>
</ul>
<p>Reports differ on which labels are in English, and they differ by book. Check the Spring 2027 product pages when Hobonichi posts them.</p>

<h2>How do people who don't read Japanese use one?</h2>
<p class="muted small">{BOTH} None of these tips come from Hobonichi. Each is what users say, with a link to where they said it.</p>
<ul>
  <li><strong>Learn the seven weekday characters.</strong> A Reddit user posted this list: 月 Monday, 火 Tuesday, 水 Wednesday, 木 Thursday, 金 Friday, 土 Saturday, 日 Sunday {a(r_acc, "[Reddit]")}.</li>
  <li><strong>Write English weekday letters under the characters.</strong> One user wrote "M T W R F Sa Su" under the Japanese character in an A6, a month or two at a time {a(r_use, "[Reddit]")}.</li>
  <li><strong>Use the mini calendar.</strong> One user used the small monthly calendar at the bottom of the page to tell the weekday {a(r_use, "[Reddit]")}.</li>
  <li><strong>Translate with your phone camera.</strong> Users name the Google Translate camera, Google Lens and DeepL for quotes and back pages {a(r_wk, "[Reddit]")} {a(r_all, "[Reddit]")}.</li>
  <li><strong>Decorate the quote area.</strong> One user decorates the quote space with washi tape {a(r_all, "[Reddit]")}. Another scribbles over the Japanese quotes {a(r_acc, "[Reddit]")}.</li>
  <li><strong>Cover the Japanese holiday list.</strong> A YouTuber with a Japanese Weeks covers it and writes in her own dates {a(y_vid, "[YouTube]")}.</li>
  <li><strong>A caution on stickers.</strong> One user warned that putting stickers on every page made lumps in the book within about two weeks {a(r_use, "[Reddit]")}.</li>
</ul>

<h2>When and where can you buy an April-start Hobonichi?</h2>
<h3>April-start only</h3>
<ul>
  <li><strong>Launch:</strong> February 1, 2027 at 11:00 AM Japan time on the Hobonichi Store (<strong>9:00 PM Eastern on Sunday, January 31</strong>) {a(u_shop, "[Hobonichi]")}.</li>
  <li><strong>Other shops:</strong> Hobonichi says sales at other stores begin at each store's opening hours {a(u_sale, "[Hobonichi]")}. We haven't found any shop listing Spring 2027 books yet, so we have no shop links for them.</li>
  <li><strong>The EU limit:</strong> Hobonichi says Spring 2027 paper products, including techo books, can't be shipped to the EU region, which its notice says includes Northern Ireland {a(u_eu, "[Hobonichi]")}.</li>
</ul>
<h3>Good for both January- and April-start orders</h3>
<ul>
  <li><strong>Shipping from the Hobonichi Store:</strong> international orders go by FedEx, to places FedEx serves. The shipping fee shows on the final confirmation screen before you pay. Most items ship within 1 to 3 business days of the order, and right after a new release it can take up to 10 business days {a(u_shop, "[Hobonichi]")}. From December 26, 2026 to January 5, 2027 Japan time, the Hobonichi Store is closed for the year-end and New Year holidays. Orders for items in stock are still accepted during that closure. The shipping and inquiry schedule is in Hobonichi's December 16, 2026 notice {a("https://www.1101.com/store/techo/en/information/#Ob5V6v0Hrm", "[Hobonichi]")} and on the <a href="hobonichi-2027/#ordering-direct">2027 calendar</a>.</li>
  <li><strong>Customs duties and import taxes:</strong> depending on your country, they're paid at checkout, paid to the carrier on delivery, or you pick one at checkout. The checkout page shows which applies {a(u_shop, "[Hobonichi]")}.</li>
</ul>
<p>Our <a href="{WTB_SLUG}/">where-to-buy guide</a> covers the 2027 January-start books and the <a href="{HOBO_TRACKER}">Hobonichi restock tracker</a> shows live stock. For dates, see the <a href="hobonichi-2027/">2027 launch and restock calendar</a>.</p>

<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>

<h2>Related guides</h2>
<ul>
  <li><a href="{JAN_APR_SLUG}/">January-start vs April-start</a></li>
  <li><a href="{VS_SLUG}/">Original vs Cousin vs Weeks</a></li>
  <li><a href="{WTB_SLUG}/">Where to buy the Hobonichi Techo 2027</a></li>
  <li><a href="hobonichi-2027/">2027 launch and restock calendar</a></li>
</ul>

<h2>Sources</h2>
<p class="muted small">Hobonichi's pages were reopened on {JP_CHECKED}. Hobonichi hasn't published Spring 2027 product pages, so no source here covers Spring 2027 specs or prices.</p>
<h3>From Hobonichi</h3>
<ol class="sources">{off_items}</ol>
<h3>User opinions</h3>
<ol class="sources">{op_items}</ol>
{design_links_block()}
{related_block(fname)}
</article>"""
    art = {"@context": "https://schema.org", "@type": "Article", "headline": headline,
           "datePublished": JP_PUBLISHED, "dateModified": guide_modified(build_japanese_edition), "url": url_for(fname), "image": OG_IMAGE,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": ans}} for q, ans in faq]}
    return fname, page(fname, title, desc, body,
                       ld=(crumbs_ld(("guides/", "Guides"), (fname, "Japanese-edition Hobonichi")), art, faq_ld), og_type="article")


DG_SRC = {  # each maker's own product page; STM Pro sizes rechecked Nov 20, 2026. Every spec cites one of these.
    "ao": ("https://www.archerandolive.com/products/songbird-in-blue", "Songbird in Blue notebook", "Archer and Olive"),
    "ao2": ("https://www.archerandolive.com/products/storybook-in-navy-books", "Storybook in Navy notebook", "Archer and Olive"),
    "lt": ("https://www.leuchtturm1917.us/products/hardcover-notebook", "Hardcover Notebook", "Leuchtturm1917"),
    "lt120": ("https://www.leuchtturm1917.us/products/120g-edition", "Notebook Medium (A5), 120G", "Leuchtturm1917"),
    "stm": ("https://scribblesthatmatter.com/products/dotted-journal-pro", "Dotted Journal Pro", "Scribbles That Matter"),
    "stm2": ("https://scribblesthatmatter.com/products/dotted-journal-iconic", "Dotted Journal Iconic", "Scribbles That Matter"),
    "nt": ("https://notebooktherapy.com/products/notebooktherapy-tsuki-bullet-journal", "Tsuki 160GSM dot grid journal", "Notebook Therapy"),
}
DG_COLS = [  # (column heading, store_id, canonicals whose live stock fills the column)
    ("Archer and Olive A5 dot grid", "archerolive", ("ao-storybook-navy", "ao-songbird-blue", "ao-majestic-skies", "ao-apothecary-shelf")),
    ("Leuchtturm1917 Hardcover Medium (A5) dotted", "leuchtturm-us", ("lt-hardcover-a5", "lt-120g-a5")),
    ("Scribbles That Matter Dotted Journal Pro", "scribbles", ("stm-pro", "stm-iconic")),
    ("Notebook Therapy Tsuki 160GSM", "notebooktherapy", ("nt-tsuki-160",)),
]
# How many distinct designs to show before the Archer and Olive disclosure (owner, Dec 15, 2026).
AO_STOCK_PREVIEW = 3

def in_stock_names(store_id, labels):
    """The 'In stock:' line under a compare-table count.

    Archer and Olive's column is one long semicolon-separated list of versions. Show one
    version from each of the first few designs, and keep every version in a native
    <details> so the full list stays in the HTML. The other columns keep the one-line list.
    """
    if not labels:
        return ""
    full = "; ".join(labels)
    def span(names):
        return f'<span class="muted small">In stock: {E(names)}</span>'
    if store_id != "archerolive":
        return "<br>" + span(full)
    reps, seen = [], set()
    for label in labels:
        design = label.split(" · ", 1)[0]
        if design in seen:
            continue
        seen.add(design)
        reps.append(label)
        if len(reps) == AO_STOCK_PREVIEW:
            break
    if len(reps) >= len(labels):
        return "<br>" + span(full)
    summary = f"Show all {len(labels)} in-stock versions"
    return ("<br>" + span("; ".join(reps))
            + f'<details><summary class="muted small">{E(summary)}</summary>{span(full)}</details>')

def build_dotgrid_guide():
    fname = DG_GUIDE_SLUG + "/"
    title = "Best dot grid journals compared: Archer and Olive vs Leuchtturm1917 vs Scribbles That Matter vs Notebook Therapy"
    desc = ("Dot grid journals compared: paper weight (gsm), pages, size and features for Archer and Olive, Leuchtturm1917, "
            "Scribbles That Matter and Notebook Therapy, from each maker's page, plus live stock.")
    dg = section_products("dotgrid")
    def s(k):
        return f'<a href="#src-{k}">[{E(DG_SRC[k][2])}]</a>'
    def col_ls(store_id):  # same scope as the tracker: every dot grid listing at that shop
        return [p for p in dg if p["store_id"] == store_id]
    # Build check: the guide's counts must come from exactly the tracker's listings.
    dg_group = next(g for g in GROUPS if g["slug"] == DOTGRID_SLUG.rstrip("/"))
    trk = group_listings(dg_group)
    maker_ids = {sid for _, sid, _ in DG_COLS}
    guide_ls = [p for _, sid, _ in DG_COLS for p in col_ls(sid)]
    maker_ls = [p for p in dg if p["store_id"] in maker_ids]
    # Each column is that maker's own shop. Other shops can sell the same notebooks, so the
    # four columns are the maker listings only, and the tracker total is every shop.
    if sorted(map(id, guide_ls)) != sorted(map(id, maker_ls)) or count_line(trk) != count_line(dg) or len(trk) != len(dg):
        raise SystemExit(f"dot grid guide counts differ from tracker: makers {count_line(guide_ls)!r}, tracker {count_line(trk)!r}")
    dg_total = count_line(guide_ls)
    dg_all = count_line(trk)
    jump = {sid: canons[0] for _, sid, canons in DG_COLS}  # tracker section ids are the canonical ids
    link_only_ids = {x["id"] for x in stores["stores"] if x.get("link_only")}
    def avail(store_id, canons):
        ls = col_ls(store_id)
        if store_id in link_only_ids:  # not checked: no stock claim, just where to find the listings
            return f'Link only: we don\'t check this shop\'s stock · <a href="{DOTGRID_SLUG}/#{jump[store_id]}">listings</a>'
        if not ls:
            return f'<a href="{DOTGRID_SLUG}/#{jump[store_id]}">Live stock</a>'
        buy = [l["label"] for l in ls if l["status"] in BUYABLE]
        return (f'<strong>{len(buy)} of {len(ls)}</strong> versions we track · '
                f'<a href="{DOTGRID_SLUG}/#{jump[store_id]}">live stock</a>{in_stock_names(store_id, buy)}')
    if "notebooktherapy" in link_only_ids:
        nt_link = (f'<p><a href="{DOTGRID_SLUG}/#{jump["notebooktherapy"]}">Notebook Therapy on the tracker</a> '
                   f'<span class="muted small">(link only: we don\'t check its stock, so no status is shown)</span></p>')
    else:
        nt_link = f'<p><a href="{DOTGRID_SLUG}/#{jump["notebooktherapy"]}">Live Notebook Therapy stock</a></p>'
    checked_makers = [bare_shop_name(x["name"]) for x in DOTGRID_SHOPS if not x.get("link_only")]
    unchecked_makers = [bare_shop_name(x["name"]) for x in DOTGRID_SHOPS if x.get("link_only")]
    where_buy = (f'Our <a href="{DOTGRID_SLUG}/">dot grid journal tracker</a> checks '
                 + (f"each one at the maker's own shop {CHECK_FREQ}." if not unchecked_makers else
                    f"{names_and(checked_makers)} at each maker's own shop {CHECK_FREQ}. "
                    f"{names_and(unchecked_makers)} {'is' if len(unchecked_makers) == 1 else 'are'} listed as a link only: we don't check {'its' if len(unchecked_makers) == 1 else 'their'} stock."))
    na = "Not listed on the product page"
    rows = [  # (row, A&O, Leuchtturm1917, Scribbles That Matter, Notebook Therapy), each cell (text, source keys)
        ("Paper weight", ("160gsm (Storybook also comes in kraft dot grid, 150gsm)", "ao ao2"), ("80 g/m² (the 120G edition is 120 gsm)", "lt lt120"),
         ("160gsm or 120gsm, your choice", "stm"), ("160 GSM", "nt")),
        ("Pages", ("192 (A5)", "ao ao2"), ("251 numbered pages (120G edition: 203)", "lt lt120"), (na, "stm"), ("128, with gilded edges", "nt")),
        ("Size", ('A5: 5.75 × 8.25 in', "ao"), ("Medium (A5): 5.71 × 8.27 in", "lt"),
         ("A5: 5.75 × 8.5 in (14.5 × 21 cm); B5: 7 × 10 in; B6: 5 × 7 in (from STM's size chart)", "stm"), ("135 × 195 mm", "nt")),
        ("Dot grid", ("Dot grid (spacing not listed)", "ao"), ("Dots 5 mm apart", "lt"), ("5 mm dot grid", "stm"), ("5 mm, light grey dots", "nt")),
        ("Paper color", ("White, kraft or ivory dot grid (Storybook)", "ao2"), ("Slightly chamois-colored", "lt"), ("Bright white", "stm"), ("Bright white", "nt")),
        ("Cover", ("Vegan leather (hard or soft not listed)", "ao"), ("Hardcover; softcover also sold", "lt"), ("Vegan leather hardcover", "stm"), ("Vegan leather (hard or soft not listed)", "nt")),
        ("Lays flat", ("Yes, lay-flat binding", "ao"), ("Yes, thread-bound, opens flat", "lt"), ("Yes, lay-flat binding", "stm"), ("Yes, 180° lay flat", "nt")),
        ("Page numbers and index", (na, "ao"), ("Numbered pages and a blank table of contents", "lt"), ("Numbered pages, index, key and pen test page", "stm"), (na, "nt")),
        ("Bookmarks", (na, "ao"), ("Two page markers", "lt"), ("Two ribbon bookmarks", "stm"), (na, "nt")),
        ("Extras", (na, "ao"), ("Gusseted pocket, elastic band, 8 perforated sheets, stickers", "lt"),
         ("Back pocket, elastic, pen loop; comes with a 0.7 mm fineliner, layout guide and box", "stm"), ("Back pocket with a sticker sheet, elastic band", "nt")),
        ("Other sizes", ("B5, 8x8 square, B6, TN, Pocket and Letter (Songbird)", "ao"),
         ("Pocket (A6), Paperback (B6+), Medium (A5), Composition (B5), Master Slim (A4+) and Master (A4+)", "lt"),
         ("B5 (160gsm or 120gsm) and B6 (120gsm only)", "stm"), ("None listed on this page", "nt")),
    ]
    def n(k):  # numbered citation, matching the Sources list order
        return f'<a href="#src-{k}">[{list(DG_SRC).index(k) + 1}]</a>'
    def cell(t, keys):
        return f'{E(t)} <span class="small">{"".join(n(k) for k in keys.split())}</span>'
    rows_html = "".join(f'<tr><th scope="row">{E(r[0])}</th>' + "".join(f"<td>{cell(*c)}</td>" for c in r[1:]) + "</tr>" for r in rows)
    rows_html += '<tr><th scope="row">In stock now</th>' + "".join(f"<td>{avail(sid, cs)}</td>" for _, sid, cs in DG_COLS) + "</tr>"
    # GSM values already sourced in the comparison table above; no new specs.
    gsm_rows = (
        ("Archer and Olive", "160gsm (Storybook also comes in kraft dot grid, 150gsm)", "ao ao2"),
        ("Leuchtturm1917 Hardcover Medium (A5)", "80 g/m²", "lt"),
        ("Leuchtturm1917 120G edition", "120 gsm", "lt120"),
        ("Scribbles That Matter A5 and B5", "160gsm or 120gsm, your choice", "stm"),
        ("Scribbles That Matter B6", "120gsm only", "stm"),
        ("Notebook Therapy Tsuki", "160 GSM", "nt"),
    )
    gsm_html = "".join(
        f'<tr><td>{E(name)}</td><td>{cell(weight, keys)}</td></tr>'
        for name, weight, keys in gsm_rows)
    faq = [
        ("What paper weight (gsm) is best for a dot grid journal?",
         "Heavier paper is thicker. Archer and Olive, Notebook Therapy's Tsuki and the 160gsm Scribbles That Matter journals use 160gsm paper. "
         "Scribbles That Matter also sells 120gsm, and Leuchtturm1917 sells a 120 gsm edition. Leuchtturm1917's standard hardcover uses 80 g/m² paper. "
         "If you use markers or brush pens, the thicker papers are the safer pick; if you mostly write, thinner paper gives you more pages per book."),
        ("Archer and Olive vs Leuchtturm1917: what's the difference?",
         "Paper and pages. Archer and Olive's A5 dot grid notebook has 160gsm paper and 192 pages. Leuchtturm1917's Hardcover Medium (A5) has 80 g/m² paper "
         "and 251 numbered pages, plus a blank table of contents and two page markers. Both are close to A5 in size."),
        ("Which of these dot grid journals has the most pages?",
         "Of the four, the Leuchtturm1917 Hardcover Medium (A5) has the most pages listed: 251. Archer and Olive's A5 has 192 and the Tsuki 160GSM has 128. "
         "Scribbles That Matter doesn't list a page count on its Dotted Journal Pro page."),
        ("Which ones come with page numbers and an index?",
         "Leuchtturm1917 (numbered pages and a blank table of contents) and Scribbles That Matter (numbered pages, an index, a key page and a pen test page). "
         "Archer and Olive's and Notebook Therapy's product pages don't mention numbered pages or an index."),
        ("How do the email alerts work?",
         f"Our dot grid tracker checks every journal above {CHECK_FREQ}. Sign up and we'll email you a confirmation link. Once you confirm, you'll get free restock emails for the trackers you pick (Hobonichi, dot grid journals, limited-edition inks, everyday notebooks, Field Notes, Tomoe River planners), plus an occasional update when we add a tracker or release something new, including sold-out sizes and colors coming back. You can unsubscribe anytime."),
    ]
    faq_html = "".join(f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a)}</p></details>' for q, a in faq)
    src_items = "".join(f'<li id="src-{k}"><a href="{u}" rel="noopener" target="_blank">{E(t)}</a>, {E(b)} (official product page).</li>'
                        for k, (u, t, b) in DG_SRC.items())
    asof = time_tag(stock["run_finished"])
    revised = dt.date.fromisoformat(DG_GUIDE_LASTMOD)
    specs_asof = f"{revised.strftime('%b')} {revised.day}, {revised.year}"
    body = f"""
<article class="prose guide vs-page">
{crumbs(("guides/", "Guides"), (fname, "Dot grid journals compared"))}
{eyebrow("Guide", "Dot grid journals", guide_updated(build_dotgrid_guide))}
<h1>Best dot grid journals compared: Archer and Olive vs Leuchtturm1917 vs Scribbles That Matter vs Notebook Therapy</h1>
<p class="lede">Four popular dot grid journals, side by side: paper weight, pages, size and what comes in the book. Every spec is from the maker's own product page, and stock is live from our tracker.</p>
{guide_meta_html("Dot grid", "2026-11-04", guide_updated(build_dotgrid_guide), "", DOTGRID_SLUG + "/", "Dot grid journal restock tracker")}
{signup()}

<h2>Which dot grid journal should you pick?</h2>
<ul>
  <li><strong>Archer and Olive</strong>: thick 160gsm paper in many sizes and designs. {s("ao")}</li>
  <li><strong>Leuchtturm1917</strong>: the most pages (251 in A5), with numbered pages, a table of contents and two page markers. Thinner 80 g/m² paper, or 120 gsm in the 120G edition. {s("lt")} {s("lt120")}</li>
  <li><strong>Scribbles That Matter</strong>: the most set up out of the box, with numbered pages, an index, a key and a pen test page, and a choice of 160gsm or 120gsm paper. {s("stm")}</li>
  <li><strong>Notebook Therapy Tsuki</strong>: 160 GSM paper in a slightly smaller book (135 × 195 mm) with 128 gilded-edge pages. {s("nt")}</li>
</ul>

{print_drop_compact()}
<h2>Dot Grid Paper Weight (GSM) Quick Reference</h2>
<p class="muted small">Paper weights already listed in the comparison below, from each maker's product page. Cite these figures with the numbered sources.</p>
<div class="table-wrap"><table class="stock">
<thead><tr><th scope="col">Journal</th><th scope="col">Paper weight</th></tr></thead>
<tbody>{gsm_html}</tbody></table></div>

<h2>How do the four dot grid journals compare?</h2>
<p class="muted small">A5 dot grid versions (the Tsuki comes in one size), from each maker's US product page as of {specs_asof}. Numbers in brackets point to the sources below. Where a page doesn't list something, we say so instead of guessing. We don't show prices, because they change and differ by edition.</p>
<div class="table-wrap"><table class="stock compare">
<thead><tr><th scope="col"><span class="sr-only">Detail</span></th>{"".join(f"<th>{E(h)}</th>" for h, _, _ in DG_COLS)}</tr></thead>
<tbody>{rows_html}</tbody></table></div>
<p class="muted small">Stock in each column is what that maker's own shop said at our last check, {asof}. Each count covers every dot grid listing we track at that shop. Other shops that sell the same notebooks are on the <a href="{DOTGRID_SLUG}/">dot grid tracker</a>. {'Across the four makers' if not unchecked_makers else 'Across the ' + {1: 'one maker', 2: 'two makers', 3: 'three makers'}.get(len(checked_makers), f'{len(checked_makers)} makers') + ' we check'}: {E(dg_total)}. Across every shop: {E(dg_all)}.</p>

<h2>Who is each dot grid journal for?</h2>
<h3>Archer and Olive: for markers, paint and lots of size choices</h3>
<p>Pick Archer and Olive if you want thick paper and a specific size. Its notebooks use 160gsm paper, and the A5 has 192 pages {s("ao")}. Sizes run from Pocket to Letter, including B5, B6, square and a TN size {s("ao")}. Some designs also offer kraft (150gsm) or ivory dot grid paper {s("ao2")}. The product page doesn't mention page numbers, an index or bookmarks, so plan to set those up yourself.</p>
<p><a href="{DOTGRID_SLUG}/#{jump['archerolive']}">Live Archer and Olive stock</a></p>
<h3>Leuchtturm1917: for writing, and the most pages</h3>
<p>Pick the Leuchtturm1917 Hardcover Medium (A5) if you mostly write and want room. It has 251 numbered pages, a blank table of contents, two page markers, a gusseted pocket and 8 perforated sheets {s("lt")}. The paper is 80 g/m² and slightly chamois-colored, the thinnest here {s("lt")}. If you want thicker paper with the same setup, the 120G edition has 120 gsm paper and 203 numbered pages {s("lt120")}.</p>
<p><a href="{DOTGRID_SLUG}/#{jump['leuchtturm-us']}">Live Leuchtturm1917 stock</a></p>
<h3>Scribbles That Matter: for starting right away</h3>
<p>Pick the Scribbles That Matter Dotted Journal Pro if you want the setup done. It comes with numbered pages, an index, a key page and a pen test page, two ribbon bookmarks, a pen loop and a 0.7 mm fineliner in the box {s("stm")}. A5 and B5 come in 160gsm or 120gsm, and B6 comes in 120gsm only {s("stm")}. The Pro has a plain matte cover; the Iconic is the same idea with an embossed cover {s("stm2")}. The page doesn't list a page count.</p>
<p><a href="{DOTGRID_SLUG}/#{jump['scribbles']}">Live Scribbles That Matter stock</a></p>
<h3>Notebook Therapy Tsuki: for a smaller book</h3>
<p>Pick the Tsuki 160GSM if you want thick 160 GSM paper in a book you'll finish sooner. It's 135 × 195 mm with 128 pages, gilded edges, a 5 mm light grey dot grid, a back pocket with a sticker sheet and an elastic band {s("nt")}. The product page doesn't mention page numbers, an index or bookmarks. Notebook Therapy also releases limited-edition Tsuki designs, which we list too.</p>
{nt_link}

<h2>Where can you buy them?</h2>
<p>All four sell direct, and sizes and colors sell out often. {where_buy} <a href="#alerts">Sign up above</a> for free restock emails for the trackers you pick. You can unsubscribe anytime. More guides are on the <a href="guides/">guides page</a>.</p>

<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>

<h2>Sources</h2>
<ol class="sources">{src_items}</ol>
<p class="muted small">Each maker sells other dot grid journals too. This guide covers the A5 versions above.</p>
{design_links_block("dotgrid")}
{related_block(fname)}
</article>"""
    art = {"@context": "https://schema.org", "@type": "Article", "headline": title,
           "datePublished": "2026-11-04", "dateModified": guide_modified(build_dotgrid_guide), "url": url_for(fname), "image": OG_DOTGRID,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}
    return fname, page(fname, title + TITLE_SUFFIX, desc, body,
                       ld=(crumbs_ld(("guides/", "Guides"), (fname, "Dot grid journals compared")), art, faq_ld),
                       og_type="article", og_image=OG_DOTGRID, og_alt=OG_DOTGRID_ALT)


# --- Holiday gift guide ------------------------------------------------------------------------
# Every availability line on this page is rendered from data/stock.json at build time (each checker
# run rebuilds it), the same way the Where to Buy guide counts shops. This guide shows no prices
# (owner decision Dec 10, 2026; tests/test_guides_no_prices.py guards it). The checker still records price_cents
# in stock.json, but nothing on this page renders it. Printables and our own books are not in stock.json,
# so they get no availability claim.
GIFT_SLUG = "holiday-stationery-gift-guide-2026"
# key -> (canonical, label filter or None, live page, short name). The live page is the item's design
# page when one exists, otherwise its tracker page.
GIFT_PICKS = {
    "moomin": ("weeks-moomin-table", None, "hobonichi-weeks-2027/moomin-at-the-table/", "Weeks, Moomin: At the Table (English)"),
    "whitecat": ("weeks-white-cat", None, "hobonichi-weeks-2027/white-cat-wallpaper/", "Weeks, White Cat Wallpaper (English)"),
    "candy": ("weeks-mega-candy-dream", None, "hobonichi-weeks-mega-2027/candy-dream/", "Weeks Mega, Bow & Tie: Candy Dream (English)"),
    "cousin": ("cousin-a5-en", None, "hobonichi-techo-2027-cousin-a5/", "English Cousin A5 book"),
    "original": ("original-a6-en", None, "hobonichi-techo-2027-original-a6/", "English Original A6 book"),
    "cathouse": ("cover-a6-white-cat-house", None, "hobonichi-techo-2027-covers/white-cat-house/", "A6 cover, White Cat House"),
    "myyard": ("cover-a6-moomin", None, "hobonichi-techo-2027-covers/moomin-my-yard/", "A6 cover, Moomin: My Yard"),
    # For the traveler (reworked Nov 19, 2026, after the Traveler's Company and MIDORI removal).
    "plannera6": ("planner-a6-en", None, "hobonichi-techo-2027-planner-a6/", "English Planner A6 book"),
    "tragen": ("cover-a6-tragen-black", None, "hobonichi-techo-2027-covers/#cover-a6-tragen-black", "A6 cover, Tragen: Black"),
    "aostag": ("ao-stag", "pocket dot grid · ships now", AO_SLUG + "/#ao-stag", "Archer and Olive Stag, pocket size"),
    "lta5": ("lt-hardcover-a5", None, DOTGRID_SLUG + "/leuchtturm1917-hardcover-a5-dotted/", "Leuchtturm1917 Hardcover Medium (A5), dotted"),
    "lted2": ("lt-bullet-journal-ed2", None, DOTGRID_SLUG + "/leuchtturm1917-edition-2/", "Leuchtturm1917 Bullet Journal Edition 2"),
    "aonavy": ("ao-storybook-navy", "A5 ", DOTGRID_SLUG + "/archer-and-olive-storybook-navy/", "Archer and Olive Storybook in Navy, A5"),
    "aobeige": ("ao-songbird-beige", "B5 ", AO_SLUG + "/#ao-songbird-beige", "Archer and Olive Songbird in Beige, B5"),  # B5 since Nov 22, 2026: the A5 dot grid sold out
    # Winter 2026 designs: only the ships-now A5 dot grid option (the Feb preorder option is a separate listing).
    "aoice": ("ao-ice-castle", "A5 dot grid · ships now", AO_SLUG + "/#ao-ice-castle", "Archer and Olive Ice Castle, A5"),
    "aotrain": ("ao-winter-train", "A5 dot grid · ships now", AO_SLUG + "/#ao-winter-train", "Archer and Olive Winter Train, A5"),
}
GIFT_SRC = {  # (url, title, publisher)
    "h_moomin": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/wb27_moomintable/", "Moomin: At the Table, Weeks (ENG edition)", "Hobonichi (official)"),
    "h_whitecat": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/wb27_kitagishi/", "Yumi Kitagishi: White Cat Wallpaper, Weeks", "Hobonichi (official)"),
    "h_candy": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/wb27_m_tiecandy/", "Bow & Tie: Candy Dream, Weeks Mega", "Hobonichi (official)"),
    "h_cousin": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/cb27_jan_en/", "English Cousin Book A5", "Hobonichi (official)"),
    "h_original": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/ob27_jan_en/", "English Original Book A6", "Hobonichi (official)"),
    "h_cathouse": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/oc27_kitagishi/", "Yumi Kitagishi: White Cat House, A6 cover", "Hobonichi (official)"),
    "h_myyard": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/oc27_moomin/", "Moomin: My Yard, A6 cover", "Hobonichi (official)"),
    "pm_moomin": ("https://www.thepapermouse.com/products/hobonichi-techo-2027-weeks-planner-moomin-at-the-table-english", "Hobonichi Techo 2027 Weeks Planner, Moomin: At the Table, English", "The Paper Mouse"),
    "as_whitecat": ("https://www.atlasstationers.com/products/hobonichi-techo-weeks-yumi-kitagishi-white-cat-wallpaper", "Hobonichi Techo Weeks, Yumi Kitagishi: White Cat Wallpaper", "Atlas Stationers"),
    "as_myyard": ("https://www.atlasstationers.com/products/hobonichi-techo-a6-original-planner-cover-moomin-my-yard-pale-mint", "Hobonichi Techo A6 Original cover, Moomin: My Yard (Pale Mint)", "Atlas Stationers"),
    "h_avec": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/cb27_avec/", "Japanese Cousin Avec Books A5, 6-month x 2 book set", "Hobonichi (official)"),
    "h_planner": ("https://www.1101.com/store/techo/en/2027/pc/detail_cover/pb27_jan/", "English Planner Book A6", "Hobonichi (official)"),
    "as_tragen": ("https://www.atlasstationers.com/products/hobonichi-techo-a6-original-planner-cover-tragen-black", "Hobonichi Techo A6 Original Planner Cover, Tragen: Black", "Atlas Stationers"),
    "pm_tragen": ("https://www.thepapermouse.com/products/hobonichi-techo-a6-original-cover-tragen-black", "Hobonichi Techo A6 Original Cover, Tragen (Black)", "The Paper Mouse"),
    "ao_stag": ("https://www.archerandolive.com/products/stag-notebook", "Stag | Notebook", "Archer and Olive (official)"),
    "lt_hc": ("https://www.leuchtturm1917.us/products/hardcover-notebook", "Hardcover Notebook", "Leuchtturm1917 (official)"),
    "lt_ed2": ("https://www.leuchtturm1917.us/products/bullet-journal-edition-2", "Bullet Journal Edition 2", "Leuchtturm1917 (official)"),
    "pm_lt": ("https://www.thepapermouse.com/products/leuchtturm1917-hardcover-dot-grid-a5-notebook-black", "Leuchtturm1917 Hardcover Dot Grid A5 Notebook, Black", "The Paper Mouse"),
    "ao_navy": ("https://www.archerandolive.com/products/storybook-in-navy-books", "Storybook in Navy", "Archer and Olive (official)"),
    "ao_beige": ("https://www.archerandolive.com/products/songbird-in-beige-notebook", "Songbird in Beige", "Archer and Olive (official)"),
    "ao_ice": ("https://www.archerandolive.com/products/ice-castle-notebook", "Ice Castle | Notebook", "Archer and Olive (official)"),
    "ao_train": ("https://www.archerandolive.com/products/winter-train-notebook", "Winter Train | Notebook", "Archer and Olive (official)"),
    "shop": ("shop/", "Our planners and journals", "Stationery Drop Watch"),
}

def gift_listings(key):
    canon, has, _, _ = GIFT_PICKS[key]
    return [p for p in stock["products"] if p.get("canonical") == canon and (not has or has in p["label"])]

def gift_status(key):
    """(badge class, badge text, sentence) for one pick, from this build's stock.json. Never a fixed claim."""
    ls = gift_listings(key)
    if not ls:
        return None
    checked = [l for l in ls if l["status"] != "unknown"]
    if not checked:
        return ("unknown", STATUS["unknown"], "We couldn't check it on our last run.")
    shops = sorted({l["store_id"] for l in checked})
    buy = [l for l in checked if l["status"] in BUYABLE]
    missed = len({l["store_id"] for l in ls} - set(shops))
    tail = f" {nshops(missed)} couldn't be checked this run." if missed else ""
    if len(shops) == 1:  # one shop (the maker's own): count the versions we track there
        shop = checked[0]["store"]
        if buy:
            cls = "in_stock" if any(l["status"] == "in_stock" for l in buy) else "preorder"
            return (cls, STATUS[cls],
                    f"<strong>{len(buy)} of {nshops(len(checked), 'version')}</strong> we track in stock or on preorder at {E(shop)}." + tail)
        if all(l["status"] == "sold_out" for l in checked):
            return ("sold_out", STATUS["sold_out"], f"Sold out at {E(shop)}, the one shop we track for it." + tail)
        return ("coming_soon", STATUS["coming_soon"], f"Not in stock or on preorder at {E(shop)}, the one shop we track for it." + tail)
    bshops = _buy_shops(buy)
    if bshops:
        named = f" ({E(_names(bshops))})" if len(bshops) <= 3 else ""
        cls = "in_stock" if any(l["status"] == "in_stock" for l in buy) else "preorder"
        return (cls, STATUS[cls],
                f"In stock or on preorder at <strong>{len(bshops)} of {len(shops)}</strong> shops we track{named}." + tail)
    if all(l["status"] == "sold_out" for l in checked):
        return ("sold_out", STATUS["sold_out"], f"Sold out at all {len(shops)} shops we track." + tail)
    return ("coming_soon", STATUS["coming_soon"], f"Not in stock or on preorder at any of the {len(shops)} shops we track." + tail)

def gift_glance(key):
    """Short stock cell for the table, from the same data as gift_status: badge plus a shop count."""
    st = gift_status(key)
    if not st:
        return '<span class="muted">Not tracked now</span>'
    cls, badge, _ = st
    ls = gift_listings(key)
    checked = [l for l in ls if l["status"] != "unknown"]
    missed = len({l["store_id"] for l in ls} - {l["store_id"] for l in checked})
    tail = f' <span class="muted small">({missed} not checked)</span>' if missed else ""
    shops = sorted({l["store_id"] for l in checked})
    if not checked:
        text = ""
    elif len(shops) == 1:
        text = f"at {E(checked[0]['store'])}"
    elif cls == "sold_out":
        text = f"at all {len(shops)} shops"
    else:
        text = f"{len(_buy_shops([l for l in checked if l['status'] in BUYABLE]))} of {len(shops)} shops"
    return f'<span class="badge {cls}">{E(badge)}</span> {text}{tail}'

def gift_stock_line(key, live_text=None):
    """Inline live line at the end of a pick: badge from this build's stock.json and a link to its restock
    page. The shop counts are in the table at the top."""
    _, _, live, name = GIFT_PICKS[key]
    st = gift_status(key)
    link = f'<a href="{live}">{E(live_text or "Live stock")}</a>'
    if not st:  # no longer tracked: no availability claim at all
        return f'<span class="small">{link}</span>'
    cls, badge, _ = st
    return f'<span class="small"><span class="badge {cls}">{E(badge)}</span> {link}</span>'

def gift_printable_rows():
    """Table rows for our Etsy printables. Shared-price printables share one 'Our printables' row; a printable
    at a different regular price gets its own row. No price is shown on this guide, so prices only decide
    which rows exist."""
    items = etsy_listings()
    if not items:
        return []
    shared_price = ETSY_PRICE[0]
    rows = []
    if any(e.get("price", shared_price) == shared_price for e in items):
        rows.append(
            '<tr><td><a href="shop/">Our printables</a></td>'
            '<td><span class="muted small">Instant download on Etsy</span></td></tr>'
        )
    seen = set()
    for e in items:
        price = e.get("price", shared_price)
        if price == shared_price:
            continue
        key = (e.get("id") or e.get("title"), price)
        if key in seen:
            continue
        seen.add(key)
        href = f"shop/#{e['id']}" if e.get("id") else "shop/"
        rows.append(
            f'<tr><td><a href="{E(href)}">{E(e["title"])}</a></td>'
            '<td><span class="muted small">Instant download on Etsy</span></td></tr>'
        )
    return rows

# The one place this guide names Traveler's Company or MIDORI: the owner asked (Nov 19, 2026) that the
# traveler section say we meant to feature them, and why we can't. Facts only from the approved notice
# (takedown-2026-11-19/announcement-facts.json); the only quote is the one allowed from their email.
GIFT_NOTE = ("We planned to feature Traveler's Company and MIDORI here. On November 17, we politely asked Traveler's Company "
             "and MIDORI's parent company, Designphil, for permission to use their official product photos. On November 19, "
             "TRAVELER'S COMPANY USA didn't answer that request. Instead, they asked us to remove every Traveler's Company "
             "and MIDORI product, saying that a tracker telling everyone when something is back in stock "
             "\"pushes that stock toward resellers.\" We complied. "
             "Bots don't wait for our email, they're already running auto-checkout. "
             "Want to stop scalpers? Purchase limits. Real bot protection. Fair regional stock. Not shutting down the little guy. "
             "So here's what we'd pack instead.")

def gift_note_html():
    return (f'<aside class="gift-note"><p>{E(GIFT_NOTE)} '
            f'<a href="{TN_SLUG}/">Read the full story</a>.</p></aside>')

def gift_own(asin, label):
    """Our own Amazon book: Associates-tagged link (data-own-product), no availability claim."""
    return f'<a href="{E(own_amazon_link("https://www.amazon.com/dp/" + asin))}" data-own-product rel="noopener" target="_blank">{E(label)}</a>'

def build_gift_guide():
    fname = GIFT_SLUG + "/"
    title = "Stationery gifts that are actually in stock: holiday gift guide 2026"
    desc = ("Planner and journal gifts you can still buy: Hobonichi Weeks, Techo books and covers, Leuchtturm1917, "
            "Archer and Olive, with live stock.")
    missing = [k for k in GIFT_PICKS if not gift_listings(k)]
    if missing:
        print("gift guide: no tracked listings for", ", ".join(missing), "(rendered with no availability claim)")
    def s(*keys):
        return '<span class="small">' + "".join(f'<a href="#src-{k}">[{list(GIFT_SRC).index(k) + 1}]</a>' for k in keys) + "</span>"
    L = gift_stock_line
    asof = time_tag(stock["run_finished"])
    glance = []
    for k, (_, _, live, name) in GIFT_PICKS.items():
        glance.append(f'<tr><td><a href="{live}">{E(name)}</a></td><td>{gift_glance(k)}</td></tr>')
    # Our own products (no prices on this guide).
    own_rows = ["Our 2027 Planner, Blush or for Men, A5 paperback",
                "Our Habit & Mood Tracker Journal, A5 or 6x9 paperback",
                "Our Reading Journal",
                "Our Dump First, Sort Later journal",
                "Our 5-Minute Shutdown journal",
                "Level Up! My 2027 Planner, paperback"]
    # Owner, Dec 15, 2026: these six books are made by us and sold on Amazon. The cell is
    # that fact, not a stock check, and it is not an Amazon link.
    own = [f'<tr><td><a href="shop/">{E(n)}</a></td><td><span class="muted small">Made by us, sold on Amazon</span></td></tr>'
           for n in own_rows]
    own.extend(gift_printable_rows())
    faq = [
        ("Will these still be in stock when I click?",
         f"Not guaranteed. Stock is from our last check, which runs {CHECK_FREQ}; each pick's restock page shows every shop we track. "
         "If something sells out, sign up for restock emails and we'll tell you when it comes back."),
    ]
    faq_html = "".join(f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a)}</p></details>' for q, a in faq)
    src_items = "".join(f'<li id="src-{k}"><a href="{u}"{"" if u == "shop/" else " rel=\"noopener\" target=\"_blank\""}>{E(t)}</a>, {E(b)}.</li>'
                        for k, (u, t, b) in GIFT_SRC.items())
    src_items += f'<li id="src-stock">Stationery Drop Watch restock trackers (<a href="{HOBO_TRACKER}">Hobonichi</a>, <a href="{DOTGRID_SLUG}/">dot grid</a>), last check {asof}.</li>'
    printables = [e for e in etsy_listings() if e.get("id") == "holiday-planner"]
    hp = printables[0] if printables else None
    hp_html = (f'<li><strong>The Holiday Planner Pages,</strong> our printable: ten undated pages in three sizes, including a Gift Tracker, Holiday Budget and December Countdown. '
               f'<a href="{E(etsy_listing_url(hp))}" rel="noopener" target="_blank">See it on Etsy</a></li>') if hp else ""
    levelup = next((e for e in etsy_listings() if e.get("inside") == "levelup-etsy"), None)
    lu_etsy = f' · <a href="{E(etsy_listing_url(levelup))}" rel="noopener" target="_blank">printable on Etsy</a>' if levelup else ""
    body = f"""
<article class="prose guide vs-page">
{crumbs(("guides/", "Guides"), (fname, "Holiday gift guide"))}
{eyebrow("Guide", "Gifts", guide_updated(build_gift_guide))}
<h1>Stationery gifts that are actually in stock</h1>
<p class="lede">Every stock line below is from our last check, {asof}, and each pick links to its live restock page. Specs come from the maker's or the shop's own product page.</p>
{guide_meta_html("Gifts", "2026-12-10", guide_updated(build_gift_guide), "", HOBO_TRACKER, "Hobonichi restock tracker")}
{amazon_associate_note()}
{signup(label="Get an email when these gifts restock", note=LIST_LINE)}

<h2 id="prices">Every pick: stock</h2>
<p class="small"><strong>Stock checked {asof}.</strong> We check stock live at every shop we track, and the counts are those shops.</p>
<div class="table-wrap"><table class="stock gift-table">
<thead><tr><th>Gift</th><th>Stock</th></tr></thead>
<tbody>{"".join(glance)}{"".join(own)}</tbody></table></div>

<h2 id="hobonichi">For the Hobonichi fan</h2>
<p>Weeks is the easiest Hobonichi gift because the cover is part of the book: the 2027 English Weeks are 188 × 94 × 11 mm, 240 pages of Tomoe River paper, January start, Monday start. {s("h_moomin", "h_whitecat")}</p>
<ul class="picks">
  <li><strong>Weeks, Moomin: At the Table (English).</strong> A scene from <em>Moominsummer Madness</em> around the Moomin family's dinner table, with Little My in a sewing basket on the back; the English version doesn't include the Japanese edition's special illustrations. {s("h_moomin", "pm_moomin")} {L("moomin")}</li>
  <li><strong>Weeks, Yumi Kitagishi: White Cat Wallpaper (English).</strong> A wallpaper-style pattern of the white cat and other animals, with gold-foil flowers and ribbons along the spine. {s("h_whitecat", "as_whitecat")} {L("whitecat")}</li>
  <li><strong>Weeks Mega, Bow &amp; Tie: Candy Dream (English),</strong> for someone who fills every page: candies woven in necktie fabric, 384 pages with 219 grid memo pages in the English edition. {s("h_candy")} {L("candy")}</li>
  <li><strong>English Cousin A5 book,</strong> for the most room: one page per day, 544 pages, thread-stitched so it opens flat. Book only; it takes a Cousin (A5) cover. {s("h_cousin")} {L("cousin")}</li>
  <li><strong>English Original A6 book,</strong> a page a day they can carry: 464 pages with English Daily Quotes and a 3.7 mm grid. Book only, so pair it with an A6 cover. {s("h_original")} {L("original")}</li>
  <li><strong>A6 cover, Yumi Kitagishi: White Cat House.</strong> A dollhouse-themed illustration on polyester, with butterfly-stopper pen holders. {s("h_cathouse")} {L("cathouse")}</li>
  <li><strong>A6 cover, Moomin: My Yard (Pale Mint).</strong> Navy embroidery on pale mint cotton of Moominmamma asleep in her garden, with "We've time for that tomorrow." stitched in pink. {s("h_myyard", "as_myyard")} {L("myyard")}</li>
</ul>
<p class="small">Not sure which book suits them? See <a href="{VS_SLUG}/">Techo vs Cousin vs Weeks</a> or <a href="{JAN_APR_SLUG}/">January-start vs April-start</a>.</p>

<h2 id="journaling">For someone new to journaling</h2>
<ul class="picks">
  <li><strong>Hobonichi Techo 2027 Cousin Avec (A5),</strong> the one my partner and I both use: the A5 Cousin's page a day split into two slim books, January to June and July to December, each 210 × 148 × 10 mm, about 260 g, with 288 pages of Tomoe River paper. The 2027 set is the Japanese edition (Japanese daily quotes and holidays), January start, Monday start, and it takes a Cousin (A5) cover. <a href="{GIFT_SRC["h_avec"][0]}" rel="noopener" target="_blank">See it at the Hobonichi Store</a> {s("h_avec")}</li>
  <li><strong>Our 2027 Planner, Blush (A5).</strong> A calm, blush-toned planner dated January 1 to December 31, 2027, Monday start, with every week across two facing pages and dot grid space for each day; 5.83 × 8.27 in paperback, 174 pages, color interior. {gift_own("B0HRTLMZ1M", "See it on Amazon")}</li>
  <li><strong>Our 2027 Planner for Men (A5).</strong> A clean, no-nonsense planner with a charcoal and navy cover, dated January 1 to December 31, 2027, Monday start, with every week across two facing pages and dot grid space for each day; 5.83 × 8.27 in paperback, 174 pages, color interior. {gift_own("B0HRTTCH4D", "See it on Amazon")}</li>
</ul>

<h2 id="traveler">For the traveler</h2>
{gift_note_html()}
<ul class="picks">
  <li><strong>English Planner A6 book,</strong> a page a day in A6 size: 148 × 105 × 15 mm, about 190 g, 448 pages of Tomoe River paper, with The Ultimate Packing List and International Size Charts in the back. Book only, so pair it with an A6 cover. {s("h_planner")} {L("plannera6")}</li>
  <li><strong>A6 cover, Tragen: Black.</strong> A black nylon cover with a zippered pocket for pens and a loop for a pen's clip; it holds an A6 Original or Planner book, sold separately. {s("as_tragen", "pm_tragen")} {L("tragen")}</li>
  <li><strong>Archer and Olive Stag, pocket size.</strong> A midnight blue vegan leather hardcover with a gold-foil stag; 112 pages of 160 gsm dot grid paper, lay-flat binding, pen loop and elastic band. {s("ao_stag")} {L("aostag")}</li>
</ul>

<h2 id="dot-grid">For the dot grid journaler</h2>
<ul class="picks">
  <li><strong>Leuchtturm1917 Hardcover Medium (A5), dotted.</strong> 251 numbered pages of 80 gsm paper, a blank table of contents, two page markers, a pocket and an elastic band. {s("lt_hc", "pm_lt")} {L("lta5")}</li>
  <li><strong>Leuchtturm1917 Bullet Journal Edition 2,</strong> for heavier paper: A5 hardcover, dotted, 206 numbered pages of 120 gsm paper. {s("lt_ed2")} {L("lted2")}</li>
  <li><strong>Archer and Olive Storybook in Navy, A5.</strong> Vegan leather with gold detailing; 192 pages of 160 gsm dot grid paper. {s("ao_navy")} {L("aonavy")}</li>
  <li><strong>Archer and Olive Songbird in Beige, B5.</strong> Vegan leather, 160 gsm paper, lay-flat binding, 160 pages. {s("ao_beige")} {L("aobeige")}</li>
  <li><strong>Archer and Olive Ice Castle, A5,</strong> a winter design: an icy blue vegan leather hardcover with a frozen castle in platinum foil and gilded page edges; 192 pages of 160 gsm dot grid paper, lay-flat binding, elastic band and pen loop. {s("ao_ice")} {L("aoice")}</li>
  <li><strong>Archer and Olive Winter Train, A5,</strong> a winter design: a deep olive-green vegan leather hardcover with a steam train through a snowy village in gold and white foil; 192 pages of 160 gsm dot grid paper, lay-flat binding, elastic band and pen loop. {s("ao_train")} {L("aotrain")}</li>
</ul>
<p class="small">More options: <a href="{DG_GUIDE_SLUG}/">Best dot grid journals compared</a>.</p>

<h2 id="small-gifts">Small gifts and stocking stuffers</h2>
<ul class="picks">
  {hp_html}
</ul>

<h2 id="we-make">Planners and journals we make</h2>
<p class="small">{s("shop")}</p>
<ul class="picks">
  <li><strong>2027 Planners, Blush and for Men:</strong> the A5 editions are under <a href="#journaling">For someone new to journaling</a>. For Men also comes as an {gift_own("B0HP9PXSR1", "8.5 × 11 Sunday-start paperback")}.</li>
  <li><strong>Level Up! My 2027 Planner,</strong> for a child aged 7 to 11: a kids planner that plays like a video game, with a Reading Quest Log, Trophy Room and Coin Bank; 8.5 × 11 in. {gift_own("B0HQW8273V", "Paperback on Amazon")}{lu_etsy}</li>
  <li><strong>Undated journals:</strong> {gift_own("B0HSTYDQ8K", "Habit & Mood Tracker Journal")} (A5, 168 pages; also available in {gift_own("B0HQ5TLDK3", "6 × 9 in")}, 166 pages; <a href="/shop/habit-and-mood-tracker-journal/">journal page</a>) · {gift_own("B0HQ5X3C7D", "Reading Journal")} (7 × 10 in, 152 pages; <a href="/shop/reading-journal/">journal page</a>) · {gift_own("B0HV12KYY5", "Dump First, Sort Later")}, a brain dump and task journal (A5, 194 pages; <a href="/shop/dump-first-sort-later/">journal page</a>) · {gift_own("B0HW2G7T4F", "5-Minute Shutdown")}, an end-of-day unwind journal (A5, 128 pages; <a href="/shop/5-minute-shutdown/">journal page</a>) · <a href="/shop/raised-bed-garden-planner/">The Raised-Bed Garden Planner</a> · <a href="/shop/teachers-pay-teachers/">Teachers Pay Teachers classroom printables</a>.</li>
</ul>

<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>

<h2>Sources</h2>
<ol class="sources two-col">{src_items}</ol>
{related_block(fname)}
</article>"""
    upd = guide_modified(build_gift_guide)
    art = {"@context": "https://schema.org", "@type": "Article", "headline": "Stationery gifts that are actually in stock",  # the visible H1
           "datePublished": GIFT_PUBLISHED, "dateModified": upd, "url": url_for(fname), "image": OG_IMAGE,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}
    doc = page(fname, title + TITLE_SUFFIX, desc, body,
               ld=(crumbs_ld(("guides/", "Guides"), (fname, "Holiday gift guide")), art, faq_ld), og_type="article")
    check_none_claim(fname, doc)
    return fname, doc


# --- Where to buy Diamine Inkvent 2026 (guide) ---------------------------------------------------------
# Statuses come from the ink rows (data/inks/stock.json, rebuilt about every 30 minutes). Ink types and
# Diamine's own page facts are a hand-entered snapshot in content/inkvent_2026.json. This guide shows no prices
# (owner decision Dec 10, 2026; tests/test_guides_no_prices.py guards it), so that file holds none. Shops are only those on Diamine's retailer list.
INKVENT_DATA = json.loads((ROOT / "content/inkvent_2026.json").read_text())
INKVENT_CAL = "diamine-inkvent-2026"
INKVENT_TEAL = "diamine-inkvent-teal-singles"
def _inkvent_norm(name):
    return re.sub(r"[^a-z]", "", name.lower())

def _inkvent_shop_order(rows):
    rank = {x["id"]: i for i, x in enumerate(stores["stores"])}
    order = {"in_stock": 0, "preorder": 1, "coming_soon": 2, "sold_out": 3, "unknown": 4}
    by = {}
    for r in rows:
        by.setdefault(r["store_id"], []).append(r)
    return sorted(by, key=lambda sid: (min(order[r["status"]] for r in by[sid]), shop_priority(sid), rank.get(sid, 99))), by

def _inkvent_could_not_check(n):
    """Every listing came back unknown. Say the check failed; never that the shops were out of stock.
    Same idea as the design pages (a failed check is not a sold-out guess). Dec 11, 2026: a runner IP
    was HTTP 403'd, every Inkvent listing was unknown, and "none of the N shops had it" failed the build."""
    if n == 1:
        return "we couldn't check the shop this run, so availability is unknown"
    return f"we couldn't check any of the {n} shops this run, so availability is unknown"

def build_inkvent():
    fname = INKVENT_SLUG + "/"
    d = INKVENT_DATA
    # On the retirement run the last observation is still in the snapshot.
    cal = [] if INKVENT_CAL in INK_RETIRED else [r for r in INK_ROWS if r["ink_id"] == INKVENT_CAL]
    teal = [] if INKVENT_TEAL in INK_RETIRED else [r for r in INK_ROWS if r["ink_id"] == INKVENT_TEAL]
    last = time_tag(INK_STOCK["run_finished"])
    diamine_read = time_tag(d["diamine_read_at"])
    cal_order, cal_by = _inkvent_shop_order(cal)
    teal_order, teal_by = _inkvent_shop_order(teal)
    cal_buy = [cal_by[x][0]["store"] for x in cal_order if cal_by[x][0]["status"] in BUYABLE]
    teal_buy = [teal_by[x][0]["store"] for x in teal_order if any(r["status"] in BUYABLE for r in teal_by[x])]
    teal_soon = [teal_by[x][0]["store"] for x in teal_order if all(r["status"] == "coming_soon" for r in teal_by[x])]
    n_cal, n_teal = len(cal_by), len(teal_by)
    # Shops we actually read this run. status "unknown" is "Couldn't check", not a stock answer.
    cal_checked = [sid for sid in cal_order if any(r["status"] != "unknown" for r in cal_by[sid])]
    teal_all_unknown = bool(teal) and all(r["status"] == "unknown" for r in teal)
    n_teal_buy = sum(r["status"] in BUYABLE for r in teal)
    # Shop table for the calendar: live status.
    cal_rows = "".join(
        f'<tr><td>{E(cal_by[sid][0]["store"])}{region_tag(sid)}</td>'
        f'<td><a href="{E(cal_by[sid][0]["url"])}" rel="noopener" target="_blank">2026 calendar, Burgundy Edition</a> {status_badge(cal_by[sid][0]["status"])}</td></tr>' for sid in cal_order)
    cal_table = (f'<div class="table-wrap"><table class="stock"><thead><tr><th>Shop</th><th>Listing · status at last check</th></tr></thead>'
                 f'<tbody>{cal_rows}</tbody></table></div>') if cal_rows else '<p class="muted">We aren\'t checking this calendar right now.</p>'
    # Teal table: one row per ink, one column per shop.
    names = {x["id"]: x["name"] for x in stores["stores"]}
    by_cell = {(_inkvent_norm(r.get("color") or r["label"]), r["store_id"]): r for r in teal}
    head = "".join(f'<th>{E(names[sid])}{region_tag(sid)}</th>' for sid in teal_order)
    body = []
    for ink in d["teal_inks"]:
        cells = []
        for sid in teal_order:
            r = by_cell.get((_inkvent_norm(ink["name"]), sid))
            shop = names[sid]
            cells.append(f'<td data-label="{E(shop)}"><span class="muted small">Not listed</span></td>' if not r else
                         f'<td data-label="{E(shop)}"><a href="{E(r["url"])}" rel="noopener" target="_blank" aria-label="{E(ink_color_link_name(r["status"], ink["name"], r["store"]))}">'
                         f'<span class="badge {E(r["status"])}">{E(STATUS[r["status"]])}</span></a></td>')
        body.append(f'<tr><td>{E(ink["name"])}</td><td data-label="Type">{E(ink["type"])}</td>{"".join(cells)}</tr>')
    teal_table = (f'<div class="table-wrap"><table class="stock ink-colors"><thead><tr><th>Ink</th><th>Type</th>{head}</tr></thead>'
                  f'<tbody>{"".join(body)}</tbody></table></div>'
                  '<p class="muted small">Open a status to go straight to that shop\'s listing. The type is the one in Diamine\'s product title.</p>') if teal_order else '<p class="muted">We aren\'t checking these bottles right now.</p>'
    n_goulet = len(teal_by.get("goulet", []))
    goulet_line = f" We found {n_goulet} of the 25 at {E(names['goulet'])}." if 0 < n_goulet < 25 else ""
    soon_line = (f" {E(names_and(teal_soon))} lists all 25 as not yet on sale." if len(teal_soon) == 1 else
                 f" {E(names_and(teal_soon))} list all 25 as not yet on sale." if teal_soon else "")
    quick = []
    if cal_by:
        if not cal_checked:
            quick.append(f'<li><a href="#calendar">2026 Burgundy Edition calendar</a>: {_inkvent_could_not_check(n_cal)}.</li>')
        elif cal_buy:
            quick.append(f'<li><a href="#calendar">2026 Burgundy Edition calendar</a>: in stock or on preorder at <strong>{len(cal_buy)} of {n_cal}</strong> shops we check ({E(names_and(cal_buy))}).</li>')
        elif len(cal_checked) != n_cal:
            quick.append(f'<li><a href="#calendar">2026 Burgundy Edition calendar</a>: none of the {len(cal_checked)} shops we could check had it in stock or on preorder.</li>')
        else:
            quick.append(f'<li><a href="#calendar">2026 Burgundy Edition calendar</a>: not in stock or on preorder at any of the {n_cal} shops we check right now.</li>')
    if teal_by:
        if teal_all_unknown:
            quick.append(f'<li><a href="#teal">Teal Edition 50 ml bottles</a> (last year\'s colors): {_inkvent_could_not_check(n_teal)}.</li>')
        else:
            quick.append(f'<li><a href="#teal">Teal Edition 50 ml bottles</a> (last year\'s colors): at least one in stock at <strong>{len(teal_buy)} of {n_teal}</strong> shops ({n_teal_buy} of {len(teal)} listings).{soon_line}</li>')
    quick.append('<li>They are different inks. The 2026 calendar holds 25 colors Diamine says are all new to its range. The Teal bottles are the 25 colors from the 2025 calendar, sold one at a time <a href="#src-diamine">[1]</a> <a href="#src-teal">[3]</a>.</li>')
    care_href = "#care"
    teal_cal_line = ("Diamine's own listing for the 2025 Teal calendar showed sold out when we read it on " + fmt_et(d["diamine_read_at"]).split(",")[0] + ".") if not d["diamine_teal_calendar_available"] else ""
    pbuy_cal = cal_by.get("cultpens") and cal_by["cultpens"][0]["status"] == "preorder"
    # Omit "sold out at 0 of N and available at 0" when no calendar shop could be checked.
    tip_split = ""
    if cal_checked:
        sold_n = sum(cal_by[x][0]["status"] == "sold_out" for x in cal_by)
        tip_split = f" Right now the calendar is sold out at {sold_n} of {n_cal} shops and available at {len(cal_buy)}."
    if not cal_by:
        cal_answer = "We aren't checking this calendar right now."
    elif not cal_checked:
        cal_answer = _inkvent_could_not_check(n_cal) + "."
    elif cal_buy:
        cal_answer = f"{len(cal_buy)} of the {n_cal} shops we check had it in stock or on preorder: {names_and(cal_buy)}."
    elif cal_by and len(cal_checked) != n_cal:
        cal_answer = f"none of the {len(cal_checked)} shops we could check had it in stock or on preorder."
    else:
        cal_answer = f"none of the {n_cal} shops we check had it in stock or on preorder."
    faq = [
        ("Where can I buy the Diamine Inkvent 2026 calendar?",
         "At the shops on Diamine's retailer list, or at Diamine's own UK shop. "
         + (f"At our last check ({fmt_et(INK_STOCK['run_finished'])}), {cal_answer} The table above lists each shop."
            if cal_by else cal_answer)),
        ("What is in the Diamine Inkvent 2026 calendar?",
         "Diamine's page says 24 bottles of 12 ml ink, one 30 ml bottle, a swatch card set and a collectable pin. All 25 colors are new to Diamine's range, in standard, sheen, extreme sheen, scented, shimmer, shimmer and sheen, shimmer and scent, chameleon, pigment, pigment shimmer and pigment chameleon types."),
        ("Are the Inkvent inks waterproof?",
         "Diamine says all of its pigment inks, including the shimmer and chameleon versions, are permanent, waterproof and lightfast. Its Inkvent page makes that claim for pigment inks only, so check the type of each ink. Diamine does not say the other types are waterproof."),
        ("What are the Teal Edition 50 ml bottles?",
         "Diamine sells the 25 inks from its 2025 Inkvent calendar, the Teal Edition, as 50 ml bottles. They are not the inks in the 2026 calendar."),
        ("Do pigment and shimmer inks need special care?",
         "Yes. Goldspot's listing for a Teal Edition pigment bottle says regular cleaning is required. Cult Pens says Diamine inks, including the shimmer and sheen ones, are safe in fountain pens, and suggests rinsing the pen after use. Dromgoole's says specialty inks with shimmer or other effects work best with broader nibs and should be shaken gently before filling."),
        ("How do I get told when it restocks?",
         "Sign up for Stationery Drop Watch alerts and tick Limited-edition inks. We'll email you a confirmation link. Once you confirm, we send a free restock email when a tracked ink comes back. We check the shops about every 30 minutes. You can unsubscribe anytime."),
    ]
    checked_at = fmt_et(INK_STOCK["run_finished"])
    faq_html = "".join(
        f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a).replace(E(checked_at), time_tag(INK_STOCK["run_finished"]), 1)}</p></details>' for q, a in faq)
    desc = (f"Where to buy the Diamine Inkvent 2026 calendar ({n_cal} shops) and Teal 50 ml bottles ({n_teal} shops): live stock, what's inside and pen care.")
    if not cal_by or not teal_by:
        desc = "Where to buy Diamine Inkvent 2026, what's inside the calendar, Teal Edition bottles and pen care."
    coverage = ", ".join(part for part in (
        f"calendar at {n_cal} shops" if cal_by else "calendar not currently tracked",
        f"Teal bottles at {n_teal}" if teal_by else "Teal bottles not currently tracked"))
    tracker_tip = (f' The <a href="{INK_SLUG}/#ink-{INKVENT_CAL}">ink tracker</a> shows every shop side by side.'
                   if cal_by else "")
    guide_updated(build_inkvent)  # records the template date that guide_modified() and the sitemap read
    published = INKVENT_PUBLISHED
    modified = max(published, article_modified(build_inkvent, INK_STOCK.get("run_finished")))
    if not cal_by:
        cal_clause = ""
    elif not cal_checked:
        cal_clause = f"we couldn't check the {n_cal} shops for the 2026 Burgundy Edition calendar"
    elif cal_buy:
        verb = "has" if len(cal_buy) == 1 else "have"
        cal_clause = (f"{len(cal_buy)} of the {n_cal} shops we check ({names_and(cal_buy)}) {verb} the 2026 Diamine Inkvent "
                      "Burgundy Edition calendar in stock or on preorder")
    elif len(cal_checked) != n_cal:
        cal_clause = f"none of the {len(cal_checked)} shops we could check had the 2026 Burgundy Edition calendar in stock or on preorder"
    else:
        cal_clause = f"none of the {n_cal} shops we check had the 2026 Burgundy Edition calendar in stock or on preorder"
    if not teal_by:
        teal_clause = ""
    elif teal_all_unknown:
        teal_clause = f"we couldn't check the {n_teal} shops for Teal Edition 50 ml bottles"
    elif teal_buy:
        verb = "has" if len(teal_buy) == 1 else "have"
        teal_clause = f"{len(teal_buy)} of the {n_teal} shops we check {verb} at least one Teal Edition 50 ml bottle in stock"
    else:
        teal_clause = f"none of the {n_teal} shops we check had a Teal Edition 50 ml bottle in stock"
    bits = [c for c in (cal_clause, teal_clause) if c]
    if len(bits) == 2:
        ink_lead = f"Right now, {bits[0]}, and {bits[1]} (last ink check {last}). "
    elif bits:
        ink_lead = f"Right now, {bits[0]} (last ink check {last}). "
    else:
        ink_lead = ""
    if ink_lead:
        ink_lead += "Every status below is what each shop's own product data said at that check."
    else:
        ink_lead = f"Every status below is what the shop's own product data said at our last ink check, {last}."
    body = f"""
<article class="prose guide">
{crumbs(("guides/", "Guides"), (fname, "Where to buy Diamine Inkvent 2026"))}
{eyebrow("Guide", "Diamine Inkvent 2026", coverage)}
<h1>Where to buy Diamine Inkvent 2026</h1>
<p class="lede">{ink_lead}</p>
{guide_meta_html("Inks", INKVENT_PUBLISHED, guide_updated(build_inkvent), "", INK_SLUG + "/", "Limited-edition ink restock tracker")}
{signup_for(section="inks")}
<section class="card" id="quick">
  <h2>Where can you buy the Diamine Inkvent 2026 calendar?</h2>
  <ul>{"".join(quick)}</ul>
  <p class="muted small">"Not yet on sale" means the shop has a page up but isn't taking orders. "Couldn't check" means our check failed, so we don't know. Always confirm on the shop's page before you buy.</p>
</section>
{region_legend(list(cal_by) + list(teal_by))}
<section class="card" id="calendar">
  <h2>The 2026 Burgundy Edition calendar</h2>
  <p>What Diamine says is inside <a href="#src-diamine">[1]</a>:</p>
  <ul>
    <li>25 inks, every color new to Diamine's range: 24 bottles of 12 ml and one bottle of 30 ml.</li>
    <li>A swatch card set and a collectable pin.</li>
    <li>Eleven ink types: standard, sheen, extreme sheen, scented, shimmer, shimmer and sheen, shimmer and scent, chameleon, pigment, pigment shimmer and pigment chameleon.</li>
    <li>Diamine says all of its pigment inks, shimmer and chameleon versions included, are permanent, waterproof and lightfast. Its page says this about pigment inks only.</li>
    <li>Diamine's page doesn't say which day each door opens. Dromgoole's and Pen Boutique both say the 30 ml bottle is for Christmas Day <a href="#src-shops">[7]</a>.</li>
    <li>Diamine's own UK shop listed it on Oct 26, 2026, and lists it as excluded from discounts (read {diamine_read}). <a href="{E(d["diamine_calendar_url"])}" rel="noopener" target="_blank">Diamine's listing</a>.</li>
  </ul>
  {cal_table}
</section>
<section class="card" id="teal">
  <h2>Teal Edition 50 ml bottles</h2>
  <p>Diamine sells the 25 inks from its 2025 Inkvent calendar, the Teal Edition, as 50 ml bottles <a href="#src-teal">[3]</a>. {E(teal_cal_line)} Diamine's own shop listed these 50 ml bottles on Nov 4, 2026. If that timing holds, the 2026 calendar colors could appear as 50 ml bottles around fall 2027; Diamine hasn't announced it.</p>
  {f'<p>{goulet_line.strip()}</p>' if goulet_line else ""}
  {teal_table}
</section>
<section class="card" id="care">
  <h2>Pen care for pigment and shimmer inks</h2>
  <p>The 2026 calendar includes pigment, shimmer and chameleon inks. Goldspot's listing for a Teal Edition pigment bottle (Mittens) says regular cleaning is required <a href="#src-goldspot">[4]</a>. Cult Pens says Diamine inks, including the shimmer and sheen ones, are safe in fountain pens, and suggests rinsing the pen after use <a href="#src-cultpens">[5]</a>. Dromgoole's says specialty inks with shimmer or other effects work best with broader nibs, and should be shaken gently before filling <a href="#src-drom">[6]</a>.</p>
</section>
<section class="card" id="tips">
  <h2>How do you catch an Inkvent restock?</h2>
  <ul>
    <li><strong>Check more than one shop.</strong> When one shop sells out, another often still has it.{tip_split}{tracker_tip}</li>
    <li><strong>Watch for preorders.</strong>{" Cult Pens' calendar listing is on preorder at our last check." if pbuy_cal else ""} We count preorders as available. A preorder isn't a delivery date, so read the shop's page.</li>
    <li><strong>Don't mistake "not yet on sale" for sold out.</strong> A shop can put a page up before it takes orders.</li>
    <li><strong>Get our alerts.</strong> We check about every 30 minutes and send a free email when a tracked ink comes back. <a href="#alerts">Sign up above</a>; Limited-edition inks is already ticked.</li>
  </ul>
</section>
<h2>How we pick shops</h2>
<p>We check only shops that appear on Diamine's own retailer list <a href="#src-list">[2]</a>, which we read on {diamine_read}. We don't check Diamine's own shop; it's linked above.</p>
<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>
<h2>Sources</h2>
<ol class="sources">
  <li id="src-diamine"><a href="{E(d["diamine_calendar_url"])}" rel="noopener" target="_blank">Diamine Inkvent Calendar 2026, Burgundy Edition</a>, Diamine (maker). Contents, ink types, pigment ink claim, read {diamine_read}.</li>
  <li id="src-list"><a href="{E(d["diamine_retailers_url"])}" rel="noopener" target="_blank">Diamine retailers</a>, Diamine (maker). Our six shops are all on it.</li>
  <li id="src-teal"><a href="{E(d["diamine_teal_calendar_url"])}" rel="noopener" target="_blank">Diamine Inkvent Calendar 2025, Teal Edition</a> and Diamine's 50 ml Teal Edition bottle pages, Diamine (maker). Ink names and types as named in each product title; all 25 of the 50 ml bottles were listed on Nov 4, 2026; read {diamine_read}.</li>
  <li id="src-goldspot"><a href="{E(d["goldspot_mittens_url"])}" rel="noopener" target="_blank">Diamine Inkvent Teal Edition pigment bottled ink, Mittens</a>, Goldspot Pens (a shop we check). "Maintenance: Regular cleaning required"; read {time_tag(d["care_read_at"])}.</li>
  <li id="src-cultpens"><a href="{E(d["cultpens_teal_url"])}" rel="noopener" target="_blank">Diamine Inkvent Teal Edition 50 ml ink</a>, Cult Pens (a shop we check). Safe in fountain pens, including shimmer and sheen; rinse after use; read {time_tag(d["care_read_at"])}.</li>
  <li id="src-drom"><a href="{E(d["dromgooles_mittens_url"])}" rel="noopener" target="_blank">Diamine Mittens 50 ml, Teal Edition</a>, Dromgoole's (a shop we check). Broader nibs and a gentle shake before filling for specialty inks; read {time_tag(d["care_read_at"])}.</li>
  <li id="src-shops">Shop listings for the 2026 calendar at Dromgoole's and Pen Boutique (Christmas Day for the 30 ml bottle). Stock: each shop's public product data, read by our checker; see <a href="about/">how it works</a>.</li>
</ol>
{related_block(fname)}
</article>"""
    art = {"@context": "https://schema.org", "@type": "Article", "headline": "Where to buy Diamine Inkvent 2026",
           "datePublished": published, "dateModified": modified, "url": url_for(fname), "image": OG_IMAGE,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}
    doc = page(fname, "Where to buy Diamine Inkvent 2026", desc, body,
               ld=(crumbs_ld(("guides/", "Guides"), (fname, "Where to buy Diamine Inkvent 2026")), art, faq_ld), og_type="article")
    check_none_claim(fname, doc)
    return fname, doc


# --- Field Notes Quarterly Editions guide (owner approved the idea Dec 13, 2026) ---------------------------------
# Brand facts are a hand-entered snapshot in content/field_notes_quarterly.json (read from fieldnotesbrand.com on the
# date it records). Every stock count and "in stock now" name on the page is computed from data/stock.json at build
# time, so it follows each check. No prices. Shops are only "shops we track": the page never calls one authorized or official.
FN_DATA = json.loads((ROOT / "content/field_notes_quarterly.json").read_text())


def _fn_counts(rows):
    """(in stock or preorder, couldn't check, total) for a list of stock rows."""
    return (sum(r["status"] in BUYABLE for r in rows), sum(r["status"] == "unknown" for r in rows), len(rows))


def _fn_live(rows):
    """Plain live count for a table cell. A failed check is its own number, never folded into 'not in stock'."""
    b, u, n = _fn_counts(rows)
    if not n:
        return "Not on our tracker"
    txt = f"{b} of {n} listings in stock"
    return txt + (f", {u} couldn't check" if u else "")


def build_field_notes_guide():
    fname = FN_GUIDE_SLUG + "/"
    d = FN_DATA
    U = d["urls"]
    headline = "Field Notes Quarterly Editions: what they are and where to buy them"
    title = "Field Notes Quarterly Editions and where to buy"
    desc = ("Field Notes Quarterly Editions: the current Daybook, recent editions and which shops still have them, "
            "how the subscription works, and where to buy.")
    rows = section_products("fieldnotes")
    by_cid = {}
    for r in rows:
        by_cid.setdefault(r["canonical"], []).append(r)
    canon = {c["id"]: c for c in stores["canonical"]}
    fold_of = lambda r: canon.get(r["canonical"], {}).get("fold")
    n_shops = len({r["store_id"] for r in rows})
    last = time_tag(stock["run_finished"])

    def a(u, t):
        return f'<a href="{E(u)}" rel="noopener" target="_blank">{E(t)}</a>'

    def src(k, label="Field Notes"):
        return f'{a(U[k], "[" + label + "]")}'

    # Live: how much of each part of the line is in stock right now.
    q_rows = [r for r in rows if fold_of(r) == "quarterly"]
    c_rows = [r for r in rows if fold_of(r) == "core"]
    s_rows = [r for r in rows if fold_of(r) == "series"]
    qb, cb, sb = _fn_counts(q_rows)[0], _fn_counts(c_rows)[0], _fn_counts(s_rows)[0]
    newest = [e for e in d["editions"][:3] if e["canonical"]]

    # Edition table.
    ed_rows = []
    for e in d["editions"]:
        cid = e["canonical"]
        name = E(e["name"])
        if cid and by_cid.get(cid):
            name = f'<a href="{FIELDNOTES_SLUG}/#{E(cid)}">{name}</a>'
        ed_rows.append(
            f'<tr><td><strong>{name}</strong><br><span class="muted small">FNC-{e["fnc"]} · {E(e["season"])}</span></td>'
            f'<td>{E(e["run"])}</td><td>{E(e["brand_page"])}</td><td>{E(_fn_live(by_cid.get(cid, [])) if cid else "Not on our tracker")}</td></tr>')
    ed_table = ('<div class="table-wrap"><table class="stock fn-editions"><thead><tr><th>Edition</th><th>Run size, as Field Notes states it</th>'
                f'<th>On Field Notes&#x27; own archive page ({E(d["read_on"])})</th><th>Shop listings, live from our last check</th></tr></thead>'
                f'<tbody>{"".join(ed_rows)}</tbody></table></div>')

    # Shops, by region: US first, then Canada, then UK. Bosc leads, then Laywine's (not a Field Notes shop), then the rest.
    def shop_row(s):
        sid = s["id"]
        sr = [r for r in rows if r["store_id"] == sid]
        names = [e["name"] for e in newest if any(r["status"] in BUYABLE for r in by_cid.get(e["canonical"], []) if r["store_id"] == sid)]
        link = d["shops"][sid]
        place = {"takenote": "Toronto", "wonder": "Toronto"}.get(sid, "")
        return (f'<tr><td><a href="{E(s["url"])}" rel="noopener" target="_blank">{E(s["name"])}</a>{region_tag(sid)}'
                f'{(" · " + E(place)) if place else ""}</td>'
                f'<td>{E(_fn_live(sr))}</td>'
                f'<td>{E(names_and(names)) if names else "None of the three newest"}</td>'
                f'<td>{a(link["url"], link["label"])}</td></tr>')

    def region_table(code):
        shops = [s for s in section_shops("fieldnotes") if REGION.get(s["id"]) == code]
        nbuy = lambda s: sum(r["status"] in BUYABLE for r in rows if r["store_id"] == s["id"])
        shops.sort(key=lambda s: (0 if nbuy(s) else 1, shop_priority(s["id"]), -nbuy(s)))
        body = "".join(shop_row(s) for s in shops)
        return ('<div class="table-wrap"><table class="stock fn-shops"><thead><tr><th>Shop</th><th>In stock now</th>'
                '<th>Newest three editions in stock</th><th>Where to look</th></tr></thead>'
                f'<tbody>{body}</tbody></table></div>') if shops else ""

    us_n = len([s for s in section_shops("fieldnotes") if REGION.get(s["id"]) == "US"])
    arch = d["archive"]
    not_sold = names_and(arch["not_sold_out"])

    faq = [
        ("How many Quarterly Editions does Field Notes make a year?",
         "Four. Field Notes says it creates a new Quarterly Limited Edition four times each year, with different designs, papers and themes."),
        ("What is the current Quarterly Edition?",
         "Daybook, the 73rd (FNC-73, Winter 2026). It is an undated pocket planner sold as a 2-Pack, in a limited edition of 30,000 2-Packs."),
        ("Is Daybook a dated yearly planner?",
         "No. Field Notes calls it an undated pocket planner, with weekly spreads."),
        ("Are all Field Notes limited editions sold out?",
         f"Most are marked that way. On Field Notes' archive page ({d['archive_read_at']}), {arch['sold_out']} of the {arch['numbered']} numbered editions said Sold Out. "
         f"Seven showed a price instead: {not_sold}. We didn't test whether those can be added to a cart."),
        ("When is the next Quarterly Edition?",
         "Field Notes lists a pre-order for a subscription starting with its 74th Quarterly Edition, Spring 2027, and says details are sealed until launch. "
         "It gives no name, specs or date, so we don't either."),
        ("Does Field Notes ship outside the US?",
         "Yes. Field Notes says it offers a few international shipping options by mail or FedEx, with the cost calculated at checkout. "
         "It doesn't collect duties, taxes or tariffs on international packages. If any are due, the delivery service collects them when the package arrives."),
        ("What paper does Field Notes use?",
         "Field Notes says most products use 60#T Finch Opaque, and some Quarterly Editions use different paper, sometimes a 70#T. "
         "Daybook's inside pages are Domtar Lynx Opaque 60#T. Expedition is waterproof and tear-proof, and Field Notes says a fountain pen won't work on its synthetic paper."),
        ("Who makes Field Notes, and where?",
         "Field Notes is a joint venture by the Draplin Design Company of Portland, Ore. and Coudal Partners in Chicago, Ill., founded in 2007. "
         "It says all its memo books are printed and manufactured in the U.S.A. Daybook is printed by The Graphic Arts Studio, LLC of Barrington, Ill."),
        ("Do you sell Field Notes?",
         "No. Stationery Drop Watch is a free restock tracker. We check the shops listed above and link to them. We don't sell Field Notes or take orders."),
    ]
    faq_html = "".join(f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(ans)}</p></details>' for q, ans in faq)

    off = [
        (U["limited"], "Field Notes: Limited Editions", "Quarterly program, subscription, current edition, year-long subscription terms"),
        (U["archive"], "Field Notes: Limited Editions archive", f"edition numbers, seasons, run sizes and sold-out marks, read {d['archive_read_at']}"),
        (U["faq"], "Field Notes: Common Questions and Other Information", "ownership, subscriptions, international shipping, paper, page counts"),
        (U["daybook"], "Field Notes: Daybook", "specifications"),
        (U["hunters_moon"], "Field Notes: Hunter's Moon", "edition page"),
        (U["spring_2027"], "Field Notes: Our 74th Quarterly Edition, Spring 2027", "subscription pre-order"),
        (U["retail"], "Field Notes: Retail Locations", "retailer map"),
    ]
    off_items = "".join(f'<li>{a(u, t)}, {E(n)}. Field Notes (maker).</li>' for u, t, n in off)
    shop_src = [
        (U["zakka_about"], "Zakka Joy: About us", "shop based in Beacon, New York"),
        (U["greenstar_contact"], "Greenstar Paperie: Contact us", "shop address in Downers Grove, Illinois"),
        (U["take_note_about"], "Take Note: About us", "shop founded in Toronto"),
        (U["wonder_about"], "Wonder Pens: About us", "store in Toronto"),
    ]
    shop_items = "".join(f'<li>{a(u, t)}, {E(n)}. Shop (own site).</li>' for u, t, n in shop_src)
    shop_items += "<li>The Field Notes collection and example product pages linked in the shop tables above are each shop's own site.</li>"

    body = f"""
<article class="prose guide">
{crumbs(("guides/", "Guides"), (fname, "Field Notes Quarterly Editions"))}
{eyebrow("Guide", "Field Notes", guide_updated(build_field_notes_guide))}
<h1>{E(headline)}</h1>
<p class="lede">Field Notes makes a new limited Quarterly Edition four times a year, and most past editions are marked Sold Out on the maker's own site. This guide covers what a Quarterly Edition is, the current one (Daybook), the recent editions, how the subscription works, and which shops we track still have Field Notes. Shop numbers on this page come from our latest check, so they stay current.</p>
{guide_meta_html("Field Notes", FN_GUIDE_PUBLISHED, guide_updated(build_field_notes_guide), "", FIELDNOTES_SLUG + "/", "Field Notes restock tracker")}
<p class="muted small">How to read this page: edition facts come from Field Notes' own pages, read on {E(d["read_on"])}. Stock counts are live from our <a href="{FIELDNOTES_SLUG}/">Field Notes restock tracker</a> (last check {last}) and move with every check. We don't list prices, because we don't track them.</p>
{signup_for(section="fieldnotes")}

<h2>The short answer</h2>
<ul>
  <li><strong>Quarterly Editions are limited runs.</strong> Field Notes makes four a year, each with its own designs, papers and themes {src("limited")}.</li>
  <li><strong>The current one is Daybook</strong>, the 73rd edition (Winter 2026), an undated pocket planner {src("daybook")}.</li>
  <li><strong>Most past editions are marked Sold Out at the maker.</strong> {arch["sold_out"]} of {arch["numbered"]} numbered editions were marked Sold Out on Field Notes' archive page on {E(d["read_on"])} {src("archive")}.</li>
  <li><strong>Shops are the other route.</strong> We check {n_shops} shops, and the newest editions are the ones to look for first. Counts below are live.</li>
</ul>

<h2>What is a Quarterly Edition?</h2>
<p>Field Notes says that four times each year it creates a new Quarterly Limited Edition incorporating different designs, papers and themes {src("archive")}. Each edition has a number (Daybook is FNC-73) and a stated print run. For the last 12 editions, the runs Field Notes states are between 25,000 and 36,000 packs {src("archive")}. Across its whole archive the sizes it lists run from 5,000 to 60,000, and many early editions list no size {src("archive")}.</p>
<p>Our tracker sorts Field Notes into three groups: Quarterly &amp; Limited Editions, Special Series (National Parks, Explore America and others) and Core Editions (Original Kraft, Pitch Black and others). This guide focuses on the Quarterly Editions.</p>

<h2>What is the current Field Notes Quarterly Edition?</h2>
<p>Daybook is the 73rd Quarterly Edition. Field Notes describes it as an undated pocket planner, a limited edition of 30,000 2-Packs {src("daybook")}.</p>
<ul>
  <li><strong>Size and pages:</strong> 3½" × 5½" (89 × 140 mm), a weekly planner with 60 pages {src("daybook")}.</li>
  <li><strong>Layout:</strong> weekly spreads with ruled days on the left and blank graph pages on the right, plus extra graph pages, a built-in pocket, a calendar card with the next four years, and reference charts {src("daybook")}.</li>
  <li><strong>Build:</strong> a Neenah "Red Pepper" 100# cover with white foil stamp, a Domtar Lynx Opaque 60#T interior, saddle-stitched with four staples {src("daybook")}.</li>
  <li><strong>Where it's printed:</strong> The Graphic Arts Studio, LLC, Barrington, Ill. {src("daybook")}.</li>
</ul>
<p>Right now, {E(_fn_live(by_cid.get("fn-daybook", [])))} on our tracker. <a href="{FIELDNOTES_SLUG}/#fn-daybook">See which shops</a>.</p>

<h2>Which recent Field Notes editions can you still buy?</h2>
<p>This table covers the last 12 Quarterly Editions, FNC-62 to FNC-73. The first three columns are Field Notes' own figures as of {E(d["read_on"])}. The last column is live from our tracker and changes with each check. Heartland and Hatch, older editions we also track, aren't in this table.</p>
{ed_table}
<p class="muted small">"Not marked sold out" means Field Notes' archive page showed a price instead of "Sold Out" {src("archive")}. Run sizes are as Field Notes states them. For 1943 its own pages give two different sizes, so we leave it out.</p>

<h2>How many editions are sold out?</h2>
<p>On Field Notes' archive page ({E(d["archive_read_at"])}), {arch["sold_out"]} of the {arch["numbered"]} numbered editions said Sold Out. The seven that showed a price were {E(not_sold)} {src("archive")}. Subscriptions are marked sold out for every edition except Daybook {src("archive")}.</p>
<p>In the shops we track, right now {qb} of {len(q_rows)} Quarterly and limited-edition listings are in stock, compared with {cb} of {len(c_rows)} core-line listings and {sb} of {len(s_rows)} special-series listings. Each shop has its own stock, and an edition that's gone at one shop can still be at another. The <a href="{FIELDNOTES_SLUG}/#fold-quarterly">tracker's Quarterly section</a> shows every edition, pack by pack.</p>

<h2>Should you subscribe or buy from a shop?</h2>
<h3>The subscription</h3>
<ul>
  <li><strong>What you get:</strong> a subscription begins with 2 packs of the edition you start with, followed by 2 packs (or equivalent) of the next 3 editions. That's four editions, one a quarter {src("faq")}.</li>
  <li><strong>Extras:</strong> subscribers get 10% off while the subscription is active, plus occasional items only for subscribers {src("faq")}.</li>
  <li><strong>The 2026 subscription starts with Daybook.</strong> You get two 2-Packs of Daybook and a subscriber-exclusive recreation of J.L. O'Conner's "Peerless Perpetual Calendar," a paper calculator from 1900, in a custom subscriber box by artist Jen Farrell of Starshaped Press. The Spring, Summer and Fall editions follow as they are released {src("limited")}.</li>
  <li><strong>Shipping:</strong> year-long subscriptions ship free in the U.S.A. For other countries there is a one-time shipping charge at checkout that covers all four shipments {src("limited")}.</li>
  <li><strong>Renewal:</strong> Field Notes sends a reminder to renew when your 4th shipment is shipping, and you can turn on Auto-Renew in your account {src("faq")}.</li>
  <li><strong>Spring 2027:</strong> Field Notes lists a pre-order for a subscription starting with its 74th Quarterly Edition, Spring 2027. Its page says only "Our lips are sealed until the launch." No name, specs or date has been given {src("spring_2027")}.</li>
</ul>
<h3>Buying from a shop</h3>
<p>A shop lets you buy a single edition or pack, in the edition you want. The tradeoff is that you depend on what that shop has, and a limited edition can sell out. Field Notes also sells direct on its own store ({a(U["store"], "fieldnotesbrand.com")}). It offers free U.S. shipping over a minimum order {src("faq")}. A subscription is a way to get each new edition without watching for restocks.</p>

<h2>Where can you buy Field Notes Quarterly Editions?</h2>
<p>These are shops we track, not a list from Field Notes. We don't call any of them authorized or official. Field Notes has a {a(U["retail"], "retailer map")} that says its products are carried in hundreds of retail locations worldwide and recommends calling your local shop first. We could read only part of the map. In that part, Atlas Stationers in Chicago is listed. We can't say which of the other shops are on it, so we don't. Counts are live as of our last check ({last}).</p>
<h3>United States ({us_n} shops)</h3>
<p class="muted small">Bosc Paper Supply Co. is listed first. Shops with stock come before shops without.</p>
{region_table("US")}
<h3>Canada</h3>
{region_table("CA")}
<h3>United Kingdom</h3>
{region_table("UK")}
<p class="muted small">Country tags show where each shop is based, not where it ships. Zakka Joy and Greenstar Paperie are in the United States, Take Note and Wonder Pens are in Toronto, and Hunter Paper Co is in the UK, from the shops' own pages. For shipping, check each shop.</p>

<h3>Core line vs limited editions</h3>
<p>The core group on our tracker (Original Kraft, Pitch Black, Expedition, Steno, Front Page, Week Planner and more) is the standard line, while a Quarterly Edition is a limited run. Right now our tracker has {cb} of {len(c_rows)} core listings in stock, and {qb} of {len(q_rows)} Quarterly and limited-edition listings. Page counts vary: Field Notes says its smaller memo books have 48 pages, the Steno has 80, the Pitch Black notebook has 64 and the Front Page has 70 {src("faq")}.</p>

<h3>Buying direct</h3>
<p>Field Notes says it ships internationally by mail or FedEx, with shipping costs calculated at checkout. It doesn't collect duties, taxes or tariffs on international packages, so the delivery service may collect them when the package arrives {src("faq")}.</p>

<h2>How do you get an alert for the next edition?</h2>
<p>Our <a href="{FIELDNOTES_SLUG}/">Field Notes restock tracker</a> checks {n_shops} shops about every 30 minutes and shows each Quarterly Edition pack by pack. To get an email when something restocks, <a href="#alerts">tick the Field Notes box in the signup at the top of this page</a>. You can also add the other trackers.</p>
<p>For news from the maker itself, Field Notes says its email list members get early notice on offers and new releases, including Quarterly Editions {src("store")}.</p>
<p class="muted small">How this page stays current: the stock counts are rebuilt from our latest check each time, so they update on their own. The edition facts, run sizes and the sold-out count are a dated snapshot from Field Notes' pages, and we update them when a new edition appears.</p>

<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>

<h2>Related</h2>
<ul>
  <li><a href="{FIELDNOTES_SLUG}/">Field Notes restock tracker</a></li>
  <li><a href="{EVERYDAY_SLUG}/">Everyday notebooks restock tracker</a></li>
  <li><a href="{DG_GUIDE_SLUG}/">Best dot grid journals compared</a></li>
</ul>

<h2>Sources</h2>
<p class="muted small">Field Notes' pages were read on {E(d["read_on"])}. Stock comes from each shop's public product data, read by our checker (see <a href="about/">how it works</a>). Field Notes has not reviewed this page.</p>
<h3>From Field Notes</h3>
<ol class="sources">{off_items}</ol>
<h3>Shop pages</h3>
<ol class="sources">{shop_items}</ol>
{related_block(fname)}
</article>"""
    art = {"@context": "https://schema.org", "@type": "Article", "headline": headline,
           "datePublished": FN_GUIDE_PUBLISHED, "dateModified": max(FN_GUIDE_PUBLISHED, guide_modified(build_field_notes_guide)), "url": url_for(fname), "image": OG_IMAGE,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": ans}} for q, ans in faq]}
    doc = page(fname, title, desc, body,
               ld=(crumbs_ld(("guides/", "Guides"), (fname, "Field Notes Quarterly Editions")), art, faq_ld), og_type="article")
    check_none_claim(fname, doc)
    return fname, doc


def build_adhd_guide():
    """Owner-approved ADHD and neurodivergent journals guide (Dec 23, 2026)."""
    fname = ADHD_GUIDE_SLUG + "/"
    headline = "ADHD and neurodivergent journals: pick what fits, and skip days without guilt"
    title = "ADHD & Neurodivergent Journals: Pick What Fits"
    desc = ("Short, no-pressure guide to ADHD and neurodivergent journals: brain dumps, evening wind-downs, "
            "trackers and dot grid, plus why skipped days don't count.")
    guide_updated(build_adhd_guide)
    modified = guide_modified(build_adhd_guide)
    updated = dt.date.fromisoformat(modified).strftime("updated %b %Y")
    faq = [
        ("What's a good journal for ADHD or neurodivergent adults?",
         "Look for undated pages, simple layouts and low-pressure prompts, so skipping days doesn't leave a trail of blank dates. Brain dump journals like our own Dump First, Sort Later are built around that idea."),
        ("Do I have to journal every day?",
         "No. Missing a day, a week or a month isn't failure. Flip to the next blank page and keep going."),
        ("What's a brain dump journal?",
         "A place to get everything out of your head onto paper first, without organizing it as you go. You can sort it later, or not at all."),
        ("Should I buy a new journal after a long break?",
         "You don't need to. An undated journal lets you pick up on the next blank page, whenever you come back."),
    ]
    faq_html = "".join(f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(ans)}</p></details>' for q, ans in faq)
    body = f"""
<article class="prose guide">
{crumbs(("guides/", "Guides"), (fname, "ADHD and neurodivergent journals"))}
{eyebrow("Guide", "Journals", updated)}
<h1>{E(headline)}</h1>
<p class="lede">A journal doesn't have to be daily to count. If you haven't opened yours in a day, a week, or a month, you haven't failed. You don't need a fresh notebook or a clean start on Monday. Flip to the next blank page and keep going.</p>
{guide_meta_html("Journals", ADHD_GUIDE_PUBLISHED, updated, "", DOTGRID_SLUG + "/", "Dot grid journal restock tracker")}
{signup()}

<h2>The short version</h2>
<ul>
  <li><strong>Pick undated.</strong> Blank dates can feel like a record of missed days. Undated pages just wait for you.</li>
  <li><strong>Make the bar low.</strong> One word, one line or one messy list is an entry.</li>
  <li><strong>Match the journal to the problem.</strong> A brain dump, a quick evening wind-down, a tracker or a blank dot grid each suit a different kind of stuck.</li>
</ul>

<h2>Pick by what trips you up</h2>
<p><strong>Your head feels like 47 open tabs?</strong> Try a brain dump journal.</p>
<p><a href="shop/dump-first-sort-later/">Dump First, Sort Later</a> is our own undated A5 journal, sold on Amazon. Every core spread has an open 5 mm dot grid page for a fast, messy brain dump, facing an optional triage page sorted by energy: up to 3 focus moves, 4 low-battery wins and a compost bin for things you're letting go.</p>
<p>It also has 64 task slicers that break a big task into a 2-minute first step and 3 tiny next slices, plus clean-slate reset pages for a no-guilt fresh start. Every prompt is optional, and one word counts as an entry.</p>
<p><strong>Bedtime thoughts won't switch off?</strong> Try a short evening journal.</p>
<p><a href="shop/5-minute-shutdown/">5-Minute Shutdown</a> is our own undated A5 evening journal, sold on Amazon. Each night is one page with three short prompts: On my mind, Tomorrow's one thing and One small win. It has 120 undated nights, so you can start any day and skip nights without guilt. There are no streaks to keep.</p>
<p><strong>You like seeing patterns?</strong> Try a habit and mood tracker.</p>
<p>Our <a href="shop/habit-and-mood-tracker-journal/">Habit &amp; Mood Tracker Journal</a> is our own undated 12-month journal, sold on Amazon, with a habit tracker, a 31-day mood log and a month review for each month, plus a two-page weekly check-in for all 52 weeks. Because it's undated, you can pick it back up after a break without wasted pages.</p>
<p><strong>You'd rather have a blank page?</strong> Try a dot grid journal.</p>
<p>A dot grid journal gives you open pages for lists, notes, sketches and trackers, set up however you like. For setups that are ready out of the box, see our <a href="{DG_GUIDE_SLUG}/">dot grid journal comparison</a>. The Scribbles That Matter Dotted Journal Pro comes with numbered pages, an index and a key, and the Leuchtturm1917 Hardcover Medium (A5) has numbered pages and a blank table of contents. Live stock is on the <a href="{DOTGRID_SLUG}/">dot grid journal tracker</a>.</p>
<p><strong>You want pages built your way?</strong> <a href="{PRINT_DROP_URL}" rel="noopener" target="_blank">The Print Drop</a> is our tool for making custom planner pages. You can start from templates like the Done List or the Full-Energy / Low-Energy Day page, then print them at home.</p>

<h2>Skipped some days? Here's what to do</h2>
<ol>
  <li><strong>Don't catch up.</strong> You don't owe the blank pages anything.</li>
  <li><strong>Don't start over.</strong> The pages you already filled still count.</li>
  <li><strong>Write today's date on the next blank page</strong> and start from there.</li>
  <li><strong>Keep it tiny.</strong> One line is plenty for a comeback.</li>
</ol>
<p>Coming back is the habit that matters, not doing it every day.</p>

<h2>A few things that make journaling easier</h2>
<ul>
  <li><strong>Keep it where you'll see it.</strong> A journal in a drawer is easy to forget.</li>
  <li><strong>Use a pen you like.</strong> If writing feels good, you're more likely to come back.</li>
  <li><strong>Pair it with something you already do,</strong> like your morning coffee or getting into bed.</li>
  <li><strong>Let it be messy.</strong> Spelling, neatness and straight lines don't matter here.</li>
</ul>
<p>These journals are organizing and reflection tools, not medical or mental health advice.</p>

<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>

<p><strong>Related:</strong> <a href="shop/dump-first-sort-later/">Dump First, Sort Later</a> · <a href="shop/5-minute-shutdown/">5-Minute Shutdown</a> · <a href="shop/habit-and-mood-tracker-journal/">Habit &amp; Mood Tracker Journal</a> · <a href="{DG_GUIDE_SLUG}/">Best dot grid journals compared</a> · <a href="{DOTGRID_SLUG}/">Dot grid journal restock tracker</a> · <a href="shop/">Our shop</a></p>
{related_block(fname)}
</article>"""
    art = {"@context": "https://schema.org", "@type": "Article", "headline": headline,
           "datePublished": ADHD_GUIDE_PUBLISHED, "dateModified": modified, "url": url_for(fname), "image": OG_IMAGE,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": ans}} for q, ans in faq]}
    doc = page(fname, title, desc, body,
               ld=(crumbs_ld(("guides/", "Guides"), (fname, "ADHD and neurodivergent journals")), art, faq_ld), og_type="article")
    check_none_claim(fname, doc)
    return fname, doc


# Shops that published a 2026 Christmas last-order date, in the table order on the guide.
# Quotes and URLs were read from each shop's own page at XMAS_CHECKED. Do not infer a missing date.
XMAS_POSTED_IDS = ("laywines", "goulet", "yoseka", "mlovewell", "lovenotebooks", "baum", "blesket", "kinousa", "minimaru", "papermouse", "milligram", "penboutique", "jennibick", "greenstar", "atlas", "jetpens", "cultpens")
GUIDE_BLURBS[ACW_SLUG + "/"] = "Got a gift card or Christmas money? Hobonichi restocks first, then live stock and New Year shipping notes for every shop we track."

GUIDE_BLURBS[XMAS_SLUG + "/"] = (
    f"Last day to order for Christmas 2026: {len(XMAS_POSTED_IDS)} shops have posted a cutoff, "
    "the rest are marked not posted yet, plus USPS, UPS and FedEx ship-by dates.")


def tracked_shop_names():
    """Display names for every shop we list: checked stock, link-only, and not-checked (JetPens)."""
    names = {}
    for row in stock["products"]:
        names[row["store_id"]] = row["store"]
    for row in stock.get("link_only") or []:
        names[row["id"]] = row["name"]
    for row in stock.get("not_checked") or []:
        names[row["id"]] = row["name"]
    return names


# Order-by dates already written in the shop cells below. US and Canada are judged on the
# America/Detroit calendar day. Australia is judged on Sydney's calendar day, which is ahead
# of Detroit in the evening, so a Dec 15 Australian cutoff is not still ahead once Sydney is Dec 16.
XMAS_AHEAD_ZONE = {"US": DETROIT, "CA": DETROIT, "AU": ZoneInfo("Australia/Sydney")}
XMAS_AHEAD = (
    (dt.date(2026, 12, 15), "US", "Goulet's Standard in the US"),
    (dt.date(2026, 12, 15), "AU", "Minimaru's Parcel Post to Victoria"),
    (dt.date(2026, 12, 15), "AU", "Minimaru's Express Post to Western Australia"),
    (dt.date(2026, 12, 15), "AU", "Minimaru's Express Post to the Northern Territory"),
    (dt.date(2026, 12, 15), "AU", "Milligram's Standard Shipping to VIC, NSW, QLD and SA"),
    (dt.date(2026, 12, 16), "US", "Yoseka's order-by date"),
    (dt.date(2026, 12, 16), "US", "Lovenotebooks' priority shipping"),
    (dt.date(2026, 12, 16), "AU", "Minimaru's Express Post to Victoria"),
    (dt.date(2026, 12, 16), "AU", "Minimaru's Express Post to NSW, ACT, Qld, SA and Tas"),
    (dt.date(2026, 12, 16), "US", "The Paper Mouse's Standard Shipping"),
    (dt.date(2026, 12, 17), "CA", "Laywine's Standard to Toronto, the GTA, Montreal, Calgary and Vancouver"),
    (dt.date(2026, 12, 17), "US", "The Paper Mouse's USPS Priority Mail"),
    (dt.date(2026, 12, 17), "US", "Jenni Bick's Standard Shipping"),
    (dt.date(2026, 12, 18), "US", "Lovenotebooks' express shipping"),
    (dt.date(2026, 12, 18), "CA", "Blesket's online order-by date"),
    (dt.date(2026, 12, 18), "US", "The Paper Mouse's USPS Priority Mail Express"),
    (dt.date(2026, 12, 18), "AU", "Milligram's Express Shipping to VIC, NSW, QLD and SA"),
    (dt.date(2026, 12, 18), "AU", "Milligram's Express Shipping to NT and WA"),
    (dt.date(2026, 12, 18), "US", "Pen Boutique's Ground"),
    (dt.date(2026, 12, 19), "CA", "Laywine's Expedited to Canada excluding territories"),
    (dt.date(2026, 12, 21), "US", "Goulet's FedEx 2Day in the US"),
    (dt.date(2026, 12, 21), "US", "Pen Boutique's Expedited"),
    (dt.date(2026, 12, 21), "US", "Jenni Bick's 2 Day Air"),
    (dt.date(2026, 12, 21), "US", "Atlas Stationers' Express Shipping"),
    (dt.date(2026, 12, 21), "US", "JetPens with FedEx Standard Overnight"),
    (dt.date(2026, 12, 22), "CA", "Laywine's Express to Canada excluding territories"),
    (dt.date(2026, 12, 22), "US", "Goulet's FedEx Overnight in the US"),
    (dt.date(2026, 12, 22), "US", "Jenni Bick's Next Day Air"),
    (dt.date(2026, 12, 23), "CA", "Blesket's store pickup"),
    (dt.date(2026, 12, 24), "US", "The Paper Mouse's in-store pickup"),
    (dt.date(2026, 12, 24), "CA", "Laywine's GTA same-day"),
    (dt.date(2026, 12, 24), "US", "Jenni Bick's in-store pickup"),
)

def christmas_ahead_sentence(now=None):
    """The earliest shop order-by date that has not finished in that shop's zone."""
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=DETROIT)
    open_ = []
    for day, zone, label in XMAS_AHEAD:
        if now.astimezone(XMAS_AHEAD_ZONE[zone]).date() <= day:
            open_.append((day, label))
    if not open_:
        return "The shop order-by dates we read have passed. The table still has each shop's wording."
    earliest = min(day for day, _label in open_)
    labels = [label for day, label in open_ if day == earliest]
    when = f"{earliest.strftime('%A')}, {earliest.strftime('%b')} {earliest.day}"
    word = "date" if len(labels) == 1 else "dates"
    verb = "is" if len(labels) == 1 else "are"
    return f"The earliest shop {word} still ahead {verb} {when} ({names_and(labels)})."

def hobonichi_new_year_xmas_note():
    """Visible note on the Christmas guide, outside the cutoff table.

    Hobonichi's December 16, 2026 notice is a New Year shipping schedule. December 27
    is not a Christmas delivery date, so the shop stays in the not-posted list.
    A morning refresh that rewrites shop rows must keep the call to this function.
    """
    return """<section class="card" id="hobonichi-new-year">
  <h2>Hobonichi posted a New Year shipping schedule, not a Christmas cutoff</h2>
  <p>Hobonichi Online Store (official) has not posted a last day to order for Christmas delivery. It stays off the Christmas cutoff table. On December 16, 2026 it posted a separate notice, Notice of shipping and inquiries during the New Year Holidays. From December 26, 2026 to January 5, 2027 Japan time, the Hobonichi Store is closed. That schedule is not a Christmas delivery cutoff. <a href="#src-xmas-21">[21]</a> The shipping dates from that notice are on our <a href="/hobonichi-2027/#ordering-direct">2027 calendar</a>.</p>
</section>"""


def build_christmas_cutoffs():
    """Last day to order for Christmas delivery (2026): only dates each shop published, plus carrier dates."""
    fname = XMAS_SLUG + "/"
    checked = time_tag(XMAS_CHECKED)
    names = tracked_shop_names()
    missing = [sid for sid in XMAS_POSTED_IDS if sid not in names]
    if missing:
        raise SystemExit(f"Christmas cutoff guide: posted shop id not in stock data: {missing}")
    not_posted = sorted(((sid, name) for sid, name in names.items() if sid not in XMAS_POSTED_IDS),
                        key=lambda item: (shop_priority(item[0]), item[1].casefold()))
    n_posted = len(XMAS_POSTED_IDS)
    n_waiting = len(not_posted)
    missing_region = [sid for sid in names if not region_tag(sid)]
    if missing_region:
        raise SystemExit(f"Christmas cutoff guide: no country tag in stores.json for {missing_region}")

    def shop_name_cell(sid):
        """Shop name with the same country badge the trackers use, on the line under the name."""
        return f'{E(names[sid])}<br>{region_tag(sid).lstrip()}'

    def src(n, label):
        return f'<a href="#src-xmas-{n}">{E(label)}</a>'

    rows = [
        ("laywines",
         "The Standard cutoff to Canada territories, Monday, November 30, 2026, has passed, and so has the Monday, December 14, 2026 cutoff "
         "with Standard to the rest of Canada and with Standard International outside Canada. "
         "The Standard cutoff to Toronto, the GTA, Montreal, Calgary and Vancouver, Thursday, December 17, 2026, has passed too.<br>"
         "The Expedited cutoff to Canada excluding territories, Saturday, December 19, 2026, has passed. "
         "The Express cutoff to Canada excluding territories, Tuesday, December 22, 2026, has passed. "
         "GTA same-day: order by 11:00 a.m. (ET) on Thursday, December 24, 2026.<br>"
         '<span class="muted small">Dates are guidelines only, for delivery by Friday, December 25, 2026. A US-destination table is not posted.</span>',
         src(1, "[1]")),
        ("goulet",
         "<strong>United States.</strong> The FedEx Overnight cutoff, Tuesday, December 22, has passed. The FedEx 2Day cutoff, Monday, December 21, has passed. "
         "The Standard cutoff, Tuesday, December 15, has passed.<br>"
         "<strong>International.</strong> Order ASAP with Standard International. "
         "The FedEx Priority cutoff, Friday, December 11, has passed, and so has the FedEx Economy cutoff, Monday, December 7.<br>"
         '<span class="muted small">FedEx processing: orders in by 11 AM ET ship the same business day. '
         'On our Dec 24, 2026 check, the announcement bar reads "Our office/warehouse will be closed on December 24 &amp; 25. We\'ll resume shipping on Monday Dec 28."</span>',
         src(2, "[2]")),
        ("yoseka",
         "The order-by date, Wednesday, December 16, has passed. That date was so the shop could ship in time for the holidays. "
         "Shipping method is not stated. An international cutoff is not posted. "
         "Online shipping pauses from December 25 to January 1 and resumes on January 2.",
         src(3, "[3]")),
        ("mlovewell",
         "The order-by date, Monday, December 14, has passed. That date was to get it by Friday, December 25. "
         "Shipping method is not stated. An international cutoff is not posted (the shop ships to Canada, Australia and the UK). "
         "Delivery times are not guaranteed, and there may be shipping delays through January 2027.",
         src(4, "[4]")),
        ("lovenotebooks",
         "The express shipping cutoff, Friday, December 18, has passed. "
         "The priority shipping cutoff, Wednesday, December 16, has passed, and so has the standard shipping cutoff, Monday, December 14. "
         "Those dates were for domestic USA shipments to arrive before Christmas. "
         "An international cutoff is not posted. Engraving adds three weeks. "
         "The calendar does not print the year; its page was last updated October 10, 2026.",
         src(5, "[5]")),
        ("baum",
         "The order-by date, Monday, December 7, has passed. That date was for receiving your package before Thursday, December 24, so it could be picked up by the "
         "shipping carriers before their holiday delivery cutoff. "
         "Shipping method is not stated. An international cutoff is not posted. "
         "The announcement does not print the year; it was on the shop's homepage when we read it.",
         src(6, "[6]")),
        ("blesket",
         "The online order-by date to receive an online order before Christmas, Friday, December 18, has passed. "
         "The store pickup cutoff, Wednesday, December 23, has passed. The store is closed from Thursday, December 24, 2026 to Monday, January 4, 2027. "
         "Shipping method is not stated. This is a Canada online cutoff, not a US cutoff.<br>"
         '<span class="muted small">On our Dec 22, Dec 23 and Dec 24, 2026 checks, the page no longer showed the December 18 online order-by date and noted that the online store stays open all through the holidays.</span>',
         src(7, "[7]")),
        ("kinousa",
         "The order-by date, Thursday, December 3, has passed. Shipping method is not stated. Christmas delivery is not guaranteed. "
         "The banner does not print the year.",
         src(8, "[8]")),
        ("minimaru",
         "<strong>Australia.</strong> All of Minimaru's 2026 order-by dates have passed. "
         "The Express Post cutoff to Victoria, Wednesday, December 16, has passed; the Parcel Post cutoff there, Tuesday, December 15, has passed. "
         "The Express Post cutoff to NSW, ACT, Qld, SA and Tas, Wednesday, December 16, has passed; the Parcel Post cutoff there, Monday, December 14, has passed. "
         "The Express Post cutoff to Western Australia, Tuesday, December 15, has passed; the Parcel Post cutoff there, Friday, December 11, has passed. "
         "The Express Post cutoff to the Northern Territory, Tuesday, December 15, has passed; the Parcel Post cutoff there, Wednesday, December 9, has passed. "
         "The shop says it will keep packing and shipping, but new orders may arrive after Christmas.<br>"
         "<strong>New Zealand.</strong> The Parcel Post cutoff, Wednesday, December 2, has passed. Express Post is not available.<br>"
         '<span class="muted small">Dates are for metro areas; outside a metro area, order a few days earlier. '
         "Lord Howe, Norfolk, Christmas and Cocos Islands have earlier cutoffs, so contact the shop first. "
         "A cutoff for other countries is not posted.</span>",
         src(9, "[9]")),
        ("papermouse",
         "<strong>United States.</strong> The USPS Priority Mail Express cutoff, 4pm ET on Friday, December 18, has passed, and so have "
         "the USPS Priority Mail cutoff, 4pm ET on Thursday, December 17, and the Standard Shipping cutoff, 4pm ET on Wednesday, December 16. "
         "Those dates were to receive it by December 25.<br>"
         "<strong>In-store pickup.</strong> Order by 2 pm on Thursday, December 24.<br>"
         '<span class="muted small">The shop says these dates follow USPS guidelines, apply only to orders within the US, and are not a guarantee. '
         "An international cutoff is not posted. Order processing may take up to 5 to 7 business days in the holiday season.</span>",
         src(10, "[10]")),
        ("milligram",
         "<strong>Australia.</strong> The Express Shipping cutoff to VIC, NSW, QLD and SA, Friday, December 18, has passed; the Standard Shipping cutoff there, Tuesday, December 15, has passed; "
         "the Express Shipping cutoff to NT and WA, Friday, December 18, has passed too; the Standard Shipping cutoff there, Friday, December 11, has passed.<br>"
         "<strong>New Zealand and international.</strong> The Express Shipping cutoff, Monday, December 14, has passed. A Standard Shipping date is not listed.<br>"
         '<span class="muted small">Orders must be placed before 11:59 pm on the date listed. Add 4 days for personalisation orders. '
         "The table does not print the year. The shop says it can no longer ship to the United States, as of Aug 26, 2025.</span>",
         src(11, "[11]")),
        ("penboutique",
         "The Expedited cutoff, Monday, December 21, has passed. "
         "The Ground cutoff, Friday, December 18, has passed. "
         "An international cutoff is not posted.<br>"
         '<span class="muted small">The announcement does not print the year; the same homepage dates its Twelve Days of Christmas offers '
         "with weekdays (Friday, Dec 18), which match 2026.</span>",
         src(12, "[12]")),
        ("jennibick",
         "The Next Day Air cutoff, Tuesday, December 22, has passed. The 2 Day Air cutoff, Monday, December 21, has passed. "
         "The Standard Shipping cutoff, Thursday, December 17, has passed. "
         "<strong>In-store pickup.</strong> Choose in-store pickup until Thursday, December 24 at noon. "
         "An international cutoff is not posted.<br>"
         '<span class="muted small">On our Dec 23 and Dec 24, 2026 checks, the announcement bar on both the homepage and Holiday Gift Shop page reads '
         '"christmas delivery is no longer guaranteed choose IN-STORE PICKUP until Thursday Noon", '
         'while the Holiday Gift Shop page still shows "ORDER BY DEC 22 WITH NEXT DAY AIR". '
         "Neither prints the year.</span>",
         src(13, "[13]")),
        ("greenstar",
         "The online ordering deadline for delivery by Christmas, Tuesday, December 15, has passed. "
         "The shop says orders placed after December 15 are not guaranteed to arrive by Christmas. "
         "Shipping method is not stated. An international cutoff is not posted.<br>"
         '<span class="muted small">The homepage banner and announcement bar do not print the year. Neither was on the shop on Dec 16, 2026; both were showing again on our Dec 22, Dec 23 and Dec 24, 2026 checks, and checkout notes the December 15 deadline has passed.</span>',
         src(14, "[14]")),
        ("atlas",
         "The Express Shipping cutoff, Monday, December 21, has passed. "
         "An international cutoff is not posted.<br>"
         '<span class="muted small">The shop\'s shipping page says "Need it by Christmas? Order by 12/21 and choose Express Shipping." '
         "It does not print the year; it first appeared on our Dec 18, 2026 check.</span>",
         src(15, "[15]")),
        ("jetpens",
         "The FedEx Standard Overnight cutoff, Monday, December 21, has passed. "
         "The page says to choose FedEx 2Day for orders placed December 5 to 20, and Free Shipping on eligible orders or any available FedEx method through December 4. "
         "An international cutoff is not posted.<br>"
         '<span class="muted small">The shop\'s Shipping Information page lists these under "Christmas Shipping Deadlines", '
         "with the line \"For delivery by Christmas, choose a shipping method based on your order date.\" "
         "It does not print the year; we first read it on our Dec 21, 2026 check.</span>",
         src(22, "[22]")),
        ("cultpens",
         "<strong>United Kingdom.</strong> The Royal Mail Special Delivery cutoff, Sunday, December 20, has passed. "
         "The shop says orders placed up until the 20th with Special Delivery should still arrive in time for Christmas, but things get a bit risky after that.<br>"
         "<strong>Outside the UK.</strong> The shop says it is too late for anything but digital gift cards.<br>"
         '<span class="muted small">The page does not print the year; its Shopify updated timestamp is December 17, 2026.</span>',
         src(23, "[23]")),
    ]
    table = (
        '<div class="table-wrap"><table class="stock">'
        "<thead><tr><th>Shop</th><th>Last day to order</th><th>Source</th></tr></thead><tbody>"
        + "".join(
            f'<tr data-store="{E(sid)}" data-country="{E(REGION[sid])}"><td>{shop_name_cell(sid)}</td><td>{cell}</td><td>{source}</td></tr>'
            for sid, cell, source in rows)
        + "</tbody></table></div>"
    )
    waiting = (
        '<div class="table-wrap"><table class="stock">'
        "<thead><tr><th>Shop</th></tr></thead><tbody>"
        + "".join(
            f'<tr data-store="{E(sid)}" data-country="{E(REGION[sid])}"><td>{shop_name_cell(sid)}</td></tr>'
            for sid, _name in not_posted)
        + "</tbody></table></div>"
    )
    faq = [
        ("How current are these dates?",
         "We opened each shop's page and each carrier's page on Thursday, Dec 24, 2026, around 7:19 AM ET. "
         "A shop can change a cutoff after we read it, so confirm on the shop's page before you order."),
        ("Why do so many shops say not posted yet?",
         "We only list a date when the shop itself published a 2026 Christmas or holiday order cutoff. "
         "A page that still shows an older year, or a general shipping-time estimate, is not a 2026 cutoff. "
         "Some shops may post a date later."),
        ("Do these dates guarantee delivery by Christmas?",
         "No. Several shops say the dates are guidelines, or that Christmas delivery is not guaranteed. "
         "Carriers also say their dates can change."),
        ("What about international orders?",
         "Only some shops published a separate international cutoff. If a shop did not, we say that in the table. "
         "Laywine's is a Canadian shop and posts Canada and international dates, not a US table. "
         "Blesket's cutoff is for Canada online orders. "
         "Minimaru is an Australian shop and posts Australia and New Zealand dates, not a US table. "
         "Milligram is an Australian shop and posts Australia, New Zealand and international dates; it says it no longer ships to the US. "
         "Cult Pens is a UK shop; its Christmas Delivery note covers UK Special Delivery (December 20) and says it is too late outside the UK for anything but digital gift cards."),
        ("Are the USPS, UPS and FedEx dates the shops' dates?",
         "No. Those are recommended send-by or last-ship dates from the carriers' own 2026 pages. "
         "They are here as context, not as a substitute for a shop's cutoff."),
    ]
    faq_html = "".join(
        f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a)}</p></details>' for q, a in faq)
    desc = (f"Which stationery shops have posted a last day to order for Christmas 2026? "
            f"{n_posted} have, with each cutoff, plus USPS, UPS and FedEx ship-by dates.")
    if christmas_archived():  # from Dec 26, 2026: archived phrasing, same as the archived guide blurb
        desc = XMAS_ARCHIVE_BLURB
    guide_updated(build_christmas_cutoffs)  # records the template date that guide_modified() and the sitemap read
    published = XMAS_PUBLISHED
    modified = max(published, guide_modified(build_christmas_cutoffs))
    title = "Last day to order stationery for Christmas delivery, shop by shop (2026)"
    body = f"""
<article class="prose guide xmas-cutoffs">
{crumbs(("guides/", "Guides"), (fname, "Christmas delivery order dates (2026)"))}
{christmas_archive_notice()}<p class="eyebrow">Guide · Christmas delivery 2026 · checked {checked}, {n_posted} shops have posted a cutoff</p>
<h1>{title}</h1>
<p class="lede">Some stationery shops have posted a last day to order if you want a Christmas delivery in 2026. This page lists only those dates, taken from each shop's own page, plus recommended ship-by dates from USPS, UPS and FedEx. We last opened every source on Thursday, Dec 24, 2026, around 7:19 AM ET. Dates can change, so confirm on the shop's page before you order.</p>
{guide_meta_html("Shipping", XMAS_PUBLISHED, guide_updated(build_christmas_cutoffs), "")}
{signup()}
<section class="card" id="quick">
  <h2>When is the last day to order stationery for Christmas delivery?</h2>
  <ul>
    <li>{E(christmas_ahead_sentence())}</li>
    <li><strong>{n_posted} shops we list</strong> have published a 2026 Christmas or holiday order cutoff. The other {n_waiting} have not posted one yet.</li>
    <li>This guide covers all {n_posted + n_waiting} shops we list. We stock-check {N_STORES} of them, and the rest are listed as links, so {n_posted} posted plus {n_waiting} not yet adds up to {n_posted + n_waiting}.</li>
    <li>Kinokuniya USA's last day to order for Christmas delivery, Thursday, Dec 3, has passed. Baum-kuchen's, Monday, Dec 7, has passed too, and so has Goulet's FedEx Economy international option on the same day. Minimaru's Parcel Post cutoff to the Northern Territory, Wednesday, Dec 9, has passed. The Friday, Dec 11 cutoffs have passed too: Goulet's FedEx Priority international option, Minimaru's Parcel Post to Western Australia, and Milligram's Standard Shipping to NT and WA. The Monday, Dec 14 cutoffs have passed too: Laywine's Standard to the rest of Canada and Standard International, M.Lovewell's, Lovenotebooks' standard shipping, Minimaru's Parcel Post to NSW, ACT, Qld, SA and Tas, and Milligram's Express Shipping to New Zealand and international. The Tuesday, Dec 15 cutoffs have passed too: Goulet's US Standard, Minimaru's Parcel Post to Victoria and Express Post to Western Australia and the Northern Territory, Milligram's Standard Shipping to VIC, NSW, QLD and SA, and Greenstar Paperie's online ordering deadline. The Wednesday, Dec 16 cutoffs have passed too: Yoseka's, Lovenotebooks' priority shipping, Minimaru's Express Post to Victoria and to NSW, ACT, Qld, SA and Tas, and The Paper Mouse's Standard Shipping. The Thursday, Dec 17 cutoffs have passed too: Laywine's Standard to Toronto, the GTA, Montreal, Calgary and Vancouver, The Paper Mouse's USPS Priority Mail, and Jenni Bick's Standard Shipping. The Friday, Dec 18 cutoffs have passed too: Lovenotebooks' express shipping, Blesket's online order-by date, The Paper Mouse's USPS Priority Mail Express, Milligram's Express Shipping to VIC, NSW, QLD and SA and to NT and WA, and Pen Boutique's Ground. The Saturday, Dec 19 cutoff has passed too: Laywine's Expedited to Canada excluding territories. The Sunday, Dec 20 cutoff has passed too: Cult Pens' UK Special Delivery. The Monday, Dec 21 cutoffs have passed too: Goulet's FedEx 2Day, Pen Boutique's Expedited, Jenni Bick's 2 Day Air, Atlas Stationers' Express Shipping, and JetPens' FedEx Standard Overnight. The Tuesday, Dec 22 cutoffs have passed too: Laywine's Express to Canada excluding territories, Goulet's FedEx Overnight, and Jenni Bick's Next Day Air. The Wednesday, Dec 23 cutoff has passed too: Blesket's store pickup.</li>
    <li>The shop dates are what each shop's own page said when we read them. They are not a delivery guarantee.</li>
    <li>USPS, UPS and FedEx dates in the carrier section come from the carriers' own 2026 pages. They are not shop cutoffs.</li>
  </ul>
</section>
<section class="card" id="shops">
  <h2>Which shops have posted a 2026 Christmas order date?</h2>
  <p>Open the source link to read the shop's full wording.</p>
  {region_legend(list(XMAS_POSTED_IDS))}
  {table}
</section>
{hobonichi_new_year_xmas_note()}
<section class="card" id="not-posted">
  <details class="guide-fold">
    <summary>Show {n_waiting} shops that haven't posted yet</summary>
    <div class="guide-fold-body">
      <p>We looked for a 2026 holiday or Christmas last-order date on each of these shops, and none had posted a 2026 cutoff yet. A few still show an older year's schedule, or a shipping estimate that is not the shop's own last-order date. Those are not listed as 2026 cutoffs. Hobonichi Online Store (official) is listed here because it has not posted a Christmas delivery cutoff. Its December 16, 2026 notice is a New Year shipping schedule. See the note above. Present &amp; Correct updated its shipping page on December 23, 2026 with a holiday closure notice (shipping up to 3pm on December 23, resuming January 15). That is a dispatch and closure notice rather than a Christmas delivery cutoff, so it stays listed here. Goldspot Pens showed a holiday office-closure banner on December 24 (closing at 1pm on 12/24, reopening 9am on 12/28), not a Christmas delivery cutoff, so it stays listed here. Zakka Joy's Holiday Shipping Guidelines page lists USPS carrier deadlines rather than a shop order-by cutoff, so it stays listed here.</p>
      {region_legend([sid for sid, _name in not_posted])}
      {waiting}
    </div>
  </details>
</section>
<section class="card" id="carriers">
  <h2>When do USPS, UPS and FedEx say to ship? (Carrier dates, not shop dates)</h2>
  <p>These dates come from the carriers, not from the stationery shops. A shop may close its order window earlier so it can pack and hand the package off in time. Customs can add time to international shipments. The carriers say dates can change; confirm on their pages.</p>
  <h3>USPS</h3>
  <p>Recommended send-by dates for expected delivery before December 25, 2026, from USPS {src(16, "[16]")} {src(17, "[17]")}:</p>
  <ul>
    <li><strong>Contiguous United States.</strong> The USPS Ground Advantage and First-Class Mail date, Thursday, Dec. 17, has passed, and so has the Priority Mail date, Friday, Dec. 18. The Priority Mail Express date, Saturday, Dec. 19, has passed.</li>
    <li><strong>Alaska, Hawaii, Puerto Rico and U.S. territories.</strong> Ground Advantage (10 or more days): check your ZIP code on the USPS page. The First-Class Mail date, Thursday, Dec. 17, has passed, and so has the Priority Mail date, Dec. 18. The Priority Mail Express date, Dec. 19, has passed.</li>
    <li><strong>International (the regions listed on the USPS page).</strong> The First-Class Package International Service and Priority Mail International date, Wednesday, Dec. 9, has passed, and so has the Priority Mail Express International date, Wednesday, Dec. 16.</li>
    <li>USPS also publishes recommended dates for military APO, FPO and DPO addresses on the same page.</li>
  </ul>
  <h3>UPS</h3>
  <p>Last days to ship for December 24 delivery, from UPS's 2026 Year-End Holiday Schedule {src(18, "[18]")}:</p>
  <ul>
    <li><strong>U.S. domestic.</strong> Ground: check ups.com/ctc. The 3 Day Select date, Monday, Dec. 21, has passed, and so has the 2nd Day Air date, Tuesday, Dec. 22. The Next Day Air date, Wednesday, Dec. 23, has passed.</li>
    <li><strong>U.S. to Canada.</strong> Standard: check the UPS time-in-transit tool. The Worldwide Expedited date, Tuesday, Dec. 22, has passed. The Express date, Wednesday, Dec. 23, has passed.</li>
    <li><strong>U.S. to Mexico.</strong> Standard: check the time-in-transit tool. The Expedited date, Monday, Dec. 21, has passed, and so has the Express date, Tuesday, Dec. 22.</li>
    <li>For other international destinations, UPS points to its time-in-transit tool.</li>
  </ul>
  <h3>FedEx</h3>
  <p>Last days to ship for arrival by December 24, 2026, from FedEx {src(19, "[19]")} {src(20, "[20]")}. Dates are subject to change. International dates do not include customs time:</p>
  <ul>
    <li><strong>U.S. domestic express and overnight.</strong> SameDay: Dec. 24. The First Overnight, Priority Overnight and Standard Overnight Extra Hours date, Wednesday, Dec. 23, has passed. The 2Day and 2Day A.M. date, Tuesday, Dec. 22, has passed. The Express Saver date, Monday, Dec. 21, has passed.</li>
    <li><strong>FedEx Ground and Home Delivery, by transit time.</strong> The 5-day date, Thursday, Dec. 17, has passed, and so has the 4-day date, Friday, Dec. 18. The 3-day date, Monday, Dec. 21, has passed, and so has the 2-day date, Tuesday, Dec. 22. The 1-day date, Wednesday, Dec. 23, has passed. Saturday, Dec. 19 and Sunday, Dec. 20 are blank on the Ground row of the 2026 chart.</li>
    <li><strong>Freight.</strong> The 1Day Freight date, Wednesday, Dec. 23, has passed. The 2Day Freight date, Tuesday, Dec. 22, has passed. The 3Day Freight date, Monday, Dec. 21, has passed.</li>
    <li><strong>U.S. to Canada.</strong> The International Next Flight, First and Priority date, Wednesday, Dec. 23, has passed. The Priority Distribution date, Tuesday, Dec. 22, has passed. The Economy and Connect Plus date, Monday, Dec. 21, has passed.</li>
    <li><strong>U.S. to Mexico.</strong> The International Next Flight, First and Priority date, Tuesday, Dec. 22, has passed. The other listed services date, Monday, Dec. 21, has passed.</li>
    <li>U.S. to Puerto Rico follows a similar pattern to Canada on the FedEx chart. For other international destinations, FedEx points to its rate tool.</li>
  </ul>
</section>

<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>
<h2>Sources</h2>
<ol class="sources">
  <li id="src-xmas-1"><a href="https://laywines.com/pages/holiday-2026-hours-and-shipping-deadlines" rel="noopener" target="_blank">Holiday 2026 Hours &amp; Shipping</a>, Laywine's. Canada, international and expedited guideline dates for delivery by 25 December 2026, read {checked}.</li>
  <li id="src-xmas-2"><a href="https://www.gouletpens.com/policies/shipping-policy" rel="noopener" target="_blank">Holiday 2026 Shipping Deadlines</a>, The Goulet Pen Company shipping policy. US and international last-order dates and the 11 AM ET FedEx same-day processing note, read {checked}.</li>
  <li id="src-xmas-3"><a href="https://yosekastationery.com/blogs/news/2026-yoseka-holiday-schedule" rel="noopener" target="_blank">2026 Yoseka Holiday Schedule</a>, Yoseka Stationery (published Nov 23, 2026). December 16 order-by date and the December 25 to January 1 shipping pause, read {checked}.</li>
  <li id="src-xmas-4"><a href="https://www.mlovewell.com/policies/shipping-policy" rel="noopener" target="_blank">Shipping policy</a>, M.Lovewell. "Order by December 14 to get it by December 25," read {checked}.</li>
  <li id="src-xmas-5"><a href="https://lovenotebooks.com/pages/holiday-shipping-calendar" rel="noopener" target="_blank">Holiday shipping calendar</a>, Lovenotebooks. Domestic USA standard, priority and express last-order dates, read {checked}. The calendar does not print the year; the page's sitemap lastmod was October 10, 2026.</li>
  <li id="src-xmas-6"><a href="https://www.baum-kuchen.net/" rel="noopener" target="_blank">Baum-kuchen homepage</a>. Homepage announcement bar with the December 7 order-by date for delivery before December 24, read {checked}. The bar does not print the year.</li>
  <li id="src-xmas-7"><a href="https://blesket.com/pages/stationery-store-near-toronto" rel="noopener" target="_blank">Stationery store near Toronto</a>, Blesket Canada. Friday, December 18 online order-by date, December 23 store pickup, and the December 24, 2026 to January 4, 2027 closure, read {checked}. On our Dec 22, Dec 23 and Dec 24, 2026 checks, the page no longer showed the December 18 online order-by date and noted that the online store stays open all through the holidays.</li>
  <li id="src-xmas-8"><a href="https://usa.kinokuniya.com/" rel="noopener" target="_blank">Kinokuniya USA homepage</a>. Homepage banner asking customers to place orders by Thursday, December 3, and stating that Christmas delivery is not guaranteed; the banner did not print the year. On our {checked} check, the homepage bar still linked to holiday hours, and neither the Dec 3 banner nor the Dec 16 "Important Holiday Shipping Notice 2026" banner appeared in our fetch.</li>
  <li id="src-xmas-9"><a href="https://minimaru.com/pages/sending-gifts-for-christmas" rel="noopener" target="_blank">Christmas order-by dates</a>, Minimaru. Australia and New Zealand Parcel Post and Express Post last-order dates by region, read {checked}. The page shows the weekday and date without a year; its date tags carry 2026 (for example 2026-12-15), and the page was updated Nov 28, 2026.</li>
  <li id="src-xmas-10"><a href="https://www.thepapermouse.com/policies/shipping-policy" rel="noopener" target="_blank">2026 Holiday Shipping Schedule</a>, The Paper Mouse shipping policy. US Standard, USPS Priority Mail and Priority Mail Express order-by dates and the December 24 in-store pickup cutoff, read {checked}.</li>
  <li id="src-xmas-11"><a href="https://milligram.com/pages/shipping" rel="noopener" target="_blank">Shipping</a>, Milligram. Christmas Delivery table of Standard and Express order-by dates by region, and the note that it no longer ships to the United States, read {checked}. The table shows the weekday and date without a year; the weekdays match 2026.</li>
  <li id="src-xmas-12"><a href="https://www.penboutique.com/" rel="noopener" target="_blank">Pen Boutique homepage</a>. Homepage "Arrives by Christmas" panel ("Dec 21 Last day for Expedited"), read {checked}. On our Dec 19, 2026 check the bar read "Order by Dec 18 for Ground delivery by Christmas · Expedited by Dec 21"; on our Dec 22, 2026 check only the panel wording appeared when we opened the page; on our Dec 23, 2026 check the homepage no longer showed the "Arrives by Christmas" panel. On our Dec 24, 2026 check, the homepage still had no "Arrives by Christmas" panel and the Twelve Days of Christmas section read "That's a wrap. Merry Christmas! ... Gift cards arrive instantly by email." Neither prints the year; the same homepage lists Friday, Dec 18 among its Twelve Days of Christmas offers.</li>
  <li id="src-xmas-13"><a href="https://www.jennibick.com/" rel="noopener" target="_blank">Jenni Bick homepage</a>. Announcement bar "GET IT BY CHRISTMAS", "MONDAY: Last day to order with 2-day air shipping" and "TUESDAY: Last day to order with next-day air shipping," read {checked}. From Dec 15 to Dec 17, 2026 the bar read "12/17 Last Day for Standard Shipping 12/21 Last Day for 2 Day Air | 12/22 Last Day for Next Day Air." The shop's <a href="https://www.jennibick.com/pages/holiday-gift-shop" rel="noopener" target="_blank">Holiday Gift Shop</a> page says "ORDER BY DEC 22 WITH NEXT DAY AIR." On our Dec 23 and Dec 24, 2026 checks, the announcement bar on both pages read "christmas delivery is no longer guaranteed choose IN-STORE PICKUP until Thursday Noon", while the Holiday Gift Shop page still showed the Dec 22 Next Day Air banner. Neither prints the year.</li>
  <li id="src-xmas-14"><a href="https://greenstarpaperie.com/" rel="noopener" target="_blank">Greenstar Paperie homepage</a>. Announcement bar "HOLIDAY SHIPPING UPDATE: Orders placed after December 15 are not guaranteed to arrive by Christmas." and homepage banner "online ordering deadline for delivery by christmas is 12/15," read {checked}. Neither prints the year; both first appeared on our Dec 17, 2026 check and were still showing on our Dec 22, Dec 23 and Dec 24, 2026 checks.</li>
  <li id="src-xmas-15"><a href="https://www.atlasstationers.com/pages/shipping" rel="noopener" target="_blank">Shipping</a>, Atlas Stationers. Page notice "Need it by Christmas? Order by 12/21 and choose Express Shipping," read {checked}. The notice does not print the year; it first appeared on our Dec 18, 2026 check.</li>
  <li id="src-xmas-16"><a href="https://www.usps.com/holiday/holiday-shipping-dates.htm" rel="noopener" target="_blank">2026 Holiday Shipping Dates</a>, USPS. Recommended send-by dates for expected delivery before December 25, 2026, read {checked}.</li>
  <li id="src-xmas-17"><a href="https://about.usps.com/newsroom/national-releases/2026/0922-usps-recommends-2026-holiday-mailing-shipping-dates.htm" rel="noopener" target="_blank">USPS recommends 2026 holiday mailing and shipping dates</a>, USPS newsroom, Sept. 22, 2026. It returned HTTP 404 on Dec 2 and loaded again with the same dates on Dec 3, read {checked}.</li>
  <li id="src-xmas-18"><a href="https://assets.ups.com/adobe/assets/urn:aaid:aem:e8548535-8096-4fa9-9cef-2b81aef7c26c/original/as/year-end-holiday-schedule-us-en.pdf" rel="noopener" target="_blank">2026 Year-End Holiday Schedule</a> (PDF), UPS. Last days to ship for December 24 delivery, last read cleanly Dec 22, 2026 (automated fetches on Dec 23 and Dec 24 returned a bot-protection response (30-byte application/blank on curl; timeout on WebFetch) instead of the PDF body, keeping the Dec 22 readable values).</li>
  <li id="src-xmas-19"><a href="https://www.fedex.com/content/dam/fedex/us-united-states/services/2026_Peak_Last_Day_to_ship.pdf" rel="noopener" target="_blank">2026 Peak last day to ship</a> (PDF), FedEx. Arrival by December 24, 2026, read {checked}.</li>
  <li id="src-xmas-20"><a href="https://www.fedex.com/en-us/holiday/last-days-to-ship.html" rel="noopener" target="_blank">Last days to ship</a>, FedEx, read {checked}.</li>
  <li id="src-xmas-21"><a href="https://www.1101.com/store/techo/en/information/#Ob5V6v0Hrm" rel="noopener" target="_blank">Notice of shipping and inquiries during the New Year Holidays</a>, Hobonichi (official, December 16, 2026). Year-end and New Year store closure and shipping schedule. This is not a Christmas delivery cutoff. (Automated fetches on Dec 24, 2026 returned a temporary error page, so this keeps the Dec 16 notice.)</li>
  <li id="src-xmas-22"><a href="https://www.jetpens.com/help/Shipping_Information" rel="noopener" target="_blank">Shipping Information</a>, JetPens. "Christmas Shipping Deadlines": FedEx 2Day for December 5 to 20, and FedEx Standard Overnight on December 21, for delivery by Christmas, read {checked} (via web fetch; direct curl returned HTTP 403). The list does not print the year.</li>
  <li id="src-xmas-23"><a href="https://cultpens.com/pages/delivery" rel="noopener" target="_blank">Delivery Information</a>, Cult Pens. "Christmas Delivery" section stating outside the UK it is too late for anything but digital gift cards, and UK orders placed up until the 20th with Special Delivery should still arrive in time for Christmas, read {checked}. The page does not print the year; its Shopify updated timestamp is December 17, 2026.</li>
</ol>
{related_block(fname)}
</article>"""
    art = {"@context": "https://schema.org", "@type": "Article", "headline": title,
           "datePublished": published, "dateModified": modified, "url": url_for(fname), "image": OG_IMAGE,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}
    doc = page(fname, title, desc, body,
               ld=(crumbs_ld(("guides/", "Guides"), (fname, "Christmas delivery order dates (2026)")), art, faq_ld),
               og_type="article")
    check_none_claim(fname, doc)
    return fname, doc


# --- After-Christmas restock watch (draft, Dec 21, 2026) ------------------------------------------------
# Owner, Dec 21, 2026 (11:06-11:07 AM ET): a post-Christmas guide for people spending a gift card or Christmas
# money at any shop we track. Hobonichi comes first, then every other tracked shop and category.
# Live stock and restock tables are computed from stock.json, changes.json and the ink data at each build.
# Shop holiday notes are only what each shop posted on its own pages. Link-only shops' pages are not requested.
ACW_PUBLISHED = "2026-12-26"  # planned live date; owner approves first
ACW_CHECKED = "Dec 21, 2026, around 11:10 AM ET"  # first reading of shop homepages, shipping and holiday pages
ACW_RECHECKED = "Dec 26, 2026"  # new shops, plus Present & Correct and Goldspot Pens after the Christmas guide's Dec 24 notes
ACW_NOTES_READ = "Dec 26, 2026"  # official Hobonichi Store restock notes, from its public items.json feed

# Official Hobonichi Store Dec 22 wave, as posted on Dec 21. Current status is read from stock.json at each build.
# match is a substring of the official-store label, or None when we do not track that listing.
ACW_1101_WAVES = {
    "dec22": [
        ("HON A5 · Hiroko Kubota: String Telephone Until the Moon is Full", "hon-a5-kubota-string-telephone", None),
        ("HON A6 · Hiroko Kubota: String Telephone Until the Moon is Full", "hon-a6-kubota-string-telephone", None),
        ("HON A5 · V&A Series: Vine", "hon-a5-va-vine", None),
        ("HON A6 · V&A Series: Vine", "hon-a6-va-vine", None),
        ("HON A6 · Yumi Kitagishi: White Cat and Rabbit's Tea Room", "hon-a6-kitagishi-tea-room", None),
        ("Weeks · Bow & Tie: Sheep Sheep Sheep", "weeks-sheep", "Japanese edition"),
        ("Weeks · Moomin: A Day in the Life of Snufkin (Special Edition, Japanese)", None, "Special Edition"),
        ("Hobonichi Techo 2027 Japanese Day-Free Book (A5)", None, None),
        ("Hobonichi 5-Year Techo Leather Cover (Natural, A6)", None, None),
    ],
    "feb1": [
        ("cover-a5-beautiful-people-pink", "A5 cover · beautiful people: Nothing to Hide (Pink)"),
        ("cover-a5-glow-chianti", "A5 cover · Glow: Chianti"),
        (None, "A5 cover · Leo Lionni: Frederick (Colors)"),
        ("cover-a5-mina-perhonen-felice-blue", "A5 cover · minä perhonen: felice (Blue)"),
        (None, "A5 cover · minä perhonen: piece, (Cousin Mix)"),
        (None, "A5 cover · MOTHER: Dungeon Man"),
        ("cover-a5-tanakadaisuke-handkerchief", "A5 cover · tanakadaisuke: White Handkerchief Diary"),
        ("cover-a6-arts-science-wax-coating-kip", "A6 cover · Arts&Science: Wax Coating Kip"),
        ("cover-a6-beautiful-people-green", "A6 cover · beautiful people: Nothing to Hide (Green)"),
        ("cover-a6-glow-chianti", "A6 cover · Glow: Chianti"),
        ("cover-a6-colors-blue-parasol", "A6 cover · Colors: Blue Parasol"),
        ("cover-a6-colors-bordeaux-terracotta", "A6 cover · Colors: Bordeaux Terracotta"),
        (None, "A6 cover · Colors: Fresh Citron"),
        ("cover-a6-mina-felice", "A6 cover · minä perhonen: felice (Blue)"),
        (None, "A6 cover · minä perhonen: piece, (Original Mix)"),
        (None, "A6 cover · MOTHER: Dungeon Man"),
        ("cover-a6-tanakadaisuke-handkerchief", "A6 cover · tanakadaisuke: White Handkerchief Diary"),
        ("weeks-beautiful-people-yellow", "Weeks cover · beautiful people: Nothing to Hide (Yellow)"),
        ("weeks-cover-mina-perhonen-felice-blue", "Weeks cover · minä perhonen: felice (Blue)"),
    ],
}
ACW_1101_DATED = {  # canonical id -> dated note, for the sold-out-everywhere table
    "weeks-beautiful-people-yellow": "Will restock February 1",
    "cover-a6-beautiful-people-green": "Will restock February 1",
    "cover-a5-beautiful-people-pink": "Will restock February 1",
    "cover-a6-mina-felice": "Will restock February 1",
    "cover-a5-mina-perhonen-felice-blue": "Will restock February 1",
    "weeks-cover-mina-perhonen-felice-blue": "Will restock February 1",
    "cover-a6-tanakadaisuke-handkerchief": "Will restock February 1",
    "cover-a5-tanakadaisuke-handkerchief": "Will restock February 1",
    "cover-a6-arts-science-wax-coating-kip": "Will restock February 1",
    "cover-a6-colors-bordeaux-terracotta": "Will restock February 1",
    "cover-a6-colors-blue-parasol": "Will restock February 1",
    "cover-a6-glow-chianti": "Will restock February 1",
    "cover-a5-glow-chianti": "Will restock February 1",
}

# Per shop: (note, source url or None, source label). Only notes the shop posted itself.
ACW_SHOP_NOTES = {
    "1101": ("New Year shipping schedule: orders placed by Dec 27, 9:59 AM ET go in the last 2026 shipment (Dec 29, Japan time). Shipping pauses Dec 30 to Jan 3 and resumes Jan 4, Japan time. Customer service is closed Dec 26 to Jan 5, Japan time.",
             "https://www.1101.com/store/techo/en/information/#Ob5V6v0Hrm", "New Year notice"),
    "yoseka": ("Online shipping pauses Dec 25 to Jan 1 and resumes Jan 2. The store is closed Dec 25 to Jan 1 and reopens Jan 2.",
               "https://yosekastationery.com/blogs/news/2026-yoseka-holiday-schedule", "2026 holiday schedule"),
    "blesket": ("The store is closed from Dec 24, 2026 to Jan 4, 2027. The online store stays open through the holidays.",
                "christmas-guide", "as read for our Christmas guide"),
    "papermouse": ("Store closed Dec 25, and closed for winter break Jan 1 to Jan 7, 2027. No online shipping pause posted.",
                   "https://www.thepapermouse.com/", "homepage"),
    "penboutique": ("Store closed Dec 25 to Dec 30, open Dec 31, 10 AM to 5 PM. No online shipping pause posted.",
                    "https://www.penboutique.com/", "homepage"),
    "laywines": ("Store closed Dec 25 to 27, and closed Jan 1. No online shipping pause posted.",
                 "https://laywines.com/pages/holiday-2026-hours-and-shipping-deadlines", "Holiday 2026 Hours & Shipping"),
    "atlas": ("Store closed Christmas Day and New Year's Day. No online shipping pause posted.",
              "https://www.atlasstationers.com/", "homepage"),
    "zakkajoy": ("Store closed on Christmas and New Year's Day. No online shipping pause posted.",
                 "https://zakkajoy.com/pages/hours-location", "Hours + Location"),
    "mlovewell": ("Shipping policy: there may be shipping delays through January 2027. Homepage banner: \"OUR FINAL HOBONICHI RESTOCK IS HERE!\"",
                  "https://www.mlovewell.com/policies/shipping-policy", "shipping policy"),
    "minimaru": ("Homepage: \"Hobonichi Techo 2027 Restocked for the last time. Our final delivery of Hobonichi Techo 2027 has arrived. Once an edition sells out, it will not be restocked.\"",
                 "https://minimaru.com/", "homepage"),
    "baum": ("Holiday popup: \"BK team is taking time to connect with their family during the holiday season.\" No dates given.",
             "https://www.baum-kuchen.net/", "homepage"),
    "presentandcorrect": ("Shipping page: orders ship up to 3pm on Dec 23; later orders ship on January 15 after an extended holiday break.",
                          "https://www.presentandcorrect.com/pages/shipping", "shipping page"),
    "goldspot": ("Homepage banner: office closed at 1pm on Dec 24 and reopens 9am on Dec 28.",
                 "https://goldspot.com/", "homepage"),
}
ACW_NO_NOTE = ("bosc", "wonder", "bobo", "goulet", "lovenotebooks", "journalshop", "buchan", "dromgooles", "hunterpaper",
               "colorswatch", "greenstar", "takenote", "cultpens", "archerolive",
               "leuchtturm-us", "scribbles", "arch", "sterlingink", "takeanote-official", "auraestelle", "wonderland222")
ACW_NOT_RECHECKED = {  # link-only shops whose pages we don't request, with nothing about New Year in our Christmas guide
    "kinousa": "Link-only shop; not rechecked",
    "kinosg": "Link-only shop; not rechecked",
    "milligram": "Link-only shop; not rechecked",
    "notebooktherapy": "Link-only shop; not rechecked",
    "jetpens": "Shop blocks automated checks; not rechecked",
}


def build_after_christmas_watch():
    """Got a gift card or Christmas money? After-Christmas restock watch across every shop we track, Hobonichi first."""
    fname = ACW_SLUG + "/"
    headline = "Got a gift card or Christmas money? Where stationery is restocking after Christmas"
    title = "Gift Card or Christmas Money? Restock Watch"
    desc = ("Got a gift card or Christmas money? See what's restocking after Christmas at Hobonichi and every shop we track, plus New Year shipping notes.")
    last = time_tag(stock["run_finished"])
    now = dt.datetime.fromisoformat(stock["run_finished"])

    def a(u, t):
        return f'<a href="{E(u)}" rel="noopener" target="_blank">{E(t)}</a>'

    canon = {c["id"]: c for c in stores["canonical"]}
    names = tracked_shop_names()
    for s in stores["stores"]:
        names.setdefault(s["id"], s["name"])
    shop_url = {s["id"]: s.get("url") for s in stores["stores"]}

    def dname(ls):
        return canon.get(ls[0].get("canonical") or "", {}).get("label") or ls[0]["label"]

    def dlink(ls):
        page_ = design_page_for(ls)
        nm = E(dname(ls))
        return f'<a href="{page_}">{nm}</a>' if page_ else f'<strong>{nm}</strong>'

    # ---- Hobonichi live numbers
    H = hobo_products()
    h_shops = {p["store_id"] for p in H}
    h_status = collections.Counter(map(display_status, H))
    by_design = {}
    for p in H:
        by_design.setdefault(product_key(p), []).append(p)
    in_stock_designs = [k for k, ls in by_design.items() if any(l["status"] == "in_stock" for l in ls)]
    so_items, _ = sold_out_everywhere()
    h_so = [x for x in so_items if x["sec"] == "hobonichi"]
    few = []
    for k, ls in by_design.items():
        shops = {l["store_id"] for l in ls if l["status"] == "in_stock"}
        if 1 <= len(shops) <= 2:
            few.append((k, ls, shops))
    few.sort(key=lambda x: (len(x[2]), dname(x[1]).lower()))

    off = [p for p in H if p["store_id"] == "1101"]
    eds = {}
    for p in off:
        if "(English edition)" in p["label"]:
            eds.setdefault(p["canonical"], {})["EN"] = p
        elif "(Japanese edition)" in p["label"]:
            eds.setdefault(p["canonical"], {})["JP"] = p
    both = {k: v for k, v in eds.items() if len(v) == 2}
    en_sold = sum(v["EN"]["status"] == "sold_out" for v in both.values())
    jp_sold = sum(v["JP"]["status"] == "sold_out" for v in both.values())
    split = [v for v in both.values() if v["EN"]["status"] == "sold_out" and v["JP"]["status"] == "in_stock"]

    def note_for(ls):
        cid = ls[0].get("canonical")
        if cid in ACW_1101_DATED:
            return ACW_1101_DATED[cid]
        notes = {l.get("official_note") for l in ls if l["store_id"] == "1101" and l.get("official_note")}
        if "Official store notes a restock is planned" in notes:
            return "Restock planned (no date posted)"
        if "Restock undecided at official store" in notes:
            return "Restock undecided"
        if "Sales ended at official store" in notes:
            return "Sales ended"
        return "No note saved"

    so_rows = "".join(
        f'<tr><td>{("<a href=" + chr(34) + x["page"] + chr(34) + ">" + E(x["name"]) + "</a>") if x["page"] else E(x["name"])}</td>'
        f'<td>{E(note_for(x["ls"]))}</td></tr>'
        for x in sorted(h_so, key=lambda x: x["name"].lower()))
    so_table = ('<div class="table-wrap"><table class="stock"><thead><tr><th>Hobonichi design</th><th>Official store note</th></tr></thead>'
                f'<tbody>{so_rows}</tbody></table></div>') if so_rows else "<p>No Hobonichi design is sold out at every shop we track right now.</p>"

    def edition_cell(ls):
        o = {("EN" if "(English edition)" in l["label"] else "JP"): l["status"] for l in ls
             if l["store_id"] == "1101" and ("(English edition)" in l["label"] or "(Japanese edition)" in l["label"])}
        if not o:
            return '<span class="muted">Not sold in two editions</span>' if not any(l["store_id"] == "1101" for l in ls) else "One edition"
        word = {"in_stock": "in stock", "sold_out": "sold out", "preorder": "preorder"}
        return " · ".join(f'{"English" if k == "EN" else "Japanese"}: {word.get(o[k], o[k])}' for k in ("EN", "JP") if k in o)

    few_rows = "".join(
        f'<tr><td>{dlink(ls)}</td><td>{E(", ".join(sorted(names.get(s, s) for s in shops)))}</td><td>{edition_cell(ls)}</td></tr>'
        for k, ls, shops in few)
    few_table = ('<div class="table-wrap"><table class="stock"><thead><tr><th>Hobonichi design</th><th>In stock at</th>'
                 f'<th>Official store, by edition</th></tr></thead><tbody>{few_rows}</tbody></table></div>')

    split_items = "".join(f'<li>{dlink([v["EN"], v["JP"]])}</li>' for v in sorted(split, key=lambda v: v["EN"]["label"].lower()))

    def official_status(cid, edition=None):
        ls = [p for p in off if p.get("canonical") == cid]
        if edition:
            ls = [p for p in ls if edition in p["label"]] or ls
        if not ls:
            return "Not in our tracker"
        bits = []
        for p in ls:
            ed = "English" if "(English edition)" in p["label"] else ("Japanese" if "(Japanese edition)" in p["label"] else "")
            word = {"in_stock": "in stock", "sold_out": "sold out", "preorder": "preorder"}.get(p["status"], p["status"])
            bits.append(f"{ed}: {word}" if ed else word)
        return " · ".join(bits)

    wave1 = "".join(
        f'<tr><td>{E(n)}</td><td>{E(official_status(cid, edition) if cid else "Not in our tracker")}</td></tr>'
        for n, cid, edition in ACW_1101_WAVES["dec22"])
    feb_rows = []
    for cid, label in ACW_1101_WAVES["feb1"]:
        ls = by_design.get(cid, []) if cid else []
        shops = sorted({names.get(l["store_id"], l["store_id"]) for l in ls if l["status"] == "in_stock"})
        if not cid:
            where = "Not in our tracker"
        else:
            where = E(", ".join(shops)) if shops else "Sold out at every shop we track"
        nm = dlink(ls) if ls else E(label)
        feb_rows.append(f'<tr><td>{nm}</td><td>{where}</td></tr>')

    # ---- Recent restocks, live from changes
    def recent(rows, days=7):
        since = now - dt.timedelta(days=days)
        return [c for c in rows if is_restock_event(c) and dt.datetime.fromisoformat(c["at"]) >= since]

    h_urls = {p["url"] for p in H}
    h_recent = recent([c for c in changes if c["url"] in h_urls])
    cur = {(p["store_id"], p["url"]): p for p in stock["products"]}
    still = {}
    for c in sorted(h_recent, key=lambda c: c["at"], reverse=True):
        p = cur.get((c["store_id"], c["url"]))
        if p and p["status"] == "in_stock" and (c["store_id"], c["url"]) not in still:
            still[(c["store_id"], c["url"])] = (c, p)
    still_rows = list(still.values())[:15]
    recent_table = recent_restock_table_html(still_rows, names)

    flips = collections.Counter()
    since14 = now - dt.timedelta(days=14)
    for c in changes:
        if c["url"] in h_urls and c.get("from") == "sold_out" and c.get("to") == "in_stock" and dt.datetime.fromisoformat(c["at"]) >= since14 and c["store_id"] == "1101":
            flips[(c["store_id"], c["url"], c["label"])] += 1
    top_flip = flips.most_common(5)

    # ---- All shops
    ink_by_shop = collections.defaultdict(list)
    for r in INK_ROWS:
        ink_by_shop[r["store_id"]].append(r)
    rows_by_shop = collections.defaultdict(list)
    for p in stock["products"]:
        rows_by_shop[p["store_id"]].append(p)
    lamy_shops = set((json.loads((ROOT / "lamy.json").read_text()).get("shops") or {}).keys()) if (ROOT / "lamy.json").exists() else set()
    link_only_ids = {r["store_id"] for r in LINK_ROWS}
    not_checked_ids = {r["id"] for r in stock.get("not_checked") or []}
    cat_label = {"hobonichi": "Hobonichi", "dotgrid": "Dot grid journals", "everyday": "Everyday notebooks",
                 "fieldnotes": "Field Notes", "tomoe": "Tomoe River planners", "inks": "Limited-edition inks"}

    def cats_for(sid):
        out = []
        for sec in ("hobonichi", "dotgrid", "everyday", "fieldnotes", "tomoe"):
            if any(section_of(p) == sec for p in rows_by_shop[sid]):
                out.append(cat_label[sec])
        if ink_by_shop[sid]:
            out.append(cat_label["inks"])
        if sid in lamy_shops:
            out.append("Lamy (release calendar links)")
        if sid in link_only_ids and not out:
            secs = {section_of(r) for r in LINK_ROWS if r["store_id"] == sid}
            out = [cat_label[s] for s in ("hobonichi", "dotgrid", "everyday", "fieldnotes", "tomoe") if s in secs] or ["Hobonichi"]
        return ", ".join(out) if out else "Not stock-checked"

    def stock_cell(sid):
        if sid in link_only_ids:
            return "Link only, stock not checked"
        if sid in not_checked_ids:
            return "Not checked (shop blocks automated checks)"
        ls = rows_by_shop[sid] + ink_by_shop[sid]
        n = len(ls)
        ins = sum(1 for p in ls if p["status"] == "in_stock")
        pre = sum(1 for p in ls if p["status"] == "preorder")
        return f"{ins} of {n} listings in stock" + (f", {pre} on preorder" if pre else "")

    def note_cell(sid):
        if sid in ACW_SHOP_NOTES:
            note, url, label = ACW_SHOP_NOTES[sid]
            link = a("/" + XMAS_SLUG + "/", label) if url == "christmas-guide" else a(url, label)
            return f'{E(note)} <span class="small">({link})</span>'
        if sid in ACW_NOT_RECHECKED:
            return E(ACW_NOT_RECHECKED[sid])
        return "No New Year closure posted"

    all_ids = [s["id"] for s in stores["stores"]]
    ordered = sorted(all_ids, key=lambda sid: (shop_priority(sid), names.get(sid, sid).casefold()))
    shop_rows = "".join(
        f'<tr data-store="{E(sid)}"><td>{("<a href=" + chr(34) + E(shop_url[sid]) + chr(34) + " rel=\"noopener\" target=\"_blank\">" + E(names.get(sid, sid)) + "</a>") if shop_url.get(sid) else E(names.get(sid, sid))}{region_tag(sid)}</td>'
        f'<td>{E(cats_for(sid))}</td><td>{E(stock_cell(sid))}</td><td>{note_cell(sid)}</td></tr>'
        for sid in ordered)
    shops_table = ('<div class="table-wrap"><table class="stock"><thead><tr><th>Shop</th><th>What we track there</th>'
                   f'<th>In stock now</th><th>New Year shipping, closure or restock note</th></tr></thead><tbody>{shop_rows}</tbody></table></div>')

    # ---- Other categories, live
    cat_rows = []
    sec_pages = {"hobonichi": (HOBO_TRACKER, "Hobonichi"), "dotgrid": (DOTGRID_SLUG + "/", "Dot grid journals"),
                 "everyday": (EVERYDAY_SLUG + "/", "Everyday notebooks"), "fieldnotes": (FIELDNOTES_SLUG + "/", "Field Notes"),
                 "tomoe": (TOMOE_SLUG + "/", "Tomoe River planners")}
    for sec in ("hobonichi", "dotgrid", "everyday", "fieldnotes", "tomoe"):
        ls = section_products(sec)
        if not ls:
            continue
        rec = recent([c for c in changes if section_of(c) == sec])
        sold = sum(1 for x in so_items if x["sec"] == sec)
        href, label = sec_pages[sec]
        cat_rows.append(f'<tr><td><a href="{href}">{label}</a></td><td>{len({p["store_id"] for p in ls})}</td>'
                        f'<td>{sum(p["status"] == "in_stock" for p in ls)} of {len(ls)}</td><td>{sold}</td><td>{len(rec)}</td></tr>')
    if INK_ROWS:
        rec = recent(INK_CHANGES)
        cat_rows.append(f'<tr><td><a href="{INK_SLUG}/">Limited-edition inks</a></td><td>{len({r["store_id"] for r in INK_ROWS})}</td>'
                        f'<td>{sum(r["status"] == "in_stock" for r in INK_ROWS)} of {len(INK_ROWS)}</td><td>—</td><td>{len(rec)}</td></tr>')
    cat_table = ('<div class="table-wrap"><table class="stock"><thead><tr><th>Category</th><th>Shops</th><th>Listings in stock</th>'
                 f'<th>Sold out everywhere</th><th>Restocks, last 7 days</th></tr></thead><tbody>{"".join(cat_rows)}</tbody></table></div>')

    other_so = [x for x in so_items if x["sec"] != "hobonichi"]
    other_so_list = "".join(
        f'<li>{("<a href=" + chr(34) + x["page"] + chr(34) + ">" + E(x["name"]) + "</a>") if x["page"] else E(x["name"])}'
        f' <span class="muted small">({E(SEC_LABEL.get(x["sec"], x["sec"]))})</span></li>' for x in other_so)

    faq = [
        ("Which shops does this page cover?",
         f"Every shop on Stationery Drop Watch: {len(all_ids)} shops we list, including the official Hobonichi Store, independent stationery shops, and brand stores. "
         f"We stock-check {N_STORES} of them. Some shops are link-only, so we link to them but don't check their stock."),
        ("Why can a Hobonichi design show as in stock when the English edition is sold out?",
         "Many Hobonichi designs come in an English edition and a Japanese edition, and they sell out separately. "
         "Our tracker counts a design as in stock at the official store if either edition can be bought, so check the edition before you order."),
        ("Is there an English April-start Hobonichi?",
         "No. April-start (Spring) editions are Japanese only. Last year's Spring lineup had no English Weeks, Weeks Mega, English Original or Cousin, or HON."),
    ]
    faq_html = "".join(f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(ans)}</p></details>' for q, ans in faq)

    body = f"""
<article class="prose guide">
{crumbs(("guides/", "Guides"), (fname, "After-Christmas restock watch"))}
{eyebrow("Guide", "All shops", guide_updated(build_after_christmas_watch))}
<h1>{E(headline)}</h1>
<p class="lede">Got a gift card or Christmas money? This page helps you spend it after Christmas. It starts with Hobonichi, where many 2027 designs sell out and come back, then covers every other shop and category we track: dot grid journals, everyday notebooks, Field Notes, Tomoe River planners and limited-edition inks. Stock counts come from our latest check and update about every 30 minutes. We stock-check {N_STORES} shops.</p>
<p class="muted small">Stock last checked {last}. Official Hobonichi Store restock notes read {ACW_NOTES_READ}. Shop holiday pages first read {ACW_CHECKED}; shops added since then, plus Present &amp; Correct and Goldspot Pens, rechecked {ACW_RECHECKED}.</p>
{signup()}

<h2 id="quick-answer">Quick answer</h2>
<ul>
  <li><strong>Hobonichi:</strong> {len(in_stock_designs)} of the {len(by_design)} Hobonichi 2027 designs we track are in stock at least one of {len(h_shops)} shops. {len(h_so)} are sold out at every shop we track, and {len(few)} are in stock at only one or two shops.</li>
  <li><strong>English vs. Japanese:</strong> at the official store, {en_sold} of {len(both)} English-edition listings are sold out, compared with {jp_sold} of {len(both)} Japanese-edition listings. For {len(split)} designs, the English edition is sold out while the Japanese edition is in stock.</li>
  <li><strong>Other categories:</strong> the table under <a href="#all-shops">Every shop we track</a> shows live stock for dot grid journals, everyday notebooks, Field Notes, Tomoe River planners and limited-edition inks.</li>
  <li><strong>New Year:</strong> the official Hobonichi Store and Yoseka have posted shipping pauses over New Year. Several shops posted store closures. Details are in the shop table.</li>
</ul>

<h2 id="hobonichi">Hobonichi first</h2>
<p>We track {len(H)} Hobonichi 2027 listings across {len(h_shops)} shops: {h_status.get("in_stock", 0)} are in stock, {h_status.get("preorder", 0)} on preorder and {h_status.get("sold_out", 0)} sold out{f', and {h_status.get("unknown", 0)} could not be checked' if h_status.get("unknown") else ""}{f', and {unavailable_count(h_status["gone_confirmed"])}' if h_status["gone_confirmed"] else ""}. For shop-by-shop tables, see <a href="/{WTB_SLUG}/">where to buy Hobonichi 2027</a> or the <a href="/{HOBO_TRACKER}">Hobonichi restock tracker</a>.</p>

<h3>English vs. Japanese edition at the official store</h3>
<p>Many designs come in an English edition and a Japanese edition, and they sell out separately. Our tracker counts a design as in stock at the official store if either edition can be bought, so check the edition before you order. These designs have the English edition sold out and the Japanese edition in stock at the official store right now:</p>
<ul>{split_items}</ul>
<p>If you're open to the Japanese edition, see <a href="{JP_SLUG}/">our guide to the Japanese edition for English speakers</a>.</p>

<h3>Sold out at every shop we track</h3>
{so_table}
<p class="small">See the full live list, all categories, on <a href="{SOLDOUT_SLUG}/">Sold out everywhere</a>.</p>

<h3>Hard to find: in stock at only one or two shops</h3>
{few_table}

<h3>Scheduled restocks at the official Hobonichi Store</h3>
<p>The official store posts a date on the product page when a restock is scheduled.</p>
<h4>Dec 22 wave (already happened)</h4>
<p>The official store scheduled 9 items to restock on Dec 22, 2026 at 11:00 AM Japan time (Dec 21, 9:00 PM ET). That wave has passed. The table shows each item's status at the official store on our latest check. Popular items can sell out again quickly.</p>
<div class="table-wrap"><table class="stock"><thead><tr><th>Item</th><th>Official store now</th></tr></thead><tbody>{wave1}</tbody></table></div>
<h4>Feb 1 wave: 19 covers</h4>
<p>On {ACW_NOTES_READ}, the official store listed 19 covers to restock on Feb 1, 2027 at 11:00 AM Japan time (Jan 31, 9:00 PM ET). The table shows live stock at the shops we track. Covers we do not track are marked as such.</p>
<div class="table-wrap"><table class="stock"><thead><tr><th>Cover</th><th>In stock now</th></tr></thead><tbody>{"".join(feb_rows)}</tbody></table></div>

<h3>"Restock Coming" vs. "Restock Undecided"</h3>
<ul>
  <li><strong>Restock Coming:</strong> the store expects a restock but hasn't posted a date. Many of these notes apply only to the English edition. On {ACW_NOTES_READ}, 2027 techo items with this note included Weeks V&amp;A: Leicester, Weeks Mega Colors: Midnight Blue, and the Tragen Bitter Plaid covers.</li>
  <li><strong>Restock Undecided:</strong> the store hasn't decided on a restock. It says it will post details on the product page if that changes. On {ACW_NOTES_READ}, examples included HON A5 Hiroko Kubota: String Telephone Until the Moon is Full, Weeks Smooth: Café au Lait, and the A5 Colors: Chiffon Greige cover.</li>
  <li><strong>No notice at all:</strong> Hobonichi's {a("https://www.1101.com/store/techo/en/faq/articles/4889935437854.html", "FAQ")} says that if there's no notice, a restock "has not been decided or is under consideration." Weeks Hiroko Kubota: Meteor Shower had no restock notice on {ACW_NOTES_READ}.</li>
  <li><strong>No Restock Planned:</strong> the store says the item won't be restocked. On {ACW_NOTES_READ}, 2027 examples included HON A5 Bow &amp; Tie: Sheep Sheep Sheep, HON A6 Slash (Navy), and the Weeks special-edition Japanese Snufkin book.</li>
</ul>
<p>Weeks V&amp;A: Leicester is not "restock undecided": the official store says "Restock coming for the English edition." Weeks Colors: Midnight Blue had no restock note on {ACW_NOTES_READ}; Weeks Mega Colors: Midnight Blue still said "Restock coming for the English edition."</p>

<h3>Recently restocked Hobonichi</h3>
<p>We recorded {len(h_recent)} Hobonichi restocks across our tracked shops in the last 7 days. Restocks can sell out again quickly.{(" At the official store, " + E(top_flip[0][0][2]) + " went from sold out to in stock " + str(top_flip[0][1]) + " times in the last 14 days.") if top_flip else ""} These restocks from the last 7 days are still in stock:</p>
{recent_table}

<h3>Ordering from the official store over New Year</h3>
<p>The official store keeps taking orders during the holidays, but shipping and customer service pause.</p>
<div class="table-wrap"><table class="stock"><thead><tr><th>What</th><th>When</th></tr></thead><tbody>
<tr><td>Order by this time for the last 2026 shipment</td><td>Dec 27, 9:59 AM ET (orders placed by Dec 27, Japan time)</td></tr>
<tr><td>Last shipment of 2026</td><td>Dec 29, Japan time</td></tr>
<tr><td>Shipping paused</td><td>Dec 30 – Jan 3, Japan time</td></tr>
<tr><td>Shipping resumes</td><td>Jan 4, Japan time</td></tr>
<tr><td>Customer service closed</td><td>Dec 26 – Jan 5, Japan time</td></tr>
<tr><td>Emails sent after Dec 25, 3:00 AM ET</td><td>Answered starting Jan 6, Japan time</td></tr>
</tbody></table></div>
<p>The store says orders for in-stock items are still accepted while it's closed, and orders received during the closure ship in the order they were received. If you order items with different shipping dates together, nothing ships until every item is available. Sources: {a("https://www.1101.com/store/techo/en/information/#Ob5V6v0Hrm", "Hobonichi New Year shipping and inquiries notice")} and {a("https://help.1101.com/hc/en-us/articles/5084952646558", "Hobonichi Help Center closure notice")}.</p>

<h3>Waiting for Spring 2027 (April-start)?</h3>
<p>Hobonichi has confirmed that the April-start Spring 2027 edition goes on sale on Feb 1, 2027, at 11:00 AM Japan time (Jan 31, 9:00 PM ET). On {ACW_NOTES_READ}, the Spring 2027 lineup page still wasn't up.</p>
<p><strong>If you want an English edition, Spring probably won't help.</strong> Last year's Spring lineup had no April-start English Weeks, Weeks Mega, English Original or Cousin, or HON. Only the Japanese Original, Japanese Cousin and Japanese Weeks came in April-start. The Spring 2027 lineup hasn't been published, so this is based on last year. For English-edition shoppers, Feb 1 is mainly about the five cover restocks above and any new Spring covers Hobonichi announces. More detail: <a href="{JAN_APR_SLUG}/">January-start vs. April-start</a>.</p>

<h2 id="all-shops">Every shop we track</h2>
<p>Here's every shop on Stationery Drop Watch ({len(all_ids)} listed, {N_STORES} stock-checked), with what we track there, how much is in stock right now, and any New Year shipping pause, closure or restock note the shop posted. "No New Year closure posted" means we read the shop's homepage and its shipping or holiday pages and found none. Link-only shops are ones whose pages we don't request, so we didn't recheck them.</p>
{shops_table}

<h3>Stock by category</h3>
{cat_table}
<p>Lamy special and limited editions are listed on our <a href="/{LAMY_SLUG}/">Lamy release calendar</a>, which links to authorized shops but doesn't check stock.</p>
{("<h3>Sold out everywhere outside Hobonichi</h3><ul>" + other_so_list + "</ul>") if other_so_list else ""}

<h2 id="catch-restocks">How to catch quick restocks</h2>
<p>Restocks often sell out again fast, in every category. Use the email signup above to get <strong>Instant alerts</strong> as soon as something restocks, or a <strong>daily roundup</strong> at 8:30 PM ET with what's still in stock. Pick the trackers you care about in the form.</p>
<p>While you wait for a restock, you can use The Print Drop to make custom planner pages and print them at home.</p>

<section class="card faq" id="faq"><h2>Questions</h2>{faq_html}</section>

<h2>Sources</h2>
<ul class="sources">
  <li>Stock and restocks: our own checks of each shop's public product data, updated about every 30 minutes.</li>
  <li>{a("https://www.1101.com/store/techo/2027/items.json", "Hobonichi Store product feed")} and {a("https://www.1101.com/store/techo/en/2027/pc/category/restock/", "Recently Restocked")}, official store restock notes, read {ACW_NOTES_READ}.</li>
  <li>{a("https://www.1101.com/store/techo/en/information/#JUw3PAxKW2", "Hobonichi notice on the 2028 release date")}, which says the April-start Spring 2027 edition stays on February 1.</li>
  <li>Each shop's homepage and shipping or holiday pages, linked in the shop table, first read {ACW_CHECKED}. Shops added after that date, plus Present &amp; Correct and Goldspot Pens, were rechecked on {ACW_RECHECKED}.</li>
</ul>
{related_block(fname)}
</article>"""
    guide_updated(build_after_christmas_watch)
    published = ACW_PUBLISHED
    modified = max(published, guide_modified(build_after_christmas_watch))
    art = {"@context": "https://schema.org", "@type": "Article", "headline": headline,
           "datePublished": published, "dateModified": modified, "url": url_for(fname), "image": OG_IMAGE,
           "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
           "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE, "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": ans}} for q, ans in faq]}
    doc = page(fname, title, desc, body,
               ld=(crumbs_ld(("guides/", "Guides"), (fname, "After-Christmas restock watch")), art, faq_ld), og_type="article")
    check_none_claim(fname, doc)
    return fname, doc



LAMY_SEE_ALSO_TAIL = "Lamy's special and limited edition pens, when each was first listed, and the authorized shops that sell them."


def lamy_see_also():
    """Guides index pointer to the Lamy release calendar. A line, not a guide card: GUIDES and the guide count stay as they are."""
    if not LAMY_LIVE:
        return ""
    return f'<p class="small section-switch lamy-see-also">See also: <a href="{LAMY_SLUG}/">Lamy release calendar</a>, {E(LAMY_SEE_ALSO_TAIL)}</p>'


REPORTS_SLUG = "reports"
REPORT_NOV_SLUG = "reports/2026-11"
REPORT_NOV_PUBLISHED = "2026-12-23"
REPORT_NOV_TITLE = "November 2026 Restock Report: Sellout Speed"
REPORT_NOV_DESC = "In November 2026, 110 restocks began. For the 94 cycles that ended that month, the median time in stock was 2.75 hours and 35% ended within an hour."
REPORT_HUB_TITLE = "Monthly Restock Report"
REPORT_HUB_DESC = "Monthly restock speed and availability reports from our public tracker log. Official brand stores and independent shops as a group."
CC_BY_40 = "https://creativecommons.org/licenses/by/4.0/"
REPORT_DATASETS_REPO = "https://github.com/Excelsior88/stationery-drop-watch-datasets"
REPORT_NOV_DATASETS_FOLDER = REPORT_DATASETS_REPO + "/tree/main/2026-11"
REPORT_NOV_KAGGLE = "https://www.kaggle.com/datasets/stationerydropwatch/stationery-restock-sellout-speed-nov-2026"
REPORT_NOV_RAW_BASE = "https://raw.githubusercontent.com/Excelsior88/stationery-drop-watch-datasets/main/2026-11"
REPORT_NOV_CITE = ("Source: Stationery Drop Watch LLC, Monthly Restock Report — November 2026 "
                   "(https://stationerydropwatch.com/reports/2026-11/). "
                   "Summary dataset and charts licensed under CC BY 4.0.")
# Published November 2026 figures already on /reports/2026-11/. The page does not state a November shop count.
REPORT_NOV_DATASET_DESC = ("November 2026 restock summary from Stationery Drop Watch: 350 status changes, "
                           "110 restocks began. The 94 completed restock-to-sellout cycles ending in November had a median time in stock of 2.75 hours.")
REPORT_NOV_DISTRIBUTION = [
    {"@type": "DataDownload",
     "name": "November 2026 restock summary (CSV)",
     "encodingFormat": "text/csv",
     "contentUrl": REPORT_NOV_RAW_BASE + "/sdw-restock-summary-2026-11.csv"},
    {"@type": "DataDownload",
     "name": "November 2026 restock summary (JSON)",
     "encodingFormat": "application/json",
     "contentUrl": REPORT_NOV_RAW_BASE + "/sdw-restock-summary-2026-11.json"},
    {"@type": "DataDownload",
     "name": "November 2026 restock events with shop names omitted (CSV)",
     "encodingFormat": "text/csv",
     "contentUrl": REPORT_NOV_RAW_BASE + "/sdw-restock-events-2026-11.csv"},
]


def report_license_note(*, github_repo=False):
    """Concise CC BY 4.0 note for the reports hub and each issue page."""
    github = ""
    if github_repo:
        github = (f' The open dataset is published on '
                  f'<a href="{REPORT_DATASETS_REPO}">GitHub</a>.')
    return (f'<p class="muted small">Stationery Drop Watch\'s published monthly restock summary datasets and original data charts under '
            f'<a href="/reports/">/reports/</a>, and their accompanying open dataset releases, are licensed under '
            f'<a href="{CC_BY_40}">Creative Commons Attribution 4.0 International (CC BY 4.0)</a>. '
            f'Attribute Stationery Drop Watch LLC and link to the report page.{github}</p>')


def report_dataset_ld(*, same_as, distribution=None):
    """Dataset JSON-LD for the November 2026 monthly restock summary."""
    data = {"@context": "https://schema.org", "@type": "Dataset",
            "name": "Stationery Drop Watch Monthly Restock Report Dataset — November 2026",
            "description": REPORT_NOV_DATASET_DESC,
            "url": "https://stationerydropwatch.com/reports/2026-11/",
            "license": CC_BY_40,
            "temporalCoverage": "2026-11-01/2026-11-30",
            "creator": {"@type": "Organization", "name": "Stationery Drop Watch LLC",
                        "url": "https://stationerydropwatch.com/"},
            "keywords": ["stationery restocks", "Hobonichi restock speed", "dot grid journals",
                         "retail scarcity", "e-commerce inventory data"],
            "sameAs": same_as}
    if distribution:
        data["distribution"] = distribution
    return data


def report_table(headers, rows, *, labelled_by=None):
    """A stock-styled table for a monthly report. rows are lists of already-safe HTML cells."""
    head = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    region = f' role="region" aria-labelledby="{E(labelled_by)}" tabindex="0"' if labelled_by else ""
    return f'<div class="table-wrap"{region}><table class="stock report-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def report_hbar(label, value, width, fill, note=""):
    extra = f'<span class="hbar-note">{E(note)}</span>' if note else ""
    return (f'<div class="hbar"><div class="hbar-label">{E(label)}{extra}</div>'
            f'<div class="hbar-track"><span class="hbar-fill" style="width:{width};background:{fill}"></span></div>'
            f'<div class="hbar-value">{E(value)}</div></div>')


def report_chart_official_vs_indie():
    """Chart 1: median time in stock, official brand stores vs independent shops combined. 24-hour axis."""
    official_w = f"{1.95 / 24 * 100:.1f}%"
    indie_w = f"{20.11 / 24 * 100:.1f}%"
    title = ("Median time in stock in November 2026: official brand stores 1.95 hours (64 cycles), "
             "independent shops combined 20.11 hours (30 cycles)")
    return f'''<figure class="card report-chart" role="img" aria-labelledby="c1t">
  <p class="sr" id="c1t">{E(title)}</p>
  {report_hbar("Official brand stores", "1.95 h", official_w, "#a8452e", "n = 64")}
  {report_hbar("Independent shops (combined)", "20.11 h", indie_w, "#5f8a6b", "n = 30")}
</figure>'''


def report_chart_sellout_share():
    """Chart 2: cumulative sellout share within 1 h, 4 h and 24 h."""
    title = "Share of 94 November 2026 restock cycles sold out within 1 hour (35.1%), 4 hours (60.6%) and 24 hours (80.9%)"
    return f'''<figure class="card report-chart" role="img" aria-labelledby="c2t">
  <p class="sr" id="c2t">{E(title)}</p>
  {report_hbar("Gone within 1 hour", "35.1%", "35.1%", "#a8452e")}
  {report_hbar("Gone within 4 hours", "60.6%", "60.6%", "#7a5c8a")}
  {report_hbar("Gone within 24 hours", "80.9%", "80.9%", "#5f8a6b")}
  <figcaption>Cumulative shares.</figcaption>
</figure>'''


def build_report_november():
    fname = REPORT_NOV_SLUG + "/"
    speed = report_table(
        ("Time in stock", "Cycles", "Share of 94"),
        (("1 hour or less", "33", "35.1%"),
         ("4 hours or less", "57", "60.6%"),
         ("24 hours or less", "76", "80.9%")),
        labelled_by="report-speed")
    groups = report_table(
        ("Group", "Cycles", "Median time in stock", "Gone within 1 hour", "Gone within 24 hours"),
        (("Official brand stores", "64", "1.95 h", "40.6%", "92.2%"),
         ("Independent shops (combined)", "30", "20.11 h", "23.3%", "56.7%")),
        labelled_by="report-stores")
    products = report_table(
        ("Product", "Cycles", "Median time in stock", "Fastest sellout"),
        (('<a href="/hobonichi-weeks-2027/starlight/">Weeks · tanakadaisuke: Starlight</a>', "7", "30 min", "under 30 min"),
         ('<a href="/hobonichi-techo-2027-covers/glow-chianti-a5/">A5 cover · Glow: Chianti</a>', "4", "50 min", "30 min"),
         ('<a href="/hobonichi-weeks-2027/moomin-a-day-in-the-life-of-snufkin/">Weeks · Moomin: A Day in the Life of Snufkin</a>', "13", "1 h", "under 30 min"),
         ('<a href="/hobonichi-weeks-2027/moomin-at-the-table/">Weeks · Moomin: At the Table</a>', "11", "1.9 h", "under 30 min"),
         ('<a href="/hobonichi-weeks-2027/shirt-fabric-graph-plaid/">Weeks · Shirt Fabric: Graph Plaid</a>', "9", "2.5 h", "under 30 min"),
         ('<a href="/hobonichi-weeks-2027/leather-forest-green/">Weeks · Leather: Forest Green</a>', "4", "2.75 h", "under 30 min"),
         ('<a href="/dot-grid-journal-restock-tracker/archer-and-olive-storybook-plum/">Storybook in Plum · dot grid</a>', "4", "3 h", "1.9 h"),
         ('<a href="/hobonichi-techo-2027-covers/yoshie-watanabe-petit-bloom-a6/">A6 cover · Yoshie Watanabe: Petit Bloom</a>', "5", "3.5 h", "1.5 h"),
         ('<a href="/dot-grid-journal-restock-tracker/archer-and-olive-songbird-blue/">Songbird in Blue · dot grid</a>', "3", "18 h", "15.5 h")),
        labelled_by="report-products")
    categories = report_table(
        ("Category", "Restocks", "Cycles", "Median time in stock", "Gone within 1 hour"),
        (("Hobonichi Weeks &amp; Weeks Mega", "71", "62", "1.5 h", "43.5%"),
         ("Hobonichi covers", "17", "15", "3.5 h", "33.3%"),
         ("Dot grid journals", "17", "11", "15.5 h", "0%"),
         ("Hobonichi HON", "5", "5", "too few cycles to report", ""),
         ("Hobonichi books &amp; calendars", "0", "1", "too few cycles to report", "")),
        labelled_by="report-categories")
    body = f"""
<article class="prose report">
{crumbs((REPORTS_SLUG + "/", "Reports"), (fname, "November 2026"))}
{eyebrow("Monthly Restock Report", "Issue #1", "November 2026")}
<h1>November 2026 Restock Report</h1>
<p class="lede"><strong>The 94 restock cycles that ended in November lasted a median of 2.75 hours. About 35% ended within an hour.</strong> Issue #1 of the Stationery Drop Watch Monthly Restock Report. Most of November's data comes from Nov 10–30, because early-November checks were less frequent.</p>
<div class="kpi-strip">
  <div><strong>110</strong><span>restocks began</span></div>
  <div><strong>94</strong><span>cycles ended</span></div>
  <div><strong>2.75 h</strong><span>median time in stock</span></div>
  <div><strong>35.1%</strong><span>gone within 1 hour</span></div>
</div>
<p>Our checker logged 350 status changes in November, 110 of them restocks. Of those 110 restocks, 93 sold out in November. One more began in October and sold out in November. The speed figures cover all 94 cycles that ended in November.</p>
<p>61% of cycles were gone within 4 hours and 81% within a day. A few long cycles pull the average up to 27.6 hours, so we use the median.</p>
<h2 id="report-speed">How quickly restocks sold out</h2>
{speed}
<p class="muted small"><em>Shares are cumulative.</em></p>
{report_chart_sellout_share()}
<h2 id="report-stores">Official brand stores vs. independent shops</h2>
<p>At official brand stores, meaning stores run by the brand itself, the median restock lasted 1.95 hours. At independent shops, counted together as one group, the median restock lasted 20.11 hours.</p>
{groups}
{report_chart_official_vs_indie()}
<p>The groups carry different product mixes, so this compares groups, not identical items. Independent shops are shown only as a group, never ranked against each other.</p>
<h2 id="report-products">Products that moved fastest</h2>
<p>Nine products had at least three completed cycles in November, sorted here by median time in stock. A higher cycle count means more restocks, not more shops.</p>
{products}
<p>The Starlight Weeks had the shortest typical window, about 30 minutes across 7 cycles, while the Songbird in Blue dot grid lasted longest, about 18 hours. By restock count, the Snufkin Weeks led with 14, followed by the At the Table and Graph Plaid Weeks with 11 each.</p>
<h2 id="report-categories">Category pulse</h2>
<p>Every November change in this log was a Hobonichi Techo 2027 item or a dot grid journal.</p>
{categories}
<p>Weeks made up most of the activity and moved fastest. Dot grid journals lasted much longer, and none of their 11 cycles sold out within an hour. HON and books had too few cycles for a reliable speed figure.</p>
<p>Our limited-edition ink log started Nov 22 and has too few November changes to report. Everyday notebooks and Field Notes tracking began in December.</p>
<h2>What this means for shoppers next month</h2>
<p>If you are waiting on a popular Weeks, plan for a short window. In November the median Weeks restock lasted about an hour and a half, and several were gone in under 30 minutes. A restock alert is the more reliable way to hear about those while they are still available.</p>
<p>Independent shops, as a group, and dot grid journals tended to stay in stock longer. None of this predicts what any shop will restock next, or when.</p>
<p>See what is in stock now on our <a href="/hobonichi-restock-tracker/">Hobonichi</a>, <a href="/hobonichi-weeks-2027/">Weeks</a>, <a href="/hobonichi-techo-2027-covers/">covers</a> and <a href="/dot-grid-journal-restock-tracker/">dot grid journal</a> trackers.</p>
<p>To hear when something comes back, <a href="/follow/">sign up for free restock emails</a>. You can choose instant alerts or one daily roundup at 8:30 PM ET.</p>
<h2>How we measured</h2>
<section class="card report-method">
  <p><strong>How we measured:</strong> Stationery Drop Watch checks public product pages at authorized stationery shops about every 30 minutes. A "restock" is a change to in stock, and a cycle ends at the next change away from in stock on the same listing, timed at the check that detected it. Durations measure time between detections. Gaps can exceed 30 minutes and short restocks can be missed. Cycles detected less than 30 minutes apart are reported as "under 30 minutes". We record whether a listing could be bought, not how many units were available or sold. Period: November 1–30, 2026 (UTC calendar month). Sample: 94 completed restock-to-sellout cycles across 43 listings. This report covers our Hobonichi and dot grid journal log; limited-edition inks are logged separately.</p>
  <p><strong>Coverage note:</strong> Early November checks were less frequent, and most November events were recorded from Nov 10–30 (338 of 350). Until Nov 3 our checker ran hourly, and many of those runs were missed. Also, 72 historical November events were later removed from the public log when certain product lines were taken down, delisted items were retired, or shops became link-only. Figures come from the live public log as fetched on Dec 23, 2026; older copies may show different counts.</p>
  <p>Official brand stores and independent shops are reported separately or as groups; individual independent shops are not ranked. Stationery Drop Watch is independent and not affiliated with any brand or shop mentioned.</p>
</section>
{report_license_note()}
<section class="card" id="cite-this-data">
  <h2>Cite this data</h2>
  <p>{E(REPORT_NOV_CITE)}</p>
  <p>Shop names and URLs are omitted. Matching product details and timestamps to the public tracker may identify shops.</p>
  <p>Download the November 2026 CSV and JSON dataset on <a href="{REPORT_NOV_DATASETS_FOLDER}">GitHub</a>.</p>
</section>
<p class="muted"><em>Data as of Dec 23, 2026. Next issue: December 2026.</em></p>
</article>"""
    article = {"@context": "https://schema.org", "@type": "Article",
               "headline": "November 2026 Restock Report",
               "datePublished": REPORT_NOV_PUBLISHED, "dateModified": REPORT_NOV_PUBLISHED,
               "url": url_for(fname), "image": OG_IMAGE,
               "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE},
               "publisher": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE,
                             "logo": {"@type": "ImageObject", "url": BASE + "assets/brand/icon-512.png"}}}
    return fname, page(fname, REPORT_NOV_TITLE, REPORT_NOV_DESC, body,
                       ld=(crumbs_ld((REPORTS_SLUG + "/", "Reports"), (fname, "November 2026")), article,
                           report_dataset_ld(same_as=[REPORT_NOV_DATASETS_FOLDER, REPORT_NOV_KAGGLE],
                                             distribution=REPORT_NOV_DISTRIBUTION)),
                       og_type="article")


def build_reports_index():
    fname = REPORTS_SLUG + "/"
    body = f"""
<article class="prose">
{crumbs((fname, "Reports"))}
{eyebrow("Reports", "Monthly Restock Report")}
<h1>Monthly Restock Report</h1>
<p class="lede">Stationery Drop Watch publishes monthly restock speed and availability reports from its public tracker log. Official brand stores and independent shops are shown as groups. Independent shops are never ranked against each other.</p>
<ul class="guide-list">
  <li><a href="/{REPORT_NOV_SLUG}/"><strong>Issue #1 · November 2026 Restock Report</strong><br>
  <span class="muted">110 restocks began. Of the 94 cycles that ended, 35% closed within 1 hour. Median time in stock was 2.75 h.</span></a></li>
</ul>
<p class="muted">Issue #2 (December 2026) will follow in early January.</p>
{report_license_note(github_repo=True)}
</article>"""
    collection = tracker_page_ld("Monthly Restock Report", fname, REPORT_NOV_PUBLISHED)
    collection["description"] = ("Monthly restock speed and availability reports from the Stationery Drop Watch public tracker log, "
                                 "with official brand stores and independent shops combined.")
    return fname, page(fname, REPORT_HUB_TITLE, REPORT_HUB_DESC, body,
                       ld=(crumbs_ld((fname, "Reports")), collection,
                           report_dataset_ld(same_as=REPORT_DATASETS_REPO)))


GUIDE_CATEGORIES = {
    "where-to-buy-hobonichi-2027/": "Hobonichi",
    "hobonichi-techo-vs-cousin-vs-weeks/": "Hobonichi",
    "hobonichi-january-start-vs-april-start/": "Hobonichi",
    "hobonichi-japanese-edition-for-english-speakers/": "Hobonichi",
    "hobonichi-2027/": "Hobonichi",
    "best-dot-grid-journals/": "Dot grid journals",
    "holiday-stationery-gift-guide-2026/": "Gifts",
    "last-day-to-order-for-christmas-delivery-2026/": "Shipping",
    "where-to-buy-diamine-inkvent-2026/": "Limited-edition inks",
    "field-notes-quarterly-editions/": "Field Notes",
    "adhd-neurodivergent-journals/": "Journals",
}
GUIDE_TRACKER_LINKS = {
    "where-to-buy-hobonichi-2027/": (HOBO_TRACKER, "Hobonichi restock tracker"),
    "hobonichi-techo-vs-cousin-vs-weeks/": (HOBO_TRACKER, "Hobonichi restock tracker"),
    "hobonichi-january-start-vs-april-start/": (HOBO_TRACKER, "Hobonichi restock tracker"),
    "hobonichi-japanese-edition-for-english-speakers/": (HOBO_TRACKER + "?lang=Japanese", "Japanese Hobonichi listings"),
    "best-dot-grid-journals/": (DOTGRID_SLUG + "/", "Dot grid journal restock tracker"),
    "where-to-buy-diamine-inkvent-2026/": (INK_SLUG + "/", "Limited-edition ink restock tracker"),
    "field-notes-quarterly-editions/": (FIELDNOTES_SLUG + "/", "Field Notes restock tracker"),
    "adhd-neurodivergent-journals/": (DOTGRID_SLUG + "/", "Dot grid journal restock tracker"),
}


def build_guides_index():
    fname = "guides/"
    items = []
    for h, t in GUIDES:
        cat = GUIDE_CATEGORIES.get(h, "Guide")
        items.append(
            f'<li><a href="{h}"><strong>{E(t)}</strong></a>'
            f'<br><span class="guide-meta"><span class="guide-cat">{E(cat)}</span></span>'
            f'<br><span class="muted">{E(guide_blurb(h))}</span></li>')
    body = f"""
<article class="prose">
{crumbs((fname, "Guides"))}
{eyebrow("Guides", f"{len(GUIDES)} guides")}
<h1>Stationery buying guides</h1>
<p class="lede">Short, sourced guides to help you choose and find stationery that sells out. Live stock on the guides comes from the same checks as the tracker, {CHECK_FREQ}.</p>
{signup()}
<ul class="guide-list">{"".join(items)}</ul>
{lamy_see_also()}
{design_index_block()}
</article>"""
    lst = {"@context": "https://schema.org", "@type": "ItemList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": t, "url": url_for(h)} for i, (h, t) in enumerate(GUIDES)]}
    return fname, page(fname, "Stationery buying guides",
                       "Guides on Hobonichi 2027, Diamine Inkvent, Techo vs Cousin vs Weeks, the launch calendar, dot grid journals, holiday gifts and Christmas order dates.",
                       body, ld=(crumbs_ld((fname, "Guides")), lst))

# Soft Days listing confirmed by the owner on 2026-11-06.
# Public permalink is the url below. The card uses the same regular-price line as the
# other Etsy printables (own price: $3.99 as of 2026-12-08, labeled Regular price). Do not print a discount,
# a sale code, an AI-disclosure line, or fee records.
# Fit: an earlier card said the inserts were tested in a Hobonichi Weeks Mega. The
# 2026-11-08 source for these files says the 85 x 175 mm trim was not physically tested.
# That test claim is removed. Do not add a Traveler's notebook fit claim.
# A gated item with url "" is omitted. DROPWATCH_SHOP_PREVIEW=1 can render that empty
# state into DROPWATCH_SITE_OUT only.
_ETSY_LISTING = re.compile(r"^https://www\.etsy\.com/listing/\d+(?:/[a-z0-9-]+)?$")
SHOP_ETSY = [
    dict(title="2027 Printable Planner, Blush", inside="womens", img="assets/shop/womens-2027-printable-planner.jpg",
         alt="2027 printable planner in blush, shown as printed pages", url="https://www.etsy.com/listing/4606759241",
         blurb="The same dated 2027 planner as a PDF you print at home. Sunday start, weekly and monthly pages, dot grid notes."),
    dict(title="2027 Printable Planner for Men", inside="mens", img="assets/shop/mens-2027-printable-planner.jpg",
         alt="2027 printable planner for men in charcoal, shown as printed pages", url="https://www.etsy.com/listing/4606781258",
         blurb="The men's 2027 planner as a PDF you print at home. Weekly and monthly pages, dot grid notes, workout log and budget pages."),
    dict(title="Level Up! My 2027 Kids Planner", inside="levelup-etsy",
         img="assets/shop/levelup-etsy-cover.webp", img_w=812, img_h=1050,
         alt="Front cover of the Level Up! 2027 printable planner", url="https://www.etsy.com/listing/4610143237",
         sub="Printable PDF for kids 7 to 11 · instant download from Etsy",
         hub_sub="Printable PDF",
         blurb="A printable 2027 kids planner that plays like a video game. 12 monthly Levels with Main Quests, Side Quests and Boss Battles, plus a habit tracker and XP bar.",
         details=["US Letter 8.5 x 11 in, no A4", "168 pages, Monday start, 53 weeks", "Reading Quest Log, Trophy Room, Coin Bank",
                  "Printable PDF. The paperback is a separate book on this page.",
                  "Personal-use edition on Etsy. The classroom-license editions are on Teachers Pay Teachers."]),
    dict(id="soft-days", kind="insert", gated=True, price="$3.99",
         title="Soft Days Narrow Planner Inserts",
         img="assets/shop/soft-days-narrow-inserts-900.webp", img_class="sheet", img_w=900, img_h=675,
         url="https://www.etsy.com/listing/4611293526/soft-days-narrow-planner-inserts",
         alt=('Soft Days Narrow Planner Insert Set: four fanned printed tip-in sheets titled Month Dashboard, '
              'Habit Tracker, Weekly Plan, and Meal Planner, on a pale background. The sheet reads '
              '"16 undated tip-in templates · colour + grayscale · Letter & A4" and "Finished cut size 85 × 175 mm", '
              'and "Digital printable · not a physical planner · personal use".'),
         sub="Printable paper tip-ins · personal use · instant download from Etsy",
         sub_unpublished="Printable paper tip-ins · personal use",
         hub_sub="Printable inserts",
         blurb=("Sixteen undated templates you print, cut, and tip in yourself. Color and grayscale editions are the same "
                "16 designs, on US Letter and A4, not 64 different designs. Finished cut size is 85 × 175 mm (3.35 × 6.89 in). "
                "A digital download for personal use."),
         details=["Five PDFs: four 9-page editions (Letter and A4, color and grayscale) and a 2-page printing and tip-in guide",
                  "Two inserts per US Letter or A4 sheet, no bleed. Print at actual size (100%) and measure the 25 mm calibration square before printing the set",
                  "Monday-start weeks. Personal use only: don't share, resell, or redistribute the PDFs",
                  "Not a physical planner, bound refill, sticker sheet, or planner app",
                  "Finished cut size is 85 × 175 mm. Not a Hobonichi product, and not affiliated with or endorsed by Hobonichi."],
         templates=["Month Dashboard", "Habit Tracker (6 habits, 31 daily rows)", "Mood Tracker",
                    "Weekly Plan (Monday start, undated)", "Monthly Budget", "Reading Log", "Pen & Ink Swatches",
                    "Meal Planner (breakfast and lunch/dinner, Monday start)", "Wishlist & Gifts", "Annual Goals",
                    "Monthly Reset", "Order Tracker", "Stationery Inventory", "Brain Dump", "Dot Grid", "Lined Notes"],
         templates_label="16 templates",
         inside="soft-days"),
    dict(id="lines-grid", kind="insert", price="$3.99",
         title="Lines for the Grid Page",
         img="assets/shop/lines-for-the-grid-page.webp", img_class="sheet", img_w=2000, img_h=2000,
         url="https://www.etsy.com/listing/4614089507/lines-for-the-grid-page-printable-tip-in",
         alt=("Lines for the Grid Page: a cream cover reading Lines for the Grid Page beside fanned liner pages "
              "titled Task Lines, Cornell Notes, Habit Tracker, and Weekly Overlay."),
         sub="Printable tip-in liners · personal use · instant download from Etsy",
         hub_sub="Printable liners",
         blurb=("Thirteen undated layouts that turn a narrow planner's grid memo page into lined pages. "
                "Finished cut size is 85 × 175 mm. Warm and Soft Gray line colors. A digital download for personal use."),
         details=["One zip: US Letter and A4 files (two liners per sheet, with crop marks and scale bars) plus single-page 85 × 175 mm files, in Warm and Soft Gray",
                  "13 undated layouts. Print at actual size (100%)",
                  "Personal use only: don't share, resell, or redistribute the PDFs",
                  "Digital download only. Not a physical planner",
                  "Finished cut size is 85 × 175 mm, drawn for a narrow weekly planner whose book is about 94 × 188 mm, including the Hobonichi Weeks. Not a Hobonichi product, and not affiliated with or endorsed by Hobonichi."],
         templates=["Ruled 5 mm", "Ruled 6 mm", "Ruled 7 mm", "Ruled 8 mm", "Task lines",
                    "Two columns", "AM / PM", "Cornell notes", "Meeting page", "Habit tracker",
                    "Weekly overlay", "Half lined", "Dot grid (5 mm)"],
         templates_label="13 layouts",
         inside="lines-grid"),
    # Listed 2026-11-13. Regular price $4.99 (Etsy, checked 2026-12-08).
    # Do not print a discount or a sale code.
    dict(id="holiday-planner", kind="insert", price="$4.99",
         title="The Holiday Planner Pages",
         img="assets/shop/holiday-planner-pages-600.webp", img_class="sheet", img_w=600, img_h=600,  # 2000px original kept beside it
         url="https://www.etsy.com/listing/4616108634/holiday-planner-printable-tip-ins-gift",
         alt=("The Holiday Planner Pages: three cream covers labeled Narrow Weekly 85 × 175 mm, "
              "Pocket A6 95 × 138 mm, and Standard A5 138 × 198 mm, each with a green wreath and a snowflake."),
         sub="Printable holiday tip-ins · personal use · instant download from Etsy",
         hub_sub="Printable tip-ins",
         blurb=("Ten undated pages in three sizes: Narrow Weekly 85 × 175 mm, Pocket A6 95 × 138 mm, and Standard A5 138 × 198 mm. "
                "Seven trackers and planners, plus a cover, a branding page, and a printing and tip-in guide. "
                "A digital download for personal use."),
         details=["Three sizes, 10 pages each: Narrow Weekly 85 × 175 mm, Pocket A6 95 × 138 mm, and Standard A5 138 × 198 mm",
                  "For each size: a US Letter file and an A4 file, with crop marks, dashed cut lines, and 25 mm / 1 inch scale bars, plus a single-page PDF at the exact trim size",
                  "Narrow Weekly and Pocket A6 print 2 pages per sheet. Standard A5 prints 1 page per sheet",
                  "Undated. Print at actual size (100%), then tip in with washi tape or a thin line of glue",
                  "Personal use only: don't share, resell, or redistribute the PDFs",
                  "Digital download only. Not a physical planner, and not affiliated with any planner brand."],
         templates=["Gift Tracker", "Holiday Budget", "Order & Package Tracker", "Card Mailing List",
                    "Party & Menu Planner", "Baking & Meal Prep Timeline", "December Countdown & Bucket List"],
         templates_label="7 trackers & planners",
         inside="holiday-planner"),
    # Listed 2026-11-18. Same card as the other Etsy tip-ins: regular price.
    # Do not print a discount or a sale code.
    dict(id="happy-mail", kind="insert", price="$4.99",
         title="Happy Mail & Washi Club",
         img="assets/shop/happy-mail-washi-club.webp", img_class="sheet", img_w=2000, img_h=2000,
         url="https://www.etsy.com/listing/4620269140/happy-mail-washi-club-printable-tip-ins",
         alt=("Happy Mail & Washi Club: four fanned cream tip-in sheets titled Washi Swatch Club, "
              "Happy Mail Tracker, Snapshot Memories, and Color Palette Lab, on a pale pink background. "
              "The header reads \"4 printable tip-ins · washi swatches · happy mail · snapshots · palettes\" "
              "and \"85 × 175 mm tip-ins for 94 × 188 mm slim weekly planners\"."),
         sub="Printable paper tip-ins · personal use · instant download from Etsy",
         hub_sub="Printable tip-ins",
         blurb=("Four cozy pastel tip-ins you print, cut, and tip in yourself, with a little bunny mascot "
                "on every page: a washi swatch, a happy mail tracker, snapshot memories, and a color palette lab. "
                "Finished cut size is 85 × 175 mm (3.35 × 6.89 in). A digital download for personal use."),
         details=["Four print PDFs, 3 pages each: US Letter and A4, cream and white editions, plus a 1-page printing guide",
                  "Two tip-ins per US Letter or A4 sheet. Print at actual size (100%) and measure the 50 mm scale check bar before you trim",
                  "Each tip-in trims to 85 × 175 mm, including a 4 mm hinge strip on the left edge for washi tape or glue. Sized for planners with a 94 × 188 mm (3.7 × 7.4 in) cover. Planner sizes vary, so please measure yours or test-print on plain paper first",
                  "Personal use only: don't share, resell, or redistribute the PDFs",
                  "Digital download only. Not a physical planner. Not a Hobonichi product, and not affiliated with or endorsed by Hobonichi."],
         templates=["Washi Swatch Club", "Happy Mail Tracker", "Snapshot Memories", "Color Palette Lab"],
         templates_label="4 tip-ins",
         inside="happy-mail"),
    dict(id="seasonal-dashboards", kind="insert", price="$6.99",
         title="Seasonal Reset Dashboards & Slip Pocket",
         img="assets/shop/seasonal-reset-dashboards.webp", img_class="sheet", img_w=2000, img_h=2000,
         url="https://www.etsy.com/listing/4620269960/seasonal-reset-dashboard-printable",
         alt=("Seasonal Reset Dashboards: four fanned cream tip-in sheets titled Spring, Summer, Autumn, "
              "and Winter, each with a line-art arch illustration and a CURRENTLY section, on a pale background. "
              "The header reads \"FOUR PRINTABLE TIP-INS · CUT-AND-FOLD SLIP POCKET\" "
              "and \"85 × 175 mm tip-ins for 94 × 188 mm slim weekly planners\"."),
         sub="Printable paper tip-ins · personal use · instant download from Etsy",
         hub_sub="Printable tip-ins",
         blurb=("Four calm, minimal seasonal reset dashboards to tip into your weekly planner, plus a "
                "cut-and-fold slip pocket for the inside cover. Dashboards trim to 85 × 175 mm (3.35 × 6.89 in). "
                "The slip pocket is 84 × 138 mm (3.31 × 5.43 in) when folded. A digital download for personal use."),
         details=["Four print PDFs, 4 pages each: US Letter and A4, cream and no-fill editions, plus a 2-page printing and assembly guide",
                  "Dashboards print two per US Letter or A4 sheet. Print at actual size (100%) and measure the 50 mm scale check bar before you trim",
                  "Dashboards trim to 85 × 175 mm, including a 4 mm hinge strip on the left edge for washi tape, a vellum strip or glue. The slip pocket is 84 × 138 mm when folded. Sized for planners with a 94 × 188 mm (3.7 × 7.4 in) cover. Planner sizes vary, so please measure yours or test-print on plain paper first",
                  "The no-fill edition is line art only, for vellum or white paper. On vellum, print the no-fill edition",
                  "Personal use only: don't share, resell, or redistribute the PDFs",
                  "Digital download only. Not a physical planner. Not a Hobonichi product, and not affiliated with or endorsed by Hobonichi."],
         templates=["Spring", "Summer", "Autumn", "Winter", "Slip pocket"],
         templates_label="4 dashboards & slip pocket",
         inside="seasonal-dashboards"),
    # Listed 2026-11-22. Same card as the other Etsy tip-ins: regular price.
    # Fit wording is from the listing description (FITS line).
    dict(id="spin-lift-unfold", kind="insert", price="$7.99",
         title="Spin, Lift & Unfold Interactive Tip-Ins",
         img="assets/shop/spin-lift-unfold.webp", img_class="sheet", img_w=1800, img_h=1350,
         url="https://www.etsy.com/listing/4623478927/interactive-planner-tip-ins-printable",
         alt=("Spin, Lift & Unfold: five interactive tip-in sheets in a row, a Side-Quest Roulette card, "
              "a Weather & Light flap card, a gatefold, an Overheard & Ephemera specimen card and a Future-Self Accordion sleeve. "
              "The header reads \"five interactive tip-ins · 85 × 175 mm · fits 94 × 188 mm weekly planners\"."),
         sub="Printable interactive tip-ins · personal use · instant download from Etsy",
         hub_sub="Printable tip-ins",
         blurb=("Five interactive tip-ins that move: spin a wheel, lift flaps, open a gatefold and pull out notes to your future self. "
                "Each piece is 85 × 175 mm, including a 4 mm hinge strip, and fits 94 × 188 mm weekly planners. "
                "A digital download for personal use."),
         details=["Fits Hobonichi Weeks and Hobonichi Weeks Mega, and other narrow weekly planners with a cover of about 94 × 188 mm",
                  "4 PDFs: US Letter and A4, each in color and grayscale. 10 pages in each PDF: print and cut guide, 7 printable sheets, assembly steps and an about page. A print guide (README) is in the download",
                  "Full-length cut lines, dashed score lines, hatched glue zones and a 50 mm scale bar on every sheet. Print at 100% / actual size and check that each section of the scale bar measures 10 mm",
                  "You will also need scissors or a trimmer, a craft knife and metal ruler, a scoring tool, glue or double-sided tape, washi tape, and one small flat paper brad or a knotted thread for the wheel",
                  "Personal use only: don't share, resell, or redistribute the files or printed copies",
                  "Digital download only. Not a Hobonichi product, and not affiliated with or endorsed by Hobonichi."],
         templates=["Side-Quest Roulette", "Sensory Time Capsule", "What I Changed My Mind About",
                    "Overheard & Ephemera", "Future-Self Accordion"],
         templates_label="5 interactive tip-ins",
         inside="spin-lift-unfold"),
    dict(id="a5-cozy", kind="insert", price="$6.99",
         title="A5 Cozy Planner Inserts",
         img="assets/shop/a5-cozy-planner-inserts.webp", img_class="sheet", img_w=1800, img_h=1350,
         url="https://www.etsy.com/listing/4623487808/a5-planner-inserts-printable-cozy",
         alt=("A5 Cozy Planner Insert Set: three fanned A5 pages with soft watercolor-style art, a capybara at a cafe table, "
              "a sleeping cat by a bookshelf and a bunny with happy mail. "
              "The header reads \"printable · fits 148 × 210 mm (A5) · color + grayscale\"."),
         sub="Printable A5 planner pages · personal use · instant download from Etsy",
         hub_sub="Printable inserts",
         blurb=("A cozy set of A5 planner pages with soft, original watercolor-style art: a capybara cafe, a sleeping cat by a bookshelf, "
                "a pressed sakura and ginkgo bouquet and a bunny with happy mail. Print the pages you need, trim them and add them "
                "to your planner, binder or notebook. A digital download for personal use."),
         details=["Fits Hobonichi Techo Cousin (A5) and other A5 planners. Each page trims to 148 × 210 mm (5.83 × 8.27 in). Planner sizes vary, so please measure yours or test-print one page on plain paper first",
                  "4 print PDFs, 10 sheets each: US Letter and A4, in color and grayscale. A short README with printing steps is in the download",
                  "A 7 mm hinge strip on the binding edge is marked with a dashed line, for washi tape, glue or binder holes. No punch guide is printed",
                  "Print at 100% / actual size with \"Fit to page\" and \"Shrink\" turned off. Each sheet has a 50 mm scale bar. Thin cut lines run edge to edge, no bleed",
                  "Personal use only: don't share, resell, or redistribute the files or printed copies",
                  "Digital download only. Returns and exchanges are not accepted. Not a Hobonichi product, and not affiliated with or endorsed by Hobonichi."],
         templates=["Kissaten Capybara Cafe dashboard", "Cozy Neko Bookshelf dashboard", "Botanical reset dashboard",
                    "Little Notes & Happy Mail dashboard", "Grid, dot grid & lines notes page", "Year in Pixels",
                    "Weekly spread, left page", "Weekly spread, right page"],
         templates_label="8 A5 pages",
         inside="a5-cozy"),
]


# Teachers Pay Teachers is two collection cards. Individual listings stay on the store,
# so a new listing does not need a site change. No prices, and no bundle listing.
TPT_STORE = "https://www.teacherspayteachers.com/store/stationery-drop-watch"
_TPT_LISTING = re.compile(r"^https://www\.teacherspayteachers\.com/Product/[A-Za-z0-9-]+$")
_TPT_STORE = re.compile(r"^https://www\.teacherspayteachers\.com/store/[a-z0-9-]+$")
def _tile(stem, alt, url):
    """A square listing cover: 600px file, with a 300px srcset candidate for phones."""
    return dict(src=f"/assets/shop/tiles/{stem}-600.webp", src300=f"/assets/shop/tiles/{stem}-300.webp",
                w=600, h=600, alt=alt, url=url)

SHOP_TPT = [
    dict(id="level-up-collection",
         title="Level Up!",
         blurb="Pixel-art, video-game classroom printables for grades 2-5.",
         url=TPT_STORE,
         tiles=[
             _tile("level-up-student-planner",
                   "Level Up! 2027 Student Planner cover: pixel-art title, sample planner pages, grades 2-5, 170 pages, Monday start.",
                   "https://www.teacherspayteachers.com/Product/Level-Up-2027-Student-Planner-Video-Game-Theme-Printable-Planner-Grades-2-5-18365192"),
             _tile("level-up-goal-quest",
                   "Level Up! Goal Setting Quest Pack cover: pixel-art title, a goal sheet, an XP tracker, and achievement badges.",
                   "https://www.teacherspayteachers.com/Product/Level-Up-Goal-Setting-Quest-Pack-Video-Game-Theme-Goal-Habit-Trackers-18365256"),
             _tile("level-up-end-of-year",
                   "Level Up! End of Year and Summer Review cover: pixel-art title, a word search, a math page, and a logic grid.",
                   "https://www.teacherspayteachers.com/Product/Level-Up-End-of-Year-Review-Packet-Video-Game-Theme-Summer-Review-Puzzles-18365295"),
             _tile("level-up-classroom-kit",
                   "Level Up! Classroom Quest Kit cover: pixel-art title, a reading map, a rank ladder, and brag tags.",
                   "https://www.teacherspayteachers.com/Product/Level-Up-Classroom-Quest-Kit-Video-Game-Reading-Log-XP-Chart-Brag-Tags-18365332"),
         ]),
    dict(id="cute-pastel-collection",
         title="Cute Pastel",
         blurb="Soft pastel picture supports for PreK-2 and special ed.",
         url=TPT_STORE,
         tiles=[
             _tile("cute-pastel-visual-schedule",
                   "Cute Pastel Visual Schedule Cards cover: kawaii routine cards for arrival, circle time, lunch, and recess.",
                   "https://www.teacherspayteachers.com/Product/Cute-Pastel-Visual-Schedule-Cards-43-Kawaii-Daily-Routine-Cards-PreK2-SpEd-18381500"),
             _tile("cute-pastel-first-then",
                   "Cute Pastel First/Then and Now/Next boards cover: a Work First card and a Sticker reward.",
                   "https://www.teacherspayteachers.com/Product/Cute-Pastel-First-Then-Now-Next-Boards-Kawaii-Visual-Supports-Reward-Cards-18381421"),
             _tile("cute-pastel-classroom-labels",
                   "Cute Pastel Classroom Labels cover: crayon, marker, reading center, and name labels.",
                   "https://www.teacherspayteachers.com/Product/Cute-Pastel-Classroom-Labels-Editable-Kawaii-Supply-Bin-Labels-with-Pictures-18381372"),
             _tile("cute-pastel-calm-down",
                   "Cute Pastel Calm Down Corner Kit cover: a calm corner poster and breathing shape cards.",
                   "https://www.teacherspayteachers.com/Product/Cute-Pastel-Calm-Down-Corner-Kit-Kawaii-Breathing-Cards-Calm-Choices-SEL-18381516"),
         ]),
]

# FIX-06: prices on /shop. Amazon list prices were read from each product's own amazon.com page on
# 2026-11-04 (buy box and format swatch; no strikethrough or deal shown). A None here shows "See price on Amazon".
# A missing ASIN, or a None value, shows "See price on Amazon".
# B0HRTLMZ1M and B0HRTTCH4D list prices were $14.99 on their Amazon pages on 2026-11-16
# (07:57 AM ET / America/Detroit; both In Stock). Owner asked to show $14.99 on both cards.
# B0HQW8273V (Level Up! paperback) was $19.99 in the buy box and Paperback swatch on its Amazon page
# on 2026-11-16 (11:48 AM ET). Owner approved showing it in the same format as the other cards.
# B0HSTYDQ8K (Habit & Mood Tracker Journal, A5 paperback) was $14.99 in the buy box on its Amazon page
# on 2026-11-25 (about 10:55 AM ET), the same as the 6x9 edition it replaces on /shop.
# B0HV12KYY5 (Dump First, Sort Later, A5 paperback) was $14.99 in the buy box (In Stock, sold by Amazon.com)
# on its Amazon page on 2026-12-05 (about 10:20 PM ET).
# Dec 12, 2026 (owner approved dropping static prices on /shop): no Amazon list prices are printed, because nothing keeps
# them current. Every Amazon card falls back to "See price on Amazon". General price talk stays fine.
# B0HWCRKFQS (The Raised-Bed Garden Planner) showed a price on its Amazon page on 2026-12-16 (about 8:04 AM ET).
# It is not printed on the card.
AMAZON_LIST_PRICES = {}
SHOP_LABELS = {"B0HRTLMZ1M": "2027 Planner, Blush", "B0HSTYDQ8K": "Habit & Mood Tracker Journal", "B0HQ5X3C7D": "Reading Journal",
               "B0HWCRKFQS": "The Raised-Bed Garden Planner",
               "B0HV12KYY5": "Dump First, Sort Later", "B0HW2G7T4F": "5-Minute Shutdown", "B0HRTTCH4D": "2027 Planner for Men", "B0HQW8273V": "Level Up! My 2027 Planner"}
# Order approved by the owner Dec 16, 2026 (t3391u): Dump First, 5-Minute Shutdown, Reading Journal, Raised-Bed Garden,
# Level Up!, 2027 for Men, Habit & Mood, 2027 Blush. SHOP_SPECS (Sizes and formats table) follows the same order.
SHOP_ORDER = ("B0HV12KYY5", "B0HW2G7T4F", "B0HQ5X3C7D", "B0HWCRKFQS", "B0HQW8273V", "B0HRTTCH4D", "B0HSTYDQ8K", "B0HRTLMZ1M")
# Optional note under the detail bullets. The 8.5x11 planners and the 6x9 Habit & Mood Tracker
# remain linked notes on the A5 cards, not featured cards of their own. Link text matches the
# owner-approved phrasing ("Also available in 6x9" is the owner's wording, Nov 25).
SHOP_ALSO = {
    "B0HRTLMZ1M": {
        "before": "Also comes in ",
        "link_text": "8.5x11 hardcover, Sunday start",
        "url": "https://www.amazon.com/dp/B0HPBDNS7F",
    },
    "B0HRTTCH4D": {
        "before": "Also comes in ",
        "link_text": "8.5x11 paperback, Sunday start",
        "url": "https://www.amazon.com/dp/B0HP9PXSR1",
    },
    "B0HSTYDQ8K": {
        "before": "Also available in ",
        "link_text": "6x9 paperback",
        "url": "https://www.amazon.com/dp/B0HQ5TLDK3",
    },
}
# Free companion printables on The Print Drop for our printed journals (owner approved this exact text Dec 10, 2026, 6:52 PM ET).
# The tip-in page is live at theprintdrop.com/tip-ins/dump-first-sort-later (read Dec 10, 2026).
SHOP_COMPANION = {
    "B0HV12KYY5": {
        "link_text": "Free companion printables",
        "after": " made to fit this journal are available on The Print Drop, our tool for making custom planner pages.",
        "url": "https://theprintdrop.com/tip-ins/dump-first-sort-later",
    },
    # Same owner-approved text. Page live at theprintdrop.com/tip-ins/5-minute-shutdown (Planner Studio, Dec 14, 2026 10:06 AM ET;
    # curl 200, title "Free Printables for 5-Minute Shutdown"); the URL is printed on page 4 of the book.
    "B0HW2G7T4F": {
        "link_text": "Free companion printables",
        "after": " made to fit this journal are available on The Print Drop, our tool for making custom planner pages.",
        "url": "https://theprintdrop.com/tip-ins/5-minute-shutdown",
    },
    # Owner approved Dec 16, 2026 at 5:10 PM ET. Page live at theprintdrop.com/tip-ins/raised-bed-garden-planner (curl 200).
    # The card calls this book a planner, so the noun is planner.
    "B0HWCRKFQS": {
        "link_text": "Free companion printables",
        "after": " made to fit this planner are available on The Print Drop, our tool for making custom planner pages.",
        "url": "https://theprintdrop.com/tip-ins/raised-bed-garden-planner",
    },
}
# Shared regular price for Etsy printables that don't set their own.
ETSY_PRICE = ("$6.99",)
# Interior previews, web-sized into assets/shop/inside/: our own Etsy listing images (etsy/printables/*/listing-images)
# and, for the Amazon books, interior spreads Kiln exported from the print files (keyed by ASIN). (file stem, caption)
def _inside_dim(inside, stem):
    """Pixel size of a shop preview, so the image reserves its box before it loads."""
    path = ROOT / "site/assets/shop/inside" / f"{inside}-{stem}.jpg"
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return (800, 600)

def _local_img_dim(src):
    """Pixel size of a site-local cover, so a lazy image reserves its box (no width/height left it 0px tall and it could
    stay blank). Returns None for a missing file or an external URL."""
    path = ROOT / "site" / src.split("?")[0].lstrip("/")
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None

# Cloudflare Images transformations (zone setting turned on Nov 30, 2026). Each local raster <img> keeps its original
# file as src (no-srcset fallback; og:image/twitter:image are meta tags and never touched) and gets a srcset of
# /cdn-cgi/image/ widths, so phones download a smaller AVIF/WebP. onerror=redirect sends the browser to the original file
# if a transformation ever fails. SVGs and external images are left alone. Density (1x/2x) pairs such as the footer
# badges keep their densities and are resized from the largest file to the shown width (Nov 30 follow-up).
CF_IMG_WIDTHS = (160, 240, 320, 480, 640, 800, 960, 1200, 1600)
CF_IMG_OPTS = "quality=75,format=auto,fit=scale-down,onerror=redirect"
CF_IMG_MAX_SLOT = 1140  # .wrap is 1180px wide with 20px padding each side
# See-inside page spreads hold small print, so they are re-rendered from the print files at 2400px and served sharper
# (Dec 16, 2026): more widths, quality 85, a content-hash ?v= on every Cloudflare URL (the file names never change, so a
# re-render would otherwise sit behind the day-long asset cache), and a tap-to-open link to the full-size file.
INSIDE_IMG_PREFIX = "/assets/shop/inside/"
INSIDE_IMG_WIDTHS = (480, 800, 1000, 1400, 1800, 2400)
INSIDE_IMG_OPTS = "quality=85,format=auto,fit=scale-down,onerror=redirect"
_CF_IMG_TAG = re.compile(r"<img\b[^>]*>")
_CF_IMG_SRC = re.compile(r'^/assets/[^"?#]+\.(?:jpe?g|png|webp)(?:\?[^"#]*)?$', re.I)
_CF_IMG_SIZE_CACHE = {}

def _cf_attr(tag, name):
    m = re.search(r'\s' + name + r'="([^"]*)"', tag)
    return m.group(1) if m else None

def _cf_img_width(src):
    """Pixel width of the original file under site/, or None if it is not there."""
    if src not in _CF_IMG_SIZE_CACHE:
        dim = _local_img_dim(src)
        _CF_IMG_SIZE_CACHE[src] = dim[0] if dim else None
    return _CF_IMG_SIZE_CACHE[src]

def cf_image_url(src, width, opts=CF_IMG_OPTS):
    return f"/cdn-cgi/image/width={width},{opts}{src}"

def inside_img_url(src):
    """A See-inside file with ?v=<content hash>, so the URL changes whenever the picture does. Other files pass through."""
    path = src.split("?")[0]
    if not path.startswith(INSIDE_IMG_PREFIX):
        return src
    try:
        digest = hashlib.sha256((ROOT / "site" / path.lstrip("/")).read_bytes()).hexdigest()[:10]
    except OSError:
        return src
    return f"{path}?v={digest}"

def inside_zoom(src, img_html):
    """Wrap a See-inside <img> in a link to the full-size file (new tab), so small print on a spread can be read."""
    return f'<a class="inside-zoom" href="{E(inside_img_url(src))}" target="_blank" rel="noopener">{img_html}</a>'

def _cf_img_tag(m):
    tag = m.group(0)
    src = _cf_attr(tag, "src")
    if not src or not _CF_IMG_SRC.match(src):
        return tag
    old_srcset = _cf_attr(tag, "srcset")
    if old_srcset and re.search(r"\s\d+(?:\.\d+)?x\s*(?:,|$)", old_srcset):
        return _cf_density_tag(tag, src, old_srcset)
    # A hand-made w srcset (300/600, 900/1800 files) keeps its breakpoints; the largest local file is the source.
    old = [(u, int(w)) for u, w in re.findall(r"(\S+)\s+(\d+)w", old_srcset or "")]
    source = src
    if old and all(_CF_IMG_SRC.match(u) for u, _ in old):
        source = max(old, key=lambda c: c[1])[0]
    natural = _cf_img_width(source)
    if not natural and source != src:
        source, natural = src, _cf_img_width(src)
    if not natural:
        return tag
    opts, steps = CF_IMG_OPTS, CF_IMG_WIDTHS
    if source.startswith(INSIDE_IMG_PREFIX):
        opts, steps = INSIDE_IMG_OPTS, INSIDE_IMG_WIDTHS
        source = inside_img_url(source)
    widths = sorted({w for w in steps if w < natural} | {w for _, w in old if w < natural} | {natural})
    srcset = ", ".join(f"{cf_image_url(source, w, opts)} {w}w" for w in widths)
    sizes = _cf_attr(tag, "sizes")
    if not sizes:
        shown = _cf_attr(tag, "width")
        slot = min(int(shown) if shown and shown.isdigit() else natural, natural, CF_IMG_MAX_SLOT)
        sizes = f"(max-width:{slot}px) 100vw, {slot}px"
    tag = re.sub(r'\s(?:srcset|sizes)="[^"]*"', "", tag)
    return tag.replace(f' src="{src}"', f' src="{src}" srcset="{srcset}" sizes="{sizes}"', 1)

def _cf_density_tag(tag, src, old_srcset):
    """1x/2x pair (footer badges): same densities, each resized from the largest local file to width x density."""
    old = [(u, float(d)) for u, d in re.findall(r"(\S+)\s+(\d+(?:\.\d+)?)x", old_srcset)]
    shown = _cf_attr(tag, "width")
    if not old or not shown or not shown.isdigit() or not all(_CF_IMG_SRC.match(u) for u, _ in old):
        return tag
    source = max(old, key=lambda c: c[1])[0]
    natural = _cf_img_width(source)
    if not natural:
        return tag
    densities = sorted({d for _, d in old})
    if densities[-1] < 3 and natural > int(shown) * densities[-1]:
        densities.append(3.0)  # 3x phones get the extra pixels the largest file has
    parts = [f"{cf_image_url(source, min(natural, round(int(shown) * d)))} {d:g}x" for d in densities]
    return tag.replace(f' srcset="{old_srcset}"', f' srcset="{", ".join(parts)}"', 1)

_CF_PICTURE = re.compile(r"<picture>.*?</picture>", re.S)
_CF_SOURCE = re.compile(r"<source\b[^>]*>")

def _cf_source_srcset(old_srcset, shown):
    """A <source> srcset of local raster files, re-pointed at /cdn-cgi/image/ (w or x descriptors), or None."""
    w_old = [(u, int(w)) for u, w in re.findall(r"(\S+)\s+(\d+)w", old_srcset)]
    x_old = [(u, float(d)) for u, d in re.findall(r"(\S+)\s+(\d+(?:\.\d+)?)x", old_srcset)]
    cands = w_old or x_old
    if not cands or (w_old and x_old) or not all(_CF_IMG_SRC.match(u) for u, _ in cands):
        return None
    source = max(cands, key=lambda c: c[1])[0]
    natural = _cf_img_width(source)
    if not natural:
        return None
    if w_old:
        widths = sorted({w for w in CF_IMG_WIDTHS if w < natural} | {w for _, w in w_old if w < natural} | {natural})
        return ", ".join(f"{cf_image_url(source, w)} {w}w" for w in widths)
    if not shown or not shown.isdigit():
        return None
    densities = sorted({d for _, d in x_old})
    if densities[-1] < 3 and natural > int(shown) * densities[-1]:
        densities.append(3.0)
    return ", ".join(f"{cf_image_url(source, min(natural, round(int(shown) * d)))} {d:g}x" for d in densities)

def _cf_picture(m):
    """<picture> sources (the WebP footer badges) win over the <img> srcset, so they are re-pointed too."""
    block = m.group(0)
    img = _CF_IMG_TAG.search(block)
    shown = _cf_attr(img.group(0), "width") if img else None
    def fix(sm):
        tag = sm.group(0)
        old = _cf_attr(tag, "srcset")
        new = _cf_source_srcset(old, shown) if old else None
        return tag.replace(f' srcset="{old}"', f' srcset="{new}"', 1) if new else tag
    return _CF_SOURCE.sub(fix, block)

def cf_images(doc):
    doc = _CF_PICTURE.sub(_cf_picture, doc)
    return _CF_IMG_TAG.sub(_cf_img_tag, doc)

# Rendered widths of /shop "See inside" figures and collection tiles, measured in Chrome at 320-1440px (Nov 30, 2026).
# A shop card is one column with the cover above the text to 600px, cover beside the text to 760px, two cards per row to
# 1180px, then fixed. Used only as srcset `sizes` hints, so a later CSS change can only make a download a bit off, never
# break an image.
INSIDE_FULL_SIZES = ("(max-width:600px) calc(100vw - 58px), (max-width:760px) calc(100vw - 240px), "
                     "(max-width:1180px) calc(50vw - 229px), 361px")
INSIDE_HALF_SIZES = ("(max-width:600px) calc(50vw - 33px), (max-width:760px) calc(50vw - 124px), "
                     "(max-width:1180px) calc(25vw - 119px), 177px")
INSIDE_SAMPLE_REST_SIZES = ("(max-width:600px) calc(100vw - 58px), (max-width:760px) calc(50vw - 124px), "
                            "(max-width:1180px) calc(25vw - 119px), 177px")
COLLECTION_TILE_SIZES = "(max-width:760px) calc((100vw - 64px) / 2), (max-width:1180px) calc(25vw - 35px), 260px"

def inside_sizes(grid, n):
    """`sizes` for figure n of an .inside-grid (style.css: .spreads and .inserts are one column; otherwise the first
    figure spans both columns, and .samples drops to one column at 600px)."""
    if n == 0 or " spreads" in grid or " inserts" in grid:
        return INSIDE_FULL_SIZES
    return INSIDE_SAMPLE_REST_SIZES if " samples" in grid else INSIDE_HALF_SIZES

# Optional cache-busting version per ASIN for its See inside images (appended as ?v=).
SHOP_INSIDE_VERSION = {"B0HW2G7T4F": "1"}
SHOP_INSIDE = {
    "B0HRTLMZ1M": [("january-month-pages", "January calendar and Goals & Priorities pages"),
                   ("weekly-spread-dec28-2026-jan3-2027", "Weekly spread, Dec 28, 2026 to Jan 3, 2027")],
    "B0HRTTCH4D": [("january-month-pages", "January calendar and Goals & Priorities pages"),
                   ("weekly-spread-dec28-2026-jan3-2027", "Weekly spread, Dec 28, 2026 to Jan 3, 2027")],
    "B0HPBDNS7F": [("monthly-calendar-goals-spread-p6-7", "January calendar and Goals & Priorities, pages 6-7"),
                   ("weekly-spread-p12-13", "Weekly spread, Jan 3 to 9, pages 12-13")],
    "B0HQ5TLDK3": [("habit-and-mood-tracker-spread-p6-7", "Habit tracker and mood tracker, pages 6-7"),
                   ("weekly-checkin-spread-p8-9", "Weekly check-in, pages 8-9")],
    "B0HSTYDQ8K": [("habit-and-mood-tracker-spread-p6-7", "Habit tracker and mood tracker, pages 6-7"),
                   ("weekly-checkin-spread-p8-9", "Weekly check-in, pages 8-9")],
    "B0HQ5X3C7D": [("genre-tracker-books-read-log-spread-p12-13", "Genre tracker and books-read log, pages 12-13"),
                   ("book-review-spread-p24-25", "Book review pages, pages 24-25")],
    # Owner preview spreads (pages 4-5, 6-7 and 40-41), gray mat cropped off, resized to 1000px wide. Dec 16, 2026.
    # Companion line added the same day (5:10 PM ET) once theprintdrop.com/tip-ins/raised-bed-garden-planner returned 200.
    "B0HWCRKFQS": [("my-garden-and-garden-layout-spread-p4-5", "My Garden and Garden Layout, pages 4-5"),
                   ("soil-calculator-and-spacing-chart-spread-p6-7", "Soil and compost calculator and spacing chart, pages 6-7"),
                   ("garden-week-spread-p40-41", "Garden week spread, pages 40-41")],
    "B0HV12KYY5": [("brain-dump-and-triage-spread-p6-7", "Brain dump and gentle triage, pages 6-7"),
                   ("sensory-check-and-idea-parking-spread-p166-167", "Sensory check and idea parking lot, pages 166-167")],
    # Kiln's final previews (final/previews/preview-03 and preview-04, rendered from the final interior PDF sha256 edc28a20...,
    # the 128-page version with the printables note on page 4), resized to 1000px wide. Dec 14, 2026.
    "B0HW2G7T4F": [("evening-unwind-menu-and-night-001-spread-p4-5", "Evening Unwind Menu and Night 001, pages 4-5"),
                   ("night-spread-p6-7", "Night 002 and Night 003, pages 6-7")],
    "B0HP9PXSR1": [("monthly-calendar-goals-spread-p6-7", "January calendar and Goals & Priorities, pages 6-7"),
                   ("weekly-spread-p12-13", "Weekly spread, Jan 3 to 9, pages 12-13")],
    "womens": [("04-weekly-spread-dec27-jan2", "Weekly spread, Dec 27 to Jan 2"), ("05-monthly-calendar-january", "Monthly calendar, January"),
               ("06-habit-tracker-january", "Habit tracker, January")],
    "mens": [("04-weekly-spread-dec27-jan2", "Weekly spread, Dec 27 to Jan 2"), ("05-monthly-calendar-january", "Monthly calendar, January"),
             ("06-habit-tracker-january", "Habit tracker, January")],
}

def _sample(src, alt, caption, w, h):
    """One collapsed-disclosure figure. The link opens this same file, with no second artwork."""
    return {"src": src, "alt": alt, "caption": caption, "w": w, "h": h}

# Covers are card thumbs, not members of these lists. Soft Days uses the three inserts only.
SHOP_SAMPLES = {
    "levelup-etsy": {"class": " samples", "items": [
        _sample("/assets/shop/inside/levelup-etsy-p009.webp",
                "Level Up! printable planner sample page: January 2027 Monday-start World Map calendar.",
                "January 2027 calendar, page 9. Sample from the printable PDF.", 812, 1050),
        _sample("/assets/shop/inside/levelup-etsy-p012.webp",
                "Level Up! printable planner sample page: Week 2 dated Monday-start Week Plan.",
                "Week 2 plan, January 4 to 10, page 12. Sample from the printable PDF.", 812, 1050),
        _sample("/assets/shop/inside/levelup-etsy-p013.webp",
                "Level Up! printable planner sample page: Week 2 Save Point with habit tracker, mood and XP.",
                "Week 2 save point, page 13. Sample from the printable PDF.", 812, 1050),
    ]},
    "B0HQW8273V": {
        "class": " samples",
        "note": "Sample pages from the print-ready file, not photographs of a printed copy.",
        "items": [
        _sample("/assets/shop/inside/levelup-print-p009.webp",
                "Level Up! paperback planner sample page: January 2027 Monday-start World Map calendar.",
                "January 2027 calendar, page 9.", 812, 1050),
        _sample("/assets/shop/inside/levelup-print-p012.webp",
                "Level Up! paperback planner sample page: Week 2 dated Monday-start Week Plan.",
                "Week 2 plan, January 4 to 10, page 12.", 812, 1050),
        _sample("/assets/shop/inside/levelup-print-p013.webp",
                "Level Up! paperback planner sample page: Week 2 Save Point with habit tracker, mood and XP.",
                "Week 2 save point, page 13.", 812, 1050),
    ]},
    "soft-days": {"class": " samples inserts", "items": [
        _sample("/assets/shop/inside/softdays-weekly-color.webp",
                "Soft Days printable insert sample, soft colour: Weekly Plan, Monday start.",
                "Weekly Plan, Monday start. Sample of a colour insert.", 511, 1051),
        _sample("/assets/shop/inside/softdays-habit-gray.webp",
                "Soft Days printable insert sample, grayscale: Habit Tracker with six-habit key.",
                "Habit Tracker. Sample of a grayscale insert.", 511, 1051),
        _sample("/assets/shop/inside/softdays-swatches-color.webp",
                "Soft Days printable insert sample, soft colour: Pen & Ink Swatches.",
                "Pen & Ink Swatches. One Soft Days insert, not a separate swatch product.", 511, 1051),
    ]},
    "lines-grid": {"class": " samples inserts", "note": "Layouts from the print file, not a photograph of a printed copy.", "items": [
        _sample("/assets/shop/inside/lines-grid-layouts.webp",
                "Lines for the Grid Page print file: the liner layouts, including ruled pages, task lines, Cornell notes, a habit tracker, a weekly overlay, and a dot grid, in Warm and Soft Gray.",
                "The 13 layouts, from the print file.", 2700, 2025),
    ]},
    "holiday-planner": {"class": " samples inserts", "note": "Layouts from the print file, not a photograph of a printed copy.", "items": [
        _sample("/assets/shop/inside/holiday-planner-layouts.webp",
                "The Holiday Planner Pages print file: Gift Tracker, Holiday Budget, Order and Package Tracker, Card Mailing List, Party and Menu Planner, Baking and Meal Prep Timeline, and December Countdown, shown in Standard A5.",
                "The 7 trackers and planners, shown in Standard A5. The same layouts come in Narrow Weekly and Pocket A6.", 2700, 2025),
    ]},
    "happy-mail": {"class": " samples inserts", "note": "Layouts from the print file, not a photograph of a printed copy.", "items": [
        _sample("/assets/shop/inside/happy-mail-washi-club-included.webp",
                "Happy Mail & Washi Club print file: Sheet 1 and Sheet 2 in the cream and white editions, showing Washi Swatch Club, Happy Mail Tracker, Snapshot Memories, and Color Palette Lab.",
                "The four tip-ins, shown as cream and white print sheets.", 2000, 2000),
    ]},
    "seasonal-dashboards": {"class": " samples inserts", "note": "Layouts from the print file, not a photograph of a printed copy.", "items": [
        _sample("/assets/shop/inside/seasonal-reset-dashboards-included.webp",
                "Seasonal Reset Dashboards print file: Spring and Summer, Autumn and Winter, the slip pocket template, and the no-fill edition for vellum.",
                "The four dashboards, the slip pocket, and the no-fill edition, from the print file.", 2000, 2000),
    ]},
    "spin-lift-unfold": {"class": " samples inserts", "note": "Sheets from the print file (US Letter, color), not a photograph of a printed copy.", "items": [
        _sample("/assets/shop/inside/spin-roulette-color.webp",
                "Spin, Lift & Unfold print file, sheet 1 of 7: No. 01 Side-Quest Roulette, the card with a cut-out window and quest log, and the printed quest wheel and blank wheel.",
                "No. 01 Side-Quest Roulette. Sample of a color sheet.", 1000, 964),
        _sample("/assets/shop/inside/spin-time-capsule-color.webp",
                "Spin, Lift & Unfold print file, sheet 2 of 7: No. 02 Sensory Time Capsule, three lift-up flaps (Weather & Light, Soundtrack, Scent & Texture) and the base card for Week in Review, Small Win or Surprise, and Carry It Forward.",
                "No. 02 Sensory Time Capsule. Sample of a color sheet.", 1000, 964),
        _sample("/assets/shop/inside/spin-gatefold-color.webp",
                "Spin, Lift & Unfold print file, sheet 3 of 7: No. 03 What I Changed My Mind About, the gatefold with Used to Think, The Upgraded Rule and The Plot Twist.",
                "No. 03 What I Changed My Mind About, the gatefold. Sample of a color sheet.", 1000, 964),
    ]},
    "a5-cozy": {"class": " samples", "note": "Pages from the print file (US Letter, color), not photographs of a printed copy.", "items": [
        _sample("/assets/shop/inside/a5-cozy-capybara-color.webp",
                "A5 Cozy Planner Inserts print file: the Kissaten Capybara Cafe dashboard, Slow Mornings & Sweet Treats, with a capybara illustration and Currently savoring lines for sipping, reading, listening to and looking forward to.",
                "Kissaten Capybara Cafe dashboard. Sample of a color page.", 700, 994),
        _sample("/assets/shop/inside/a5-cozy-year-in-pixels-color.webp",
                "A5 Cozy Planner Inserts print file: the Year in Pixels page, 12 months by 31 days, with a color key.",
                "Year in Pixels. Sample of a color page.", 700, 994),
        _sample("/assets/shop/inside/a5-cozy-weekly-left-color.webp",
                "A5 Cozy Planner Inserts print file: the Weekly Rhythm page, with weekly dinners and prep, morning anchors, evening save-point and Sunday reset ritual.",
                "Weekly spread, left page. Sample of a color page.", 700, 994),
    ]},
}

import hashlib as _hl
ASSET_V = {n: _hl.md5((SITE / 'assets' / n).read_bytes()).hexdigest()[:8] for n in ('style.css', 'app.js', 'local-time.js')}

def shop_preview():
    return os.environ.get("DROPWATCH_SHOP_PREVIEW") == "1"

def etsy_listing_url(item):
    """A real public listing URL, or "" when the release gate is still closed."""
    url = (item.get("url") or "").strip()
    if not url:
        return ""
    if not _ETSY_LISTING.match(url):
        raise SystemExit(f"{item.get('title', 'Etsy item')}: listing URL must be https://www.etsy.com/listing/<id> with no placeholder")
    return url

def tpt_listing_url(item):
    """A plain Teachers Pay Teachers product URL, with no tracking query."""
    url = (item.get("url") or "").strip()
    if not _TPT_LISTING.match(url):
        raise SystemExit(f"{item.get('title', 'TpT item')}: listing URL must be a plain https://www.teacherspayteachers.com/Product/... link")
    return url

def etsy_listings():
    """Listings this build may render. A gated item with no URL is omitted unless this is a preview build."""
    preview = shop_preview()
    out = []
    for item in SHOP_ETSY:
        url = etsy_listing_url(item)
        if url:
            out.append(item)
        elif item.get("gated"):
            if preview:
                out.append(item)
        else:
            raise SystemExit(f"{item['title']} is missing a public Etsy listing URL")
    return out

def shop_inserts_public():
    """True when this build shows a printable insert (live listing, or an explicit preview)."""
    return any(e.get("kind") == "insert" for e in etsy_listings())

def shop_cta_line():
    if shop_inserts_public():
        return "Planners, journals, and printable inserts we make, printed on Amazon and as PDFs on Etsy"
    return "2027 planners and journals we make, printed on Amazon and printable on Etsy"

SHOP_LASTMOD = PRINT_DROP_LASTMOD

def shop_lastmod():
    """Sitemap lastmod for /shop/: the day its content last changed. Bump SHOP_LASTMOD with any /shop change."""
    return SHOP_LASTMOD

# The Print Drop (https://theprintdrop.com/free-vs-pro). Keep prices and promotions on the landing page.
PRINT_DROP_URL = "https://theprintdrop.com/"
PRINT_DROP_ICON = "/assets/brand/the-print-drop-icon.svg?v=20261213"
PRINT_DROP_COPY = {
    "eyebrow": "Made by us",
    "title": "The Print Drop",
    "body": ("A little studio for custom planner pages you make yourself and print at home. "
             "Pick your size and a theme, add stickers, washi tape and templates, "
             "then download a print-ready PDF."),
    "note": "Design and print for free without an account. The paid Pro plan adds more templates and printing options.",
    "short": "Start free without an account or choose Pro for more templates.",
    # Owner rule (2026-11-27, applied site-wide Dec 5, 2026): on this site The Print Drop
    # is always "a tool for making custom planner pages". One phrase, no variants.
    "button": "Make custom planner pages",
    "strip_link": "Make custom planner pages",
    "thumb_alt": "The Print Drop, a tool for making custom planner pages",
}

def print_drop_card(heading="h2"):
    """A plain card pointing visitors to The Print Drop. One link target, no tracking."""
    c = PRINT_DROP_COPY
    return f"""<aside class="card print-drop-card" id="the-print-drop" aria-labelledby="print-drop-h">
  <a class="print-drop-thumb" href="{PRINT_DROP_URL}" rel="noopener" target="_blank" tabindex="-1" aria-hidden="true">
    <img src="{PRINT_DROP_ICON}" alt="{E(c['thumb_alt'])}" width="120" height="120" loading="lazy" decoding="async">
  </a>
  <div class="print-drop-body">
    <p class="eyebrow">{E(c['eyebrow'])}</p>
    <{heading} id="print-drop-h">{E(c['title'])}</{heading}>
    <p>{E(c['body'])}</p>
    <p class="muted small">{E(c['note'])}</p>
    <a class="btn" href="{PRINT_DROP_URL}" rel="noopener" target="_blank">{E(c['button'])}</a>
  </div>
</aside>"""

# Size pages on theprintdrop.com/inserts/ (landing 1.2.9, live Dec 8, 2026). Sizes read off each live page Dec 8, 2026.
PRINT_DROP_INSERTS = PRINT_DROP_URL + "inserts/"
PRINT_DROP_SLIM_WEEKLY = (("85 × 175 mm", PRINT_DROP_INSERTS + "slim-weekly-85"),
                          ("88 × 180 mm", PRINT_DROP_INSERTS + "slim-weekly-88"))

def print_drop_weekly_line():
    """Weeks tracker only: the free slim weekly insert sizes on The Print Drop. Generic sizes, no fit claim."""
    a, b = (f'<a href="{u}" rel="noopener" target="_blank">{E(size)} slim weekly inserts</a>' for size, u in PRINT_DROP_SLIM_WEEKLY)
    return f"Print free {a} or {b}. Measure your planner first."

def print_drop_compact(extra=""):
    """One-line 'Made by us' strip for The Print Drop, placed above the listings. Same one link target as the full card.
    extra: an optional second line (HTML) shown under the first, e.g. print_drop_weekly_line() on the Weeks tracker."""
    c = PRINT_DROP_COPY
    more = f'<span class="print-drop-more">{extra}</span>' if extra else ""
    return f"""<aside class="card print-drop-compact" id="the-print-drop" aria-label="Made by us">
  <a class="print-drop-thumb" href="{PRINT_DROP_URL}" rel="noopener" target="_blank" tabindex="-1" aria-hidden="true">
    <img src="{PRINT_DROP_ICON}" alt="{E(c['thumb_alt'])}" width="56" height="56" loading="lazy" decoding="async">
  </a>
  <p class="print-drop-line"><span class="eyebrow">{E(c['eyebrow'])}</span> <strong>The Print Drop</strong> · <a href="{PRINT_DROP_URL}" rel="noopener" target="_blank">{E(c['strip_link'])}</a> to print at home. {E(c['short'])}{more}</p>
</aside>"""

# Keep the same offer beside Pip as on the home and shop cards.
PRINT_DROP_PIP = "/assets/brand/pip-drop-planner.webp"
PRINT_DROP_TRACKER_COPY = {
    **PRINT_DROP_COPY,
    "thumb_alt": "Pip, The Print Drop mascot, with a planner",
}

def print_drop_tracker_card(heading="h2"):
    """Full Print Drop card for the Hobonichi tracker slot below the listings.
    Same landing-page link as the compact strip. Pip art is the approved mascot file."""
    c = PRINT_DROP_TRACKER_COPY
    return f"""<aside class="card print-drop-card print-drop-pip" id="the-print-drop" aria-labelledby="print-drop-h">
  <a class="print-drop-thumb" href="{PRINT_DROP_URL}" rel="noopener" target="_blank" tabindex="-1" aria-hidden="true">
    <img src="{PRINT_DROP_PIP}" alt="{E(c['thumb_alt'])}" width="120" height="120" loading="lazy" decoding="async">
  </a>
  <div class="print-drop-body">
    <p class="eyebrow">{E(c['eyebrow'])}</p>
    <{heading} id="print-drop-h">{E(c['title'])}</{heading}>
    <p>{E(c['body'])}</p>
    <p class="muted small">{E(c['note'])}</p>
    <a class="btn" href="{PRINT_DROP_URL}" rel="noopener" target="_blank">{E(c['button'])}</a>
  </div>
</aside>"""

# The Bookish Sticker Co: the founder's partner's sticker and printable shop.
# Every phrase in the body and tagline comes from https://bookishstickerco.com/,
# fetched Dec 2, 2026. The family/partner disclosure is required so this is not
# read as a paid or neutral recommendation. Never use the partner's personal name.
BOOKISH_URL = "https://bookishstickerco.com/?utm_source=stationerydropwatch&utm_medium=referral&utm_campaign=crosslink"
BOOKISH_ICON = "/assets/shop/bookish-sticker-co-logo.webp"
BOOKISH_LASTMOD = "2026-12-02"
BOOKISH_COPY = {
    "eyebrow": "From our family",
    "title": "The Bookish Sticker Co",
    "body": ("Bookish stickers and printable reading trackers. "
             "Your favorite stories, stuck with you."),
    "note": "Run by the founder's partner. Not a Stationery Drop Watch shop, and not a paid recommendation.",
    "button": "Visit The Bookish Sticker Co",
    "thumb_alt": "The Bookish Sticker Co lavender and silver open-book logo",
}


def bookish_card():
    """A /shop banner pointing visitors to The Bookish Sticker Co. One referral link, no affiliate params."""
    c = BOOKISH_COPY
    return f"""<aside class="card bookish-card" id="bookish-sticker-co" aria-labelledby="bookish-h">
  <a class="bookish-thumb" href="{E(BOOKISH_URL)}" rel="noopener" target="_blank" tabindex="-1" aria-hidden="true">
    <img src="{BOOKISH_ICON}" alt="{E(c['thumb_alt'])}" width="120" height="120" loading="lazy" decoding="async">
  </a>
  <div class="bookish-body">
    <p class="eyebrow">{E(c['eyebrow'])}</p>
    <h2 id="bookish-h">{E(c['title'])}</h2>
    <p>{E(c['body'])}</p>
    <p class="muted small">{E(c['note'])}</p>
    <a class="btn" href="{E(BOOKISH_URL)}" rel="noopener" target="_blank">{E(c['button'])}</a>
  </div>
</aside>"""


def bookish_footer():
    """One footer line on every shared-footer page. Uses 'From our family' as the
    disclosure so Contact can keep its existing rule of not using the word partner."""
    c = BOOKISH_COPY
    return (f'<p class="muted foot-family">{E(c["eyebrow"])}: '
            f'<a href="{E(BOOKISH_URL)}" rel="noopener" target="_blank">{E(c["title"])}</a>. '
            f"{E('Not a paid recommendation.')}</p>")

HOLIDAY_CARD_ENDS = dt.date(2026, 12, 31)  # last day the Hobonichi tracker shows The Holiday Planner Pages

def site_today():
    """Calendar date for this build, in Eastern Time, the same zone as other site dates."""
    return dt.datetime.now(ET).date()

def shop_item(item_id):
    """A live /shop Etsy item, or None when that listing is not in this build."""
    return next((e for e in etsy_listings() if e.get("id") == item_id), None)

def _require_shop_phrases(item, source, phrases):
    for phrase in phrases:
        if phrase not in source:
            raise SystemExit(f"{item['title']}: made-by-us copy is missing source phrase {phrase!r}")

def made_by_us_markup(item, body, disclaimer):
    """A small, understated card. Plain Etsy link, no price or sale line."""
    url = etsy_listing_url(item)
    if not url:
        return ""
    img = "/" + item["img"].lstrip("/")
    dims = ""
    if item.get("img_w") and item.get("img_h"):
        dims = f' width="{int(item["img_w"])}" height="{int(item["img_h"])}"'
    sheet = " sheet" if item.get("img_class") == "sheet" else ""
    return f"""<aside class="card made-by-us" id="made-by-us-{E(item['id'])}" aria-label="Made by us">
  <a class="made-by-us-thumb shop-img{sheet}" href="{E(url)}" rel="noopener" target="_blank">
    <img src="{E(img)}" alt="{E(item['alt'])}"{dims} sizes="(max-width:600px) 160px, 120px" loading="lazy" decoding="async">
  </a>
  <div class="made-by-us-body">
    <p class="eyebrow">Made by us</p>
    <h2>{E(item['title'])}</h2>
    <p>{E(body)}</p>
    <p class="muted small">{E(disclaimer)}</p>
    <a class="btn" href="{E(url)}" rel="noopener" target="_blank">View on Etsy</a>
  </div>
</aside>"""

def lines_grid_card():
    """Weeks tracker card. Every sentence is stitched from the existing /shop item."""
    item = shop_item("lines-grid")
    if not item:
        return ""
    source = " ".join((item.get("sub") or "", item.get("blurb") or "", *(item.get("details") or [])))
    lead, layouts = "Printable tip-in liners", "13 undated layouts"
    fit = ("Finished cut size is 85 × 175 mm, drawn for a narrow weekly planner whose book is "
           "about 94 × 188 mm, including the Hobonichi Weeks")
    digital = "A digital download for personal use"
    disc = "Not a Hobonichi product, and not affiliated with or endorsed by Hobonichi."
    _require_shop_phrases(item, source, (lead, layouts, fit, digital, disc.rstrip(".")))
    return made_by_us_markup(item, f"{lead} in {layouts}. {fit}. {digital}.", disc)

def holiday_planner_card(today=None):
    """Hobonichi tracker card. Present through Dec 31, 2026; omitted on later builds."""
    if (today if today is not None else site_today()) > HOLIDAY_CARD_ENDS:
        return ""
    item = shop_item("holiday-planner")
    if not item:
        return ""
    source = " ".join((item.get("sub") or "", item.get("blurb") or "", *(item.get("details") or [])))
    lead = "Printable holiday tip-ins"
    sizes = "Narrow Weekly 85 × 175 mm, Pocket A6 95 × 138 mm, and Standard A5 138 × 198 mm"
    pages, digital = "Ten undated pages", "A digital download for personal use"
    disc = "Not a physical planner, and not affiliated with any planner brand."
    _require_shop_phrases(item, source, (lead, sizes, pages, digital, disc.rstrip(".")))
    return made_by_us_markup(item, f"{lead} in three sizes: {sizes}. {pages}. {digital}.", disc)

_BANNED_CLAIMS = ("$5.59", "us$5.59", "launch20", "ai-generated", "artificial intelligence",
                  "made with ai", "created with ai", "generated by ai", "weeks size",
                  "guaranteed to fit", "guaranteed compatibility")

def guard_release(fname, doc):
    """A public build must not claim Soft Days is listed, on sale, or AI-disclosed on the website."""
    low = doc.lower()
    for s in _BANNED_CLAIMS:
        if s in low:
            raise SystemExit(f"{fname}: copy contains {s!r}")
    shown = "Soft Days" in doc
    live = any(e.get("kind") == "insert" and etsy_listing_url(e) for e in SHOP_ETSY)
    preview = shop_preview()
    if shown and not preview and not live:
        raise SystemExit(f"{fname}: Soft Days is rendered but listing_url is empty")
    if fname.endswith("shop/index.html") and (preview or live) and not shown:
        raise SystemExit(f"{fname}: Soft Days card missing from this shop build")
    if not shown or not fname.endswith("shop/index.html"):
        return
    i = doc.find('<li class="shop-card" id="soft-days"')  # the card itself, not the title in the page's JSON-LD
    start = doc.rfind('<li class="shop-card"', 0, i + 1)
    end = doc.find("</div></li>", i)
    card = doc[start:end + len("</div></li>")]
    text = html.unescape(card)
    for needed in ("Not a Hobonichi product", "not affiliated", "personal use", "85 × 175 mm",
                   "16 designs", "See price on Etsy", "actual size (100%)", "25 mm"):
        if needed not in text:
            raise SystemExit(f"{fname}: Soft Days card is missing {needed!r}")
    for banned in ("tested in a hobonichi weeks mega", "traveler", "unverified", "perfect fit",
                   "full-page", "full page", "guaranteed to fit"):
        if banned in text.lower():
            raise SystemExit(f"{fname}: Soft Days card still has an unsupported fit claim {banned!r}")
    if card.count("<li>") < 16:  # detail bullets plus the 16 template names
        raise SystemExit(f"{fname}: Soft Days card is missing template names")
    if live:
        item = next(e for e in SHOP_ETSY if e.get("kind") == "insert")
        url = etsy_listing_url(item)
        if card.count(url) < 2 or "Etsy listing not published yet" in card or "not a live listing" in card:
            raise SystemExit(f"{fname}: published Soft Days card has the wrong listing state")
        if "See price on Etsy" not in card or "<strong>$" in card:
            raise SystemExit(f"{fname}: Soft Days must send people to Etsy for the price, with no fixed price")
        if "Cyber" in card or "% off" in card:
            raise SystemExit(f"{fname}: Soft Days still shows an Etsy sale line")
    else:
        if "etsy.com" in card or "not a live listing" not in card or "Etsy listing not published yet" not in card:
            raise SystemExit(f"{fname}: preview Soft Days card is not gated")

SHOP_TITLE = "2027 Planners, Journals & Printables"  # seo_title adds " · Stationery Drop Watch" (60 characters)
SHOP_DESC = ("Our 2027 A5 dot grid planners, a reading journal and a habit tracker on Amazon; printable PDFs on Etsy; "
             "classroom printables on Teachers Pay Teachers.")

# Sizes and formats, read from each book's own Amazon page on Dec 12, 2026 (Print length, Dimensions, the "Details" lines of the
# description, and the Format swatch). A dash means the page does not say. Shipper / Seller on all nine pages was Amazon.com.
# B0HW2G7T4F (5-Minute Shutdown) was added from its own Amazon page on Dec 14, 2026; that page does not state the interior ink or paper.
# B0HWCRKFQS (The Raised-Bed Garden Planner) was added from its Amazon page on Dec 16, 2026: Paperback, 200 pages,
# 7 x 0.5 x 10 in, cream paper, black and white interior, undated, publication date December 16, 2026. The list price is not printed.
# B0HPBDNS7F: Amazon's Format swatch says Hardcover while its description text says "paperback"; the swatch (and the Dimensions) win.
# (asin, title, edition, binding, trim, pages, interior, dated or undated)
SHOP_SPECS = (
    ("B0HV12KYY5", "Dump First, Sort Later", "", "Paperback", "5.83 x 8.27 in (A5)", "194", "Black and white, cream paper", "Undated"),
    ("B0HW2G7T4F", "5-Minute Shutdown", "", "Paperback", "5.83 x 8.27 in (A5)", "128", "\u2014", "Undated, 120 nights"),
    ("B0HQ5X3C7D", "Reading Journal", "", "Paperback", "7 x 10 in", "152", "White paper", "Undated"),
    ("B0HWCRKFQS", "The Raised-Bed Garden Planner", "", "Paperback", "7 x 10 in", "200", "Black and white, cream paper", "Undated, write-in dates"),
    ("B0HQW8273V", "Level Up! My 2027 Planner", "", "Paperback", "8.5 x 11 in", "168", "Full color", "Dated Jan to Dec 2027, Monday start"),
    ("B0HRTTCH4D", "2027 Planner for Men", "A5 edition", "Paperback", "5.83 x 8.27 in (A5)", "174", "Color", "Dated Jan 1 to Dec 31, 2027, Monday start"),
    ("B0HP9PXSR1", "2027 Planner for Men", "8.5x11 edition", "Paperback", "8.5 x 11 in", "172", "Black and gray ink on white paper", "Dated weekly pages, Dec 27, 2026 to Jan 1, 2028, Sunday start"),
    ("B0HSTYDQ8K", "Habit & Mood Tracker Journal", "A5 edition", "Paperback", "5.83 x 8.27 in (A5)", "168", "Black and white, white paper", "Undated, 12 months"),
    ("B0HQ5TLDK3", "Habit & Mood Tracker Journal", "6x9 edition", "Paperback", "6 x 9 in", "166", "\u2014", "Undated, 12 months"),
    ("B0HRTLMZ1M", "2027 Planner, Blush", "A5 edition", "Paperback", "5.83 x 8.27 in (A5)", "174", "Color", "Dated Jan 1 to Dec 31, 2027, Monday start"),
    ("B0HPBDNS7F", "2027 Planner, Blush", "8.5x11 edition", "Hardcover", "8.5 x 11 in", "172", "Black and white", "Dated Jan 1 to Dec 31, 2027, Sunday start"),
)

# Visible FAQ and FAQPage data come from this one list, so the two always match word for word.
SHOP_FAQ = (
    ("Where can I buy Stationery Drop Watch planners and journals?",
     "Our printed planners and journals are sold and shipped by Amazon. Our printable planner PDFs and tip-ins are on Etsy, and our "
     "classroom printables are on Teachers Pay Teachers. We sell only our own planners, journals and printables. We don't resell "
     "Hobonichi or any other brand's products. Each card on this page links to the product's own page, where you can see the current price."),
    ("Are the journals dot grid?",
     "Some are. In the A5 editions of the 2027 Planner, Blush and the 2027 Planner for Men, every week has dot grid space for each day. "
     "Dump First, Sort Later has open 5 mm dot grid dump pages on cream paper, and 5-Minute Shutdown has an Open Notes dot grid page. The A5 Habit & Mood Tracker Journal has 3 dot grid notes "
     "pages and 1 lined notes page, and the 8.5x11 editions of the two 2027 planners have dot grid notes pages at the back. The Reading "
     "Journal and Level Up! My 2027 Planner don't list dot grid pages on their Amazon pages."),
    ("What sizes are available?",
     "A5 (5.83 x 8.27 in): the 2027 Planner, Blush, the 2027 Planner for Men, the Habit & Mood Tracker Journal, Dump First, Sort Later and 5-Minute Shutdown. "
     "8.5 x 11 in: Level Up! My 2027 Planner, plus the Sunday-start editions of the 2027 Planner, Blush (hardcover) and the 2027 Planner "
     "for Men (paperback). 6 x 9 in: the Habit & Mood Tracker Journal. 7 x 10 in: the Reading Journal and The Raised-Bed Garden Planner. Every printed book is a paperback "
     "except the 8.5x11 edition of the 2027 Planner, Blush, which is a hardcover."),
    ("How do Etsy printables work?",
     "Our Etsy printables are instant-download PDFs. After you buy, you download the files from Etsy and print them at home or at a print "
     "shop. They are digital downloads for personal use, and nothing is shipped."),
    ("What is The Print Drop?",
     "The Print Drop is our tool for making custom planner pages. " + PRINT_DROP_COPY["note"]),
)

def shop_specs_html():
    rows = ""
    for asin, title, edition, binding, trim, pages, interior, dating in SHOP_SPECS:
        link = (f'<a href="{E(own_amazon_link("https://www.amazon.com/dp/" + asin))}" data-own-product rel="noopener" target="_blank">'
                f'Amazon</a>')
        sub = f'<span class="sub">{E(edition)}</span>' if edition else ""
        rows += (f'<tr><th scope="row">{E(title)}{sub}</th>'
                 f'<td data-label="Binding">{E(binding)}</td><td data-label="Trim size">{E(trim)}</td>'
                 f'<td data-label="Pages">{E(pages)}</td><td data-label="Interior">{E(interior)}</td>'
                 f'<td data-label="Dated or undated">{E(dating)}</td><td data-label="Where to buy">{link}</td></tr>\n')
    # Folded, closed by default (owner, Dec 16, 2026, 11:51 PM ET), with the heading as the toggle (guide-fold style).
    return ('<details class="guide-fold shop-specs-fold"><summary><h2 id="sizes-and-formats">Sizes and formats</h2></summary>\n'
            '<div class="guide-fold-body">\n'
            '<p class="muted">Every printed book on this page, with its other editions. Details are read from each book\'s Amazon page. '
            'A dash means that page does not say.</p>\n'
            '<div class="table-wrap"><table class="tp-table">\n'
            '<thead><tr><th scope="col">Book</th><th scope="col">Binding</th><th scope="col">Trim size</th><th scope="col">Pages</th>'
            '<th scope="col">Interior</th><th scope="col">Dated or undated</th><th scope="col">Where to buy</th></tr></thead>\n'
            f'<tbody>\n{rows}</tbody></table></div>\n</div></details>')

def shop_faq_parts():
    html_ = ('<section class="card faq" id="shop-faq"><h2>Questions about our planners and journals</h2>'
             + "".join(f'<details class="faq-item"><summary>{E(q)}</summary><p>{E(a)}</p></details>' for q, a in SHOP_FAQ)
             + "</section>")
    ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in SHOP_FAQ]}
    return html_, ld

def _abs_img(path):
    return BASE + path.split("?")[0].lstrip("/")

def shop_book_ld(asin, url):
    """Book markup for one printed book. Facts come from SHOP_SPECS (read from the Amazon page). No price or offers."""
    spec = next((row for row in SHOP_SPECS if row[0] == asin), None)
    if not spec:
        return None
    _asin, title, edition, binding, _trim, pages, _interior, _dating = spec
    book = {"@type": "Book", "name": f"{title} ({edition})" if edition else title,
            "author": {"@type": "Organization", "name": "Stationery Drop Watch", "url": BASE}, "url": url}
    fmt = {"Paperback": "https://schema.org/Paperback", "Hardcover": "https://schema.org/Hardcover"}.get(binding)
    if fmt:
        book["bookFormat"] = fmt
    if str(pages).isdigit():
        book["numberOfPages"] = int(pages)
    return book

def shop_itemlist_ld(books):
    """ItemList of what /shop lists: the Amazon books, the Etsy printables, The Print Drop and the Teachers Pay Teachers store.
    Printed books are schema.org Book entries with no price or offers (nothing here keeps a price current)."""
    elements = []
    for a in SHOP_ORDER:
        url = own_amazon_canonical(books[a]["url"])
        el = {"@type": "ListItem", "name": SHOP_LABELS[a], "url": url, "image": _abs_img(books[a]["cover"])}
        book = shop_book_ld(a, url)
        if book:
            el["item"] = book
        elements.append(el)
    for e in etsy_listings():
        elements.append({"@type": "ListItem", "name": e["title"], "url": etsy_listing_url(e), "image": _abs_img(e["img"])})
    elements.append({"@type": "ListItem", "name": "The Print Drop", "url": PRINT_DROP_URL, "image": _abs_img(PRINT_DROP_ICON)})
    elements.append({"@type": "ListItem", "name": "Stationery Drop Watch on Teachers Pay Teachers", "url": TPT_STORE,
                     "image": _abs_img(SHOP_TPT[0]["tiles"][0]["src"])})
    for i, el in enumerate(elements):
        el["position"] = i + 1
    return {"@context": "https://schema.org", "@type": "ItemList", "name": "Stationery Drop Watch planners, journals and printables",
            "numberOfItems": len(elements), "itemListElement": elements}

def llms_updated():
    """Newest lastmod in the sitemap: the day any page last changed (America/Detroit dates, as the sitemap)."""
    return max(re.findall(r"<lastmod>(\d{4}-\d{2}-\d{2})", build_sitemap()))

# Live Hobonichi pages for answer engines, listed under the Hobonichi tracker line (Dec 15, 2026).
LLMS_HOBO_DESIGN_PAGES = (
    ("hobonichi-weeks-2027", "midnight-blue"),
    ("hobonichi-weeks-2027", "canaria-yellow"),
    ("hobonichi-weeks-2027", "v-and-a"),
    ("hobonichi-weeks-mega-2027", "poppy-red"),
    ("hobonichi-weeks-mega-2027", "midnight-blue"),
    ("hobonichi-weeks-2027", "white-cat-wallpaper"),
    ("hobonichi-weeks-2027", "moomin-at-the-table"),
)
LLMS_HOBO_HUBS = (
    ("hobonichi-weeks-2027", "Hobonichi Weeks 2027", "live stock for each tracked Weeks design."),
    ("hobonichi-weeks-mega-2027", "Hobonichi Weeks Mega 2027", "live stock for each tracked Weeks Mega design."),
    ("hobonichi-techo-2027-original-a6", "Hobonichi Techo 2027 Original A6", "live stock for the English and Japanese Original books."),
    ("hobonichi-techo-2027-cousin-a5", "Hobonichi Techo 2027 Cousin A5", "live stock for the English Cousin and the Japanese Cousin Avec."),
    ("hobonichi-techo-2027-covers", "Hobonichi Techo 2027 covers", "live stock for the tracked A6 and A5 covers."),
)
# Dec 16 indexing batch. Link text uses the design name on the page, including the designer when the search title drops it.
LLMS_HOBO_BATCH = (
    ("hobonichi-weeks-2027", "moomin-a-day-in-the-life-of-snufkin"),
    ("hobonichi-weeks-mega-2027", "candy-dream"),
    ("hobonichi-weeks-2027", "once-in-spring"),
    ("hobonichi-weeks-2027", "meteor-shower-in-the-light-blue-forest"),
    ("hobonichi-weeks-2027", "leather-forest-green"),
)

def llms_design_line(d, name):
    fmt = "Weeks Mega" if d["parent"] == "hobonichi-weeks-mega-2027" else "Weeks"
    return (f"- [Hobonichi {fmt} 2027 {name}]({url_for(design_fname(d))}): "
            f"live stock for the {name} {fmt} design.")

def llms_hobonichi_lines():
    """HON, Planner A6, the format hubs, and every indexable Hobonichi product page. No prices."""
    lines = [
        f"- [HON restock tracker]({url_for('hobonichi-techo-2027-hon/')}): live stock for each tracked A5 and A6 HON book.",
        f"- [Planner (A6) restock tracker]({url_for('hobonichi-techo-2027-planner-a6/')}): live stock for the English Planner Book.",
    ]
    for slug, label, blurb in LLMS_HOBO_HUBS:
        lines.append(f"- [{label}]({url_for(slug + '/')}): {blurb}")
    by_key = {(d["parent"], d["slug"]): d for d in DESIGNS}
    listed = set()
    for parent, slug in LLMS_HOBO_DESIGN_PAGES:
        d = by_key[(parent, slug)]
        lines.append(llms_design_line(d, design_search_name(d)))
        listed.add((parent, slug))
    for parent, slug in LLMS_HOBO_BATCH:
        d = by_key[(parent, slug)]
        shown = d["name"]
        designer = d.get("designer") or ""
        if designer and designer not in shown:
            shown = f"{designer}: {shown}"
        lines.append(llms_design_line(d, shown))
        listed.add((parent, slug))
    for d in DESIGNS:
        if design_is_link_only(d) or not str(d["parent"]).startswith("hobonichi-"):
            continue
        key = (d["parent"], d["slug"])
        if key in listed:
            continue
        if d["parent"] in ("hobonichi-weeks-2027", "hobonichi-weeks-mega-2027"):
            shown = d["name"]
            designer = d.get("designer") or ""
            if designer and designer not in shown:
                shown = f"{designer}: {shown}"
            lines.append(llms_design_line(d, shown))
        else:
            lines.append(f"- [{d['full']}]({url_for(design_fname(d))}): live stock for {d['name']}.")
        listed.add(key)
    return lines

def llms_dotgrid_product_lines():
    """Indexable dot grid product pages, skipping link-only Notebook Therapy designs."""
    lines = [f"- [Archer and Olive dot grid journals]({url_for(AO_SLUG + '/')}): live stock for Archer and Olive notebooks and refills."]
    for d in DESIGNS:
        if d["parent"] != DOTGRID_SLUG or design_is_link_only(d):
            continue
        label = "Leuchtturm1917 Edition 2" if d["slug"] == "leuchtturm1917-edition-2" else d["name"]
        lines.append(f"- [{label}]({url_for(design_fname(d))}): live stock for the {label} dot grid journal.")
    return lines

def build_llms_txt(updated=None):
    """llms.txt: a plain-text summary for AI tools. No prices on purpose; the marketplace pages hold the current price."""
    updated = updated or llms_updated()
    books = {b["id"]: b for b in json.loads((ROOT / "content/editor_picks.json").read_text())["books"]}
    L = ["# Stationery Drop Watch", "",
         f"> Stationery Drop Watch is a free restock tracker. It checks {N_STORES} shops {CHECK_FREQ} for Hobonichi Techo 2027, dot grid "
         "journals, everyday notebooks (Leuchtturm1917, Rhodia, Archer and Olive, Hobonichi, Stalogy, Mnemosyne, Tomoe River, Sterling Ink, Aura Estelle, Wonderland 222, Yu-Sari, Iroful and LIFE), Field Notes memo books, indie Tomoe River planners and limited-edition fountain pen inks. Separately, we sell only our own planners, journals and printables. We don't "
         "resell Hobonichi or any other brand's products.", "",
         "This file lists no prices on purpose. Prices and availability change, so follow a product link to see the current price.", "",
         f"Last updated: {updated}", "",
         "## How to cite our stock data", "",
         "Stationery Drop Watch is an independent restock tracker. We check authorized retailers "
         f"{CHECK_FREQ} and report only what each shop's public product data said at the last check. "
         "We don't resell the brands we track. We do sell our own planners, journals and printables. "
         "Use the relevant tracker page for current availability. "
         "Cite Stationery Drop Watch, the tracker URL, the exact variant, shop and observation time. "
         "A scan completion or restock event time can differ from the listing's own check time. "
         "Keep preorders separate from in-stock listings. Failed, paused and removed listings have no verified stock status. "
         "Confirm availability on the shop's own page before buying.", "",
         "## Restock trackers (live stock, checked " + CHECK_FREQ + ")", "",
         f"- [Home]({BASE}): restock tracker for Hobonichi Techo 2027, dot grid journals, everyday notebooks, Field Notes, indie Tomoe River planners and limited-edition inks.",
          f"- [Hobonichi tracker]({url_for(HOBO_TRACKER)}): Hobonichi Techo 2027 planners and covers.",
          *llms_hobonichi_lines(),
          f"- [Dot grid journals]({url_for(DOTGRID_SLUG + '/')}): flagship dot grid notebooks, size by size and color by color.",
          *llms_dotgrid_product_lines(),
          *([f"- [Everyday notebooks]({url_for(EVERYDAY_SLUG + '/')}): Leuchtturm1917, Rhodia, Archer and Olive, Hobonichi, Stalogy, Mnemosyne, Tomoe River, Sterling Ink, Aura Estelle, Wonderland 222, Yu-Sari, Iroful and LIFE notebooks with ruled, squared, lined, graph and blank pages, plus Leuchtturm1917 2027 daily and weekly planners."] if "everyday" in LIVE else []),
          *([f"- [{name} everyday notebooks]({url_for(EVERYDAY_SLUG + '/' + slug + '/')}): live stock for {name} listings on the everyday notebooks tracker."
             for bid, slug, name in EVERYDAY_BRAND_PAGES
             if any(dotgrid_brand_of(l.get("canonical") or "") == bid for l in group_listings(next(g for g in GROUPS if g["slug"] == EVERYDAY_SLUG)))]
            if "everyday" in LIVE else []),
          *([f"- [Field Notes]({url_for(FIELDNOTES_SLUG + '/')}): Field Notes Quarterly and limited editions, special series and core memo books, pack by pack."] if "fieldnotes" in LIVE else []),
          *([f"- [Indie Tomoe River planners]({url_for(TOMOE_SLUG + '/')}): 2027 planners from Sterling Ink, TAKE A NOTE, Aura Estelle and Wonderland 222."] if "tomoe" in LIVE else []),
          *([f"- [Limited-edition inks]({url_for(INK_SLUG + '/')}): limited, seasonal and shop-exclusive fountain pen inks from {ink_brand_names()}, at each brand's own dealers"
             + (f", including {next(s['name'] for s in stores['stores'] if s['id']=='hunterpaper')}" if any(s['id']=='hunterpaper' for s in stores['stores']) else "")
             + "."] if INK_LIVE else []),
          *([f"- [{name} limited-edition inks]({url_for(INK_SLUG + '/' + slug + '/')}): live stock for tracked {name} limited-edition fountain pen inks."
             for bid, slug, name in INK_BRAND_PAGES if any(r["brand"] == bid for r in INK_ROWS)] if INK_LIVE else [])
         ]
    if LAMY_LIVE:
        L += ["", "## Release calendars", "",
              f"- [Lamy special and limited edition release calendar]({url_for(LAMY_SLUG + '/')}): Lamy special and limited edition pens, when each was first listed, and the authorized shops that sell them. This page is not a stock tracker."]
    L += ["", "## Guides", ""]
    for h, t in GUIDES:
        L.append(f"- [{t}]({url_for(h)}): {guide_blurb(h)}")
    L += ["", "## Our planners, journals and printables", "",
         f"- [Shop]({url_for('shop/')}): every planner, journal and printable we make, with sizes and formats, and a short FAQ.",
         f"- [Teachers Pay Teachers resources]({url_for(TPT_PAGE_PATH)}): all {len(TPT_PRODUCTS)} classroom printables in our Teachers Pay Teachers store.",
         *[f"- [{b['h1']}]({url_for(b['path'])}): {b['desc']}" for b in BOOK_PAGES],
         f"- [The Print Drop]({PRINT_DROP_URL}) is our tool for making custom planner pages. {PRINT_DROP_COPY['short']}", "",
         "## Printed books on Amazon (sold and shipped by Amazon)", "",
         AMAZON_ASSOCIATE_DISCLOSURE, ""]
    for asin, title, edition, binding, trim, pages, interior, dating in SHOP_SPECS:
        name = f"{title} ({edition})" if edition else title
        inner = f" Interior: {interior}." if interior != "\u2014" else ""
        L.append(f"- [{name}]({own_amazon_link('https://www.amazon.com/dp/' + asin)}): {binding}, {trim}, {pages} pages.{inner} {dating}.")
    L += ["", "## Printable PDFs on Etsy (instant download, personal use)", ""]
    for e in etsy_listings():
        first = re.split(r"(?<=[.!?])\s", e["blurb"].strip())[0]
        L.append(f"- [{e['title']}]({etsy_listing_url(e)}): Printable PDF. {first}")
    L += ["", "## Classroom printables on Teachers Pay Teachers", ""]
    for c in SHOP_TPT:
        L.append(f"- [{c['title']} on Teachers Pay Teachers]({c['url']}): {c['blurb']}")
    L.append(f"- [All {len(TPT_PRODUCTS)} Teachers Pay Teachers resources, listed on our site]({url_for(TPT_PAGE_PATH)})")
    L += ["", "## About the site", "",
          f"- [Guides index]({url_for('guides/')}): short guides for choosing and finding stationery that sells out.",
          f"- [Monthly Restock Report]({url_for(REPORTS_SLUG + '/')}): monthly restock speed and availability from the public tracker log.",
          f"- [November 2026 Restock Report]({url_for(REPORT_NOV_SLUG + '/')}): Issue #1. 110 restocks began. Of the 94 cycles that ended, 35% closed within 1 hour. Median time in stock was 2.75 h.",
          f"- [Follow us]({url_for('follow/')}): restock alerts and planner news.",
          f"- [Sold out everywhere]({url_for(SOLDOUT_SLUG + '/')}): items no shop we track has in stock or on preorder, each linked to its restock page.",
          f"- [About]({url_for('about/')})",
          f"- [FAQ]({url_for('index.html#good-to-know')}): how the tracker works.",
          f"- [Contact]({url_for('contact/')}): questions, corrections, or a shop we should track.",
          f"- [Privacy]({url_for('privacy/')}): email signups and page-view stats.",
          f"- [For shops and brands]({url_for(FOR_SHOPS_SLUG + '/')}): how our checker treats a shop, including link-only listing and removal.",
          f"- [Transparency]({url_for('transparency/')}): removal requests, and how shop tables are ordered.",
          f"- [Terms]({url_for('terms/')}): the tracker and its data are for personal shopping only.", ""]
    return "\n".join(L)

def build_shop():
    fname = "shop/"
    books = {b["id"]: b for b in json.loads((ROOT / "content/editor_picks.json").read_text())["books"]}
    labels = SHOP_LABELS
    for item in SHOP_ETSY:
        if not (ROOT / "site" / item["img"]).is_file():
            raise SystemExit(f"missing shop asset {item['img']}")
        if item.get("id") == "soft-days" and len(item.get("templates") or []) != 16:
            raise SystemExit(f"{item['title']} must list 16 templates")
    for item in SHOP_TPT:
        if not _TPT_STORE.match(item["url"]):
            raise SystemExit(f"{item['title']}: store URL must be a plain teacherspayteachers.com/store link")
        if len(item.get("tiles") or []) != 4:
            raise SystemExit(f"{item['title']}: a collection card has four covers")
        for tile in item["tiles"]:
            if not _TPT_LISTING.match(tile["url"]):
                raise SystemExit(f"{item['title']}: cover URL must be a plain product link")
            for key in ("src", "src300"):
                if not (SITE / tile[key].lstrip("/")).is_file():
                    raise SystemExit(f"missing shop asset {tile[key]}")
    def srcset(img):  # Etsy mockups ship 600w + 1200w copies; Amazon covers use their single file
        if img.startswith("assets/shop/") and img.endswith("-planner.jpg"):
            b = img[:-4]
            return f' srcset="/{E(b)}-600.jpg 600w, /{E(b)}-1200.jpg 1200w"'
        if img == "assets/shop/soft-days-narrow-inserts-900.webp":
            return (' srcset="/assets/shop/soft-days-narrow-inserts-900.webp 900w, '
                    '/assets/shop/soft-days-narrow-inserts-1800.webp 1800w"')
        return ""
    def card(img, alt, title, sub, blurb, details, href, btn, own, price, inside=None, *,
             img_class="", dims=None, note="", templates=None, templates_label="Templates", card_id="",
             also=None, companion=None, thumbs=None, sizes="", collapse_details=False, page_link=""):
        dl = "".join(f"<li>{E(d)}</li>" for d in details)
        attr = ' data-own-product' if own else ''
        ins = ""
        if inside:
            if inside in SHOP_SAMPLES:
                sample = SHOP_SAMPLES[inside]
                grid = "inside-grid" + sample["class"]
                figs = "".join(
                    f'<figure><a class="inside-zoom" href="{E(s["src"])}" target="_blank" rel="noopener">'
                    f'<img src="{E(s["src"])}" alt="{E(s["alt"])}" width="{s["w"]}" height="{s["h"]}" sizes="{inside_sizes(grid, n)}" loading="lazy" decoding="async"></a>'
                    f'<figcaption>{E(s["caption"])} <a href="{E(s["src"])}" target="_blank" rel="noopener">Larger view</a></figcaption></figure>'
                    for n, s in enumerate(sample["items"]))
                lead = f'<p class="muted small">{E(sample["note"])}</p>' if sample.get("note") else ""
            else:
                # Amazon ASIN interiors are two landscape page images and stack in one column,
                # whether or not a list price is on the card. Etsy womens/mens keys stay 2-up.
                grid = "inside-grid" + (" spreads" if inside.startswith("B0") else "")
                ver = f"?v={SHOP_INSIDE_VERSION[inside]}" if inside in SHOP_INSIDE_VERSION else ""
                figs = "".join(
                    '<figure>' + inside_zoom(
                        f"/assets/shop/inside/{inside}-{f}.jpg{ver}",
                        f'<img src="/assets/shop/inside/{inside}-{f}.jpg{ver}" alt="{E(title)}: {E(cap)}" width="{_inside_dim(inside, f)[0]}" height="{_inside_dim(inside, f)[1]}" sizes="{inside_sizes(grid, n)}" loading="lazy" decoding="async">'
                    ) + f'<figcaption>{E(cap)}</figcaption></figure>'
                    for n, (f, cap) in enumerate(SHOP_INSIDE[inside]))
                lead = ""
            ins = f'<details class="shop-inside"><summary>See inside</summary>{lead}<div class="{grid}">{figs}</div></details>'
        if templates:
            lis = "".join(f"<li>{E(t)}</li>" for t in templates)
            ins += f'<details class="shop-inside"><summary>{E(templates_label)}</summary><ul class="small">{lis}</ul></details>'
        if img_class:
            cls = "shop-img " + img_class
        elif own:
            cls = "shop-img"
        else:
            cls = "shop-img photo"
        if not dims and img:
            dims = _local_img_dim(img)
        dim = f' width="{int(dims[0])}" height="{int(dims[1])}"' if dims else ""
        img_sizes = sizes or "(max-width:600px) 240px, 150px"
        image = f'<img src="{E(img)}"{srcset(img)}{dim} sizes="{E(img_sizes)}" alt="{E(alt)}" loading="lazy" decoding="async">'
        if href:
            media = f'<a class="{cls}" href="{E(href)}"{attr} rel="noopener" target="_blank">{image}</a>'
            action = f'<a class="btn" href="{E(href)}"{attr} rel="noopener" target="_blank">{E(btn)}</a>'
        else:
            media = f'<div class="{cls}">{image}</div>'
            action = f'<p class="btn is-disabled" role="note">{E(btn)}</p>'
        note_html = f'<p class="release-gate">{E(note)}</p>' if note else ""
        also_html = ""
        if also:
            also_html = (
                f'<p class="muted small">{E(also["before"])}'
                f'<a href="{E(own_amazon_link(also["url"]))}" data-own-product rel="noopener" target="_blank">'
                f'{E(also["link_text"])}</a></p>'
            )
        if companion:
            also_html += (
                f'<p class="muted small shop-companion"><a href="{E(companion["url"])}" rel="noopener" target="_blank">'
                f'{E(companion["link_text"])}</a>{E(companion["after"])}</p>'
            )
        idattr = f' id="{E(card_id)}"' if card_id else ""
        sub_html = f'<p class="muted small">{E(sub)}</p>' if sub else ""
        list_html = f'<ul class="small">{dl}</ul>' if details else ""
        if list_html and collapse_details:
            list_html = f'<details class="shop-inside"><summary>Details</summary>{list_html}</details>'

        thumb_html = ""
        if thumbs:
            links = "".join(
                f'<a href="{E(t["url"])}" rel="noopener" target="_blank">'
                f'<img src="{E(t["src"])}" srcset="{E(t["src300"])} 300w, {E(t["src"])} 600w" '
                f'sizes="{COLLECTION_TILE_SIZES}" '
                f'alt="{E(t["alt"])}" width="{t["w"]}" height="{t["h"]}" loading="lazy" decoding="async"></a>'
                for t in thumbs)
            thumb_html = f'<div class="collection-grid">{links}</div>'
        # A collection has no separate cover. The product grid leads the card.
        if not img and thumb_html:
            media = thumb_html
            thumb_html = ""
        more = f' <a class="btn-ghost" href="{E(page_link)}">About this journal</a>' if page_link else ""
        return f"""<li class="shop-card"{idattr}>
  {media}
  <div class="shop-body">{note_html}<h3>{E(title)}</h3>{sub_html}{price}<p>{E(blurb)}</p>{also_html}{list_html}
  {ins}{thumb_html}{action}{more}</div></li>"""
    def amz_price(a):
        lp = AMAZON_LIST_PRICES.get(a)
        if not lp:
            return '<p class="shop-price"><span class="muted">See price on Amazon</span></p>'
        return f'<p class="shop-price"><strong>{E(lp)}</strong> <span class="muted small">List price, check current price on Amazon</span></p>'
    amz = "".join(card(books[a]["cover"], books[a]["cover_alt"], labels[a], books[a]["format"] + " · on Amazon",
                       books[a].get("blurb", ""), books[a].get("details", []), own_amazon_link(books[a]["url"]), "View on Amazon", True,
                       amz_price(a), a if a in SHOP_INSIDE or a in SHOP_SAMPLES else None,
                       dims=(books[a]["cover_w"], books[a]["cover_h"]) if books[a].get("cover_w") and books[a].get("cover_h") else None,
                       also=SHOP_ALSO.get(a), companion=SHOP_COMPANION.get(a), collapse_details=True,
                       page_link=book_page_path(a))
                  for a in SHOP_ORDER)
    def etsy_price_html(item):
        return '<p class="shop-price"><span class="muted">See price on Etsy</span></p>'
    def etsy_card(item):
        url = etsy_listing_url(item)
        sub = item.get("sub", "Printable PDF · instant download from Etsy")
        note = ""
        btn = "View on Etsy"
        if not url:
            sub = item.get("sub_unpublished", sub)
            btn = "Etsy listing not published yet"
            note = "Preview only, not a live listing. No public Etsy URL is set, so this card is left out of the public site."
        return card(item["img"], item["alt"], item["title"], sub, item["blurb"],
                    item.get("details", ["US Letter 8.5 x 11 in", "172 pages"]), url, btn, False, etsy_price_html(item),
                    item.get("inside"), img_class=item.get("img_class", ""),
                    dims=(item["img_w"], item["img_h"]) if item.get("img_w") and item.get("img_h") else None,
                    note=note, templates=item.get("templates"), templates_label=item.get("templates_label", "Templates"),
                    card_id=item.get("id", ""), collapse_details=True)
    def tpt_card(item):
        return card("", "", item["title"], "", item["blurb"],
                    [], item["url"], "See the collection on TpT", False, "",
                    card_id=item.get("id", ""), thumbs=item.get("tiles"))
    etsy = "".join(etsy_card(e) for e in etsy_listings())
    tpt = "".join(tpt_card(e) for e in SHOP_TPT)
    if shop_inserts_public():
        lede = ("Planners, journals, and printable pages we make. Printed books are on Amazon. "
                "Printable PDFs and tip-ins are on Etsy. Classroom printables are on Teachers Pay Teachers.")
        etsy_intro = '<p class="muted">Printable planner PDFs, and undated paper tip-ins you print and cut yourself.</p>'
    else:
        lede = ("Planners and journals we make. Printed books are on Amazon, printable PDFs are on Etsy, "
                "and classroom printables are on Teachers Pay Teachers.")
        etsy_intro = ""
    title, desc = SHOP_TITLE, SHOP_DESC
    amz_intro = ('<p class="muted">Sold and shipped by Amazon. Each card links to the book\'s own Amazon page, '
                 'where you can see the current price.</p>\n'
                 + amazon_associate_note())
    tpt_intro = "Printable classroom resources from our Teachers Pay Teachers store."
    faq_html, faq_ld = shop_faq_parts()
    body = f"""
<article class="prose shop shop-wide">
{crumbs((fname, "Shop"))}
{eyebrow("Shop", "made by Stationery Drop Watch")}
<h1>{SHOP_NAME}</h1>
<p class="lede">{E(lede)}</p>
<nav class="shop-formats" aria-label="Shop by format">
  <a href="#printed-books">Printed books</a>
  <a href="#printable-pdfs">Printable PDFs</a>
  <a href="#classroom-printables">Classroom printables</a>
</nav>
{print_drop_card()}
<h2 id="printed-books">Printed planners and journals on Amazon</h2>
{amz_intro}
<ul class="shop-list">{amz}</ul>
{shop_specs_html()}
{bookish_card()}
<h2 id="printable-pdfs">Printable PDFs on Etsy</h2>
{etsy_intro}<ul class="shop-list">{etsy}</ul>
<h2 id="classroom-printables">Classroom printables on Teachers Pay Teachers</h2>
<p class="muted">{E(tpt_intro)}</p>
<ul class="shop-list">{tpt}</ul>
<p class="tpt-all"><a href="{TPT_PAGE_PATH}">See all our Teachers Pay Teachers resources</a></p>
{faq_html}
{signup("shop")}
</article>"""
    return fname, page(fname, title, desc, body, ld=(crumbs_ld((fname, "Shop")), shop_itemlist_ld(books), faq_ld))

# Single-color marks. Paths are the Simple Icons glyphs (CC0). The circle stays the
# existing cream, and the mark uses the rust already set on .follow-ico.
SOCIAL_GLYPHS = {
    "X": "M14.234 10.162 22.977 0h-2.072l-7.591 8.824L7.251 0H.258l9.168 13.343L.258 24H2.33l8.016-9.318L16.749 24h6.993zm-2.837 3.299-.929-1.329L3.076 1.56h3.182l5.965 8.532.929 1.329 7.754 11.09h-3.182z",
    "Instagram": "M7.0301.084c-1.2768.0602-2.1487.264-2.911.5634-.7888.3075-1.4575.72-2.1228 1.3877-.6652.6677-1.075 1.3368-1.3802 2.127-.2954.7638-.4956 1.6365-.552 2.914-.0564 1.2775-.0689 1.6882-.0626 4.947.0062 3.2586.0206 3.6671.0825 4.9473.061 1.2765.264 2.1482.5635 2.9107.308.7889.72 1.4573 1.388 2.1228.6679.6655 1.3365 1.0743 2.1285 1.38.7632.295 1.6361.4961 2.9134.552 1.2773.056 1.6884.069 4.9462.0627 3.2578-.0062 3.668-.0207 4.9478-.0814 1.28-.0607 2.147-.2652 2.9098-.5633.7889-.3086 1.4578-.72 2.1228-1.3881.665-.6682 1.0745-1.3378 1.3795-2.1284.2957-.7632.4966-1.636.552-2.9124.056-1.2809.0692-1.6898.063-4.948-.0063-3.2583-.021-3.6668-.0817-4.9465-.0607-1.2797-.264-2.1487-.5633-2.9117-.3084-.7889-.72-1.4568-1.3876-2.1228C21.2982 1.33 20.628.9208 19.8378.6165 19.074.321 18.2017.1197 16.9244.0645 15.6471.0093 15.236-.005 11.977.0014 8.718.0076 8.31.0215 7.0301.0839m.1402 21.6932c-1.17-.0509-1.8053-.2453-2.2287-.408-.5606-.216-.96-.4771-1.3819-.895-.422-.4178-.6811-.8186-.9-1.378-.1644-.4234-.3624-1.058-.4171-2.228-.0595-1.2645-.072-1.6442-.079-4.848-.007-3.2037.0053-3.583.0607-4.848.05-1.169.2456-1.805.408-2.2282.216-.5613.4762-.96.895-1.3816.4188-.4217.8184-.6814 1.3783-.9003.423-.1651 1.0575-.3614 2.227-.4171 1.2655-.06 1.6447-.072 4.848-.079 3.2033-.007 3.5835.005 4.8495.0608 1.169.0508 1.8053.2445 2.228.408.5608.216.96.4754 1.3816.895.4217.4194.6816.8176.9005 1.3787.1653.4217.3617 1.056.4169 2.2263.0602 1.2655.0739 1.645.0796 4.848.0058 3.203-.0055 3.5834-.061 4.848-.051 1.17-.245 1.8055-.408 2.2294-.216.5604-.4763.96-.8954 1.3814-.419.4215-.8181.6811-1.3783.9-.4224.1649-1.0577.3617-2.2262.4174-1.2656.0595-1.6448.072-4.8493.079-3.2045.007-3.5825-.006-4.848-.0608M16.953 5.5864A1.44 1.44 0 1 0 18.39 4.144a1.44 1.44 0 0 0-1.437 1.4424M5.8385 12.012c.0067 3.4032 2.7706 6.1557 6.173 6.1493 3.4026-.0065 6.157-2.7701 6.1506-6.1733-.0065-3.4032-2.771-6.1565-6.174-6.1498-3.403.0067-6.156 2.771-6.1496 6.1738M8 12.0077a4 4 0 1 1 4.008 3.9921A3.9996 3.9996 0 0 1 8 12.0077",
    "Threads": "M18.263 11.097c-.03-3.486-1.92-5.586-5.111-5.586-2.13 0-3.922.963-4.863 2.499l2.062 1.438c.535-.84 1.272-1.543 2.628-1.543 1.528 0 2.318.85 2.544 2.431a15 15 0 0 0-2.236-.173c-4.125 0-6.068 1.867-6.068 4.336s1.943 3.99 4.804 3.99c3.139 0 5.013-2.115 5.781-4.735.798.361 1.348 1.204 1.348 2.47 0 3.387-3.907 5.232-7.22 5.232-4.885 0-8.077-3.207-8.077-8.424 0-6.392 4.223-10.487 9.9-10.487 3.808 0 5.69 1.671 6.97 3.914l2.108-1.475C21.44 2.078 18.331 0 13.663 0 6.227 0 1.168 5.277 1.168 12.934c0 7 4.953 11.066 10.856 11.066 4.878 0 9.809-2.846 9.809-7.716 0-2.545-1.46-4.231-3.569-5.187m-6.33 4.855c-1.077 0-2.026-.512-2.026-1.453 0-1.483 1.822-1.934 3.606-1.934.678 0 1.34.045 1.927.173-.422 1.927-1.671 3.215-3.508 3.214Z",
    "TikTok": "M12.525.02c1.31-.02 2.61-.01 3.91-.02.08 1.53.63 3.09 1.75 4.17 1.12 1.11 2.7 1.62 4.24 1.79v4.03c-1.44-.05-2.89-.35-4.2-.97-.57-.26-1.1-.59-1.62-.93-.01 2.92.01 5.84-.02 8.75-.08 1.4-.54 2.79-1.35 3.94-1.31 1.92-3.58 3.17-5.91 3.21-1.43.08-2.86-.31-4.08-1.03-2.02-1.19-3.44-3.37-3.65-5.71-.02-.5-.03-1-.01-1.49.18-1.9 1.12-3.72 2.58-4.96 1.66-1.44 3.98-2.13 6.15-1.72.02 1.48-.04 2.96-.04 4.44-.99-.32-2.15-.23-3.02.37-.63.41-1.11 1.04-1.36 1.75-.21.51-.15 1.07-.14 1.61.24 1.64 1.82 3.02 3.5 2.87 1.12-.01 2.19-.66 2.77-1.61.19-.33.4-.67.41-1.06.1-1.79.06-3.57.07-5.36.01-4.03-.01-8.05.02-12.07z",
    "Bluesky": "M5.202 2.857C7.954 4.922 10.913 9.11 12 11.358c1.087-2.247 4.046-6.436 6.798-8.501C20.783 1.366 24 .213 24 3.883c0 .732-.42 6.156-.667 7.037-.856 3.061-3.978 3.842-6.755 3.37 4.854.826 6.089 3.562 3.422 6.299-5.065 5.196-7.28-1.304-7.847-2.97-.104-.305-.152-.448-.153-.327 0-.121-.05.022-.153.327-.568 1.666-2.782 8.166-7.847 2.97-2.667-2.737-1.432-5.473 3.422-6.3-2.777.473-5.899-.308-6.755-3.369C.42 10.04 0 4.615 0 3.883c0-3.67 3.217-2.517 5.202-1.026",
    "Pinterest": "M12.017 0C5.396 0 .029 5.367.029 11.987c0 5.079 3.158 9.417 7.618 11.162-.105-.949-.199-2.403.041-3.439.219-.937 1.406-5.957 1.406-5.957s-.359-.72-.359-1.781c0-1.663.967-2.911 2.168-2.911 1.024 0 1.518.769 1.518 1.688 0 1.029-.653 2.567-.992 3.992-.285 1.193.6 2.165 1.775 2.165 2.128 0 3.768-2.245 3.768-5.487 0-2.861-2.063-4.869-5.008-4.869-3.41 0-5.409 2.562-5.409 5.199 0 1.033.394 2.143.889 2.741.099.12.112.225.085.345-.09.375-.293 1.199-.334 1.363-.053.225-.172.271-.401.165-1.495-.69-2.433-2.878-2.433-4.646 0-3.776 2.748-7.252 7.92-7.252 4.158 0 7.392 2.967 7.392 6.923 0 4.135-2.607 7.462-6.233 7.462-1.214 0-2.354-.629-2.758-1.379l-.749 2.848c-.269 1.045-1.004 2.352-1.498 3.146 1.123.345 2.306.535 3.55.535 6.607 0 11.985-5.365 11.985-11.987C23.97 5.39 18.592.026 11.985.026L12.017 0z",
    "Facebook": "M9.101 23.691v-7.98H6.627v-3.667h2.474v-1.58c0-4.085 1.848-5.978 5.858-5.978.401 0 .955.042 1.468.103a8.68 8.68 0 0 1 1.141.195v3.325a8.623 8.623 0 0 0-.653-.036 26.805 26.805 0 0 0-.733-.009c-.707 0-1.259.096-1.675.309a1.686 1.686 0 0 0-.679.622c-.258.42-.374.995-.374 1.752v1.297h3.919l-.386 2.103-.287 1.564h-3.246v8.245C19.396 23.238 24 18.179 24 12.044c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.628 3.874 10.35 9.101 11.647Z",
    # Simple Icons has no Nostr mark. This is the community Nostr icon (ostrich), CC0, from
    # https://github.com/mbarulli/nostr-logo (SVG/nostr-icon-black-transparent.svg @ 234544f9), recolored via
    # currentColor like the others (owner t2332u, Nov 30, 2026). Drawn on a 256 grid; see SOCIAL_VIEWBOX.
    "Nostr": "M210.8 199.4c0 3.1-2.5 5.7-5.7 5.7h-68c-3.1 0-5.7-2.5-5.7-5.7v-15.5c.3-19 2.3-37.2 6.5-45.5 2.5-5 6.7-7.7 11.5-9.1 9.1-2.7 24.9-.9 31.7-1.2 0 0 20.4.8 20.4-10.7s-9.1-8.6-9.1-8.6c-10 .3-17.7-.4-22.6-2.4-8.3-3.3-8.6-9.2-8.6-11.2-.4-23.1-34.5-25.9-64.5-20.1-32.8 6.2.4 53.3.4 116.1v8.4c0 3.1-2.6 5.6-5.7 5.6H57.7c-3.1 0-5.7-2.5-5.7-5.7v-144c0-3.1 2.5-5.7 5.7-5.7h31.7c3.1 0 5.7 2.5 5.7 5.7 0 4.7 5.2 7.2 9 4.5 11.4-8.2 26-12.5 42.4-12.5 36.6 0 64.4 21.4 64.4 68.7v83.2ZM150 99.3c0-6.7-5.4-12.1-12.1-12.1s-12.1 5.4-12.1 12.1 5.4 12.1 12.1 12.1S150 106 150 99.3Z",
}

# Glyphs not drawn on Simple Icons' 24-unit grid. The Nostr box is cropped to the mark's own bounds so it
# fills the circle like the other marks.
SOCIAL_VIEWBOX = {"Nostr": "51 46 161 161"}

def social_icon(name):
    """The platform's own mark, one color, inside the existing cream circle."""
    return (f'<svg viewBox="{SOCIAL_VIEWBOX.get(name, "0 0 24 24")}" width="22" height="22" aria-hidden="true" focusable="false">'
            f'<path fill="currentColor" d="{SOCIAL_GLYPHS[name]}"/></svg>')

SOCIALS = [  # (platform, handle, url, note)
    ("X", "@stationerydrop", "https://x.com/stationerydrop", "Restock alerts the moment we confirm them, plus planner news."),
    ("Instagram", "@stationerydropwatch", "https://www.instagram.com/stationerydropwatch/", "Planner photos and restock alerts."),
    ("Threads", "@stationerydropwatch", "https://www.threads.com/@stationerydropwatch", "Restock alerts and planner chat."),
    ("TikTok", "@stationerydrop", "https://www.tiktok.com/@stationerydrop", "Short videos on stationery and planner news."),
    ("Bluesky", "@stationerydropwatch.com", "https://bsky.app/profile/stationerydropwatch.com", "Restock alerts and planner news."),
    ("Pinterest", "@stationerydropwatch", "https://www.pinterest.com/stationerydropwatch/", "Planner pins and guides to save for later."),
    ("Facebook", "Stationery Drop Watch", "https://www.facebook.com/stationerydropwatch", "Restock alerts and planner news on our Page."),
    ("Nostr", "stationerydropwatch@stationerydropwatch.com", "https://njump.me/npub1mwksj2uvfrt5rgc9z9cl9rpwu4azzvvy07es2jnsrwg0lcpask3q9x8ahv", "Restock alerts and planner news."),
]

SOLDOUT_SLUG = "sold-out-everywhere"
SEC_LABEL = {"hobonichi": "Hobonichi Techo 2027", "inks": INK_NAV, **{k: SECTIONS[k]["nav"] for k in SECTIONS}}

def sold_out_everywhere():
    """Only current, complete sellouts. Keep ink IDs separate from regular product keys."""
    canon = {c["id"]: c["label"] for c in stores["canonical"]}
    by = {}
    for p in stock["products"]:
        by.setdefault((None, product_key(p)), []).append(p)
    if not INK_CARRIED:
        for row in INK_ROWS:
            if row["ink_id"] not in INK_RETIRED:
                by.setdefault(("inks", row["ink_id"]), []).append(row)
    items, skipped = [], 0
    for (sec, key), ls in by.items():
        sec = sec or section_of(ls[0])
        sts = {l["status"] for l in ls}
        if "sold_out" not in sts or sts & {"in_stock", "preorder", "coming_soon"}:
            continue
        snapshot = INK_STOCK if sec == "inks" else stock
        start = snapshot.get("run_started")
        if sts != {"sold_out"} or any(
                l.get("robots_paused") or l.get("gone") or listing_gone(l)
                or not l.get("checked_at") or (start and l["checked_at"] < start) for l in ls):
            skipped += 1
            continue
        if sec == "inks":
            ink = INKS.get(key)
            if not ink or ink["brand"] not in INK_BRAND_PAGE:
                continue
            page_ = f'{INK_SLUG}/{INK_BRAND_PAGE[ink["brand"]]}/#ink-{key}'
            name = ink["name"]
        else:
            name = canon.get(key) or ls[0].get("title") or ls[0]["label"]
            page_ = design_page_for(ls)
            if not page_ and re.fullmatch(r"[A-Za-z][\w-]*", key):
                tracker = HOBO_TRACKER if sec == "hobonichi" else SECTIONS[sec]["slug"] + "/"
                page_ = tracker + "#" + key
        items.append(dict(name=name, ls=ls, page=page_, sec=sec,
                          sold=len({l["store_id"] for l in ls}),
                          since=max((l.get("status_since") or l["checked_at"] for l in ls),
                                    key=dt.datetime.fromisoformat)))
    order = ["hobonichi", *SECTIONS, "inks"]
    items.sort(key=lambda x: (order.index(x["sec"]) if x["sec"] in order else 99, x["name"].lower()))
    return items, skipped

def build_sold_out():
    fname = SOLDOUT_SLUG + "/"
    items, skipped = sold_out_everywhere()
    run = stock["run_finished"]
    def li(x):
        where = f'Sold out at {nshops(x["sold"])}'
        since = f' · sold out across these shops since {time_tag(x["since"])}'
        link = f'<a href="{E(x["page"])}">{E(x["name"])}</a>' if x["page"] else f'<strong>{E(x["name"])}</strong>'
        alert = item_alert_button((x["ls"][0].get("canonical") or ""), x["name"])
        alert_html = f" {alert}" if alert else ""
        return f'<li>{link}{alert_html}<br><span class="muted small">{where}{since}</span></li>'
    secs = ""
    for sec in dict.fromkeys(x["sec"] for x in items):
        rows = "".join(li(x) for x in items if x["sec"] == sec)
        secs += f'<section class="card"><h2>{E(SEC_LABEL.get(sec, sec))}</h2><ul class="link-list soldout-list">{rows}</ul></section>'
    if not items:
        secs = '<section class="card"><p>No complete sellouts were confirmed in this scan.</p></section>'
    n = len(items)
    count = f"{n} item{'s' if n != 1 else ''}"
    note = (f'<p class="muted small">Left out this run: {skipped} item{"s" if skipped != 1 else ""} we couldn\'t check at every shop, '
            'so we can\'t say they\'re sold out everywhere.</p>') if skipped else ""
    short = {"hobonichi": "Hobonichi", "dotgrid": "dot grid", "everyday": "everyday", "fieldnotes": "Field Notes"}
    secs_present = list(dict.fromkeys(x["sec"] for x in items))
    title_names = [short.get(sec, SEC_LABEL.get(sec, sec)) for sec in secs_present]
    titled = names_and(title_names)
    title = f"Sold out everywhere: {n} {titled}" if titled else f"Sold out everywhere: {count} to watch"
    if len(title) > TITLE_LIMIT:
        title = f"Sold out everywhere: {count} to watch"
    breakdown = names_and([f'{sum(1 for x in items if x["sec"] == sec)} {SEC_LABEL.get(sec, sec)}' for sec in secs_present])
    if items:
        lede = f"{n} {'items are' if n != 1 else 'item is'} sold out at every shop we track for that item. {breakdown}."
    else:
        lede = "No item was confirmed sold out at all its tracked shops."
    if "checkpoint_shops" in stock:
        lede += f" Last full planner and notebook check completed {time_tag(run)}."
    else:
        lede += f" Planner and notebook check completed {time_tag(run)}."
    if INK_CARRIED:
        lede += f" {ink_delay_message()} Limited inks are excluded from this list."
    elif INK_ROWS and INK_STOCK.get("run_finished"):
        lede += f' Limited ink check completed {time_tag(INK_STOCK["run_finished"])}.'
    item_ld = {"@context": "https://schema.org", "@type": "ItemList", "name": "Sold out everywhere we track",
               "numberOfItems": n, "itemListElement": [
                   {"@type": "ListItem", "position": i + 1, "name": x["name"],
                    **({"url": url_for(x["page"])} if x["page"] else {})}
                   for i, x in enumerate(items)]}
    body = f"""
<article class="prose soldout">
{crumbs((fname, "Sold out everywhere"))}
{eyebrow("Sold out everywhere", count, f"checked {CHECK_FREQ}")}
<h1>Sold out everywhere we track</h1>
<p class="lede">{lede}</p>
{signup()}
{secs}
{note}
<p class="muted small">"Sold out" is exactly what each shop's public product data said. "Not yet on sale" means the shop has a preview page up but isn't taking orders. Always confirm on the shop's page before you plan around it.</p>
</article>"""
    ld = (crumbs_ld((fname, "Sold out everywhere")),) + ((item_ld,) if items else ())
    return fname, page(fname, title,
                       "See planners, notebooks and limited inks sold out at every tracked shop. Follow restock page links to compare listings and check times.",
                       body, ld=ld)

def build_follow():
    fname = "follow/"
    rows = "".join(f"""<li class="follow-card"><span class="follow-ico">{social_icon(n)}</span>
  <div class="follow-text"><h2 class="h3">{E(n)}</h2><p class="muted small">{"<!--email_off-->" + E(h) + "<!--/email_off-->" if n == "Nostr" else E(h)}</p><p class="small">{E(note)}</p></div>
  <a class="btn" href="{E(u)}" rel="noopener" target="_blank">Follow on {E(n)}</a></li>""" for n, h, u, note in SOCIALS)
    body = f"""
<article class="prose follow">
{crumbs((fname, "Follow us"))}
{eyebrow("Follow us", f"{len(SOCIALS)} apps")}
<h1>Follow us</h1>
<p class="lede">We post restock alerts and planner news. Pick the app you already use.</p>
{signup()}
<ul class="follow-list">{rows}</ul>
<h2 id="also-from-us">Also from us</h2>
<ul class="follow-list" aria-labelledby="also-from-us"><li class="follow-card follow-family"><span class="follow-ico print-drop-ico"><img src="{PRINT_DROP_ICON}" alt="" width="44" height="44" loading="lazy" decoding="async"></span>
  <div class="follow-text"><h3>The Print Drop</h3><p class="muted small">theprintdrop.com</p><p class="small">Our tool for making custom planner pages. {E(PRINT_DROP_COPY['short'])}</p></div>
  <a class="btn" href="{PRINT_DROP_URL}" rel="noopener" target="_blank">{E(PRINT_DROP_COPY['button'])}</a></li></ul>
</article>"""
    return fname, page(fname, "Follow us",
                       "Follow Stationery Drop Watch on X, Instagram, Threads, TikTok, Bluesky, Pinterest, Facebook and Nostr for restock alerts and planner news.",
                       body, ld=(crumbs_ld((fname, "Follow us")),))

_NONE_CLAIM = re.compile(r"none of the [^<.]*?(had it|in stock|on preorder)|didn't have it in stock|(?<![\w])0 of \d+ (checked )?listings are in stock", re.I)

def check_none_claim(fname, doc):
    """Build check: a page must not say no shop has an item when every listing it shows is 'Couldn't check'."""
    badges = re.findall(r'<span class="badge (\w+)">', doc)
    if badges and all(b == "unknown" for b in badges) and _NONE_CLAIM.search(doc):
        raise SystemExit(f"{fname}: says none in stock but every listing is Couldn't check")

# --- Limited-edition fountain pen ink tracker ----------------------------------------------------------
# Rows come from data/inks/stock.json (scripts/ink_tracker.py), filtered to owner-approved inks in inks.json.
# Only shop + brand pairs on each brand's own dealer list are tracked. Ink restock emails go to the Kit 'inks' tag.
INK_HUB_LINE = "Diamine Inkvent, Sailor Manyo, Wearingeul Christmas editions, Ferris Wheel Press collaborations and more, at shops on each brand's own dealer list."  # owner t2232s9959: don't imply Diamine 160th is limited
INK_FAQ_TRACK = ("Limited-edition inks: Diamine, Sailor, Robert Oster, Wearingeul and Ferris Wheel Press, "
                 "at each brand's dealer shops.")
INK_DEALER_LABEL = {"diamine": "Diamine's retailer list", "sailor": "Sailor's dealer list", "robert-oster": "Robert Oster's where-to-buy page",
                    "herbin": "Exaclair's Jacques Herbin retailer list", "wearingeul": "Wearingeul's locations page",
                    "ferris-wheel-press": "Ferris Wheel Press's find-us-in-store page"}
INK_INTRO = ("Limited, seasonal and shop-exclusive fountain pen inks, checked at shops that each brand lists as its own dealer. "
             "We show what each shop's product data says, including inks that aren't on sale yet.")

def ink_brand_names():
    """Brand names from inks.json, so llms.txt cannot drift from the live ink tracker.
    Only brands with at least one tracked ink (Dec 21, 2026: Jacques Herbin's permanent lines were removed)."""
    tracked = {i["brand"] for i in INK_CFG.get("inks", [])}
    names = [info.get("name") or bid for bid, info in INK_CFG.get("brands", {}).items() if bid in tracked]
    return names_and(names) if names else "each brand"

def ink_shops():
    ids = {r["store_id"] for r in INK_ROWS}
    return shops_led([s for s in stores["stores"] if s["id"] in ids])

def ink_shop_names():
    return names_and([s["name"] for s in ink_shops()])

def ink_lastmod():
    return latest(*[r.get("status_since") for r in INK_ROWS], *[r.get("first_seen") for r in INK_ROWS],
                  *[c["at"] for c in INK_CHANGES], INK_CONTENT_LASTMOD)

INK_CONTENT_LASTMOD = "2026-12-20"

def ink_hero_facts(ls):
    """Same five tiles as the other trackers. The check time is the ink checker's own run."""
    s = collections.Counter(map(display_status, ls))
    tracked, checked_shops, _ = shop_sets(ls)
    when = INK_STOCK.get("run_finished")
    last = f'{scan_completed_html(when)} · ' if when else ""
    return f'''<p class="listing-count-label">Shop listings by status</p>
  <div class="stats five" role="group" aria-label="Shop listings by status">
    <div><b>{s["in_stock"]}</b><span>in stock</span></div>
    <div><b>{s["preorder"]}</b><span>preorder</span></div>
    <div><b>{s["sold_out"]}</b><span>sold out</span></div>
    <div><b>{s["coming_soon"]}</b><span>not yet on sale</span></div>
    <div class="unk"><b>{s["unknown"]}</b><span>couldn't check this run</span></div>
  </div>
  <p class="muted small hero-check">{last}{listing_check_summary(len(ls), s, tracked, checked_shops)}.</p>'''

def ink_checked_line(rows=None):
    if rows:
        return checked_line(rows)
    return f'checked {time_tag(INK_STOCK["run_finished"])}' if INK_STOCK.get("run_finished") else ""

def ink_color_link_name(status, item, store):
    """Accessible name for a color-table status link. Starts with the visible badge text (WCAG 2.5.3)."""
    return f"{STATUS.get(status, status)} · {item} at {store}"

def ink_color_table(ink, rows):
    """One row per color, one column per shop: for single bottles sold color by color."""
    # A shop gets a column once it has a checked row, so a listing added since the last check
    # never shows as "Not listed" before its first check.
    have = {r["store_id"] for r in rows}
    shop_ids = []
    for l in ink["listings"]:
        if l["store_id"] not in shop_ids and l["store_id"] in have:
            shop_ids.append(l["store_id"])
    _col = {sid: i for i, sid in enumerate(shop_ids)}
    shop_ids.sort(key=lambda sid: (shop_priority(sid), _col[sid]))
    names = {s["id"]: s["name"] for s in stores["stores"]}
    colors = sorted({r.get("color") or r["label"] for r in rows}, key=str.lower)
    by = {(r.get("color") or r["label"], r["store_id"]): r for r in rows}
    head = "".join(f'<th>{E(names[sid])}{region_tag(sid)}</th>' for sid in shop_ids)
    body = []
    for c in colors:
        cells = []
        for sid in shop_ids:
            r = by.get((c, sid))
            if not r:
                cells.append(f'<td data-label="{E(names[sid])}"><span class="muted small">Not listed</span></td>')
                continue
            cells.append(f'<td data-label="{E(names[sid])}"><a href="{E(r["url"])}" rel="noopener" target="_blank" aria-label="{E(ink_color_link_name(r["status"], c, r["store"]))}">'
                         f'<span class="badge {E(r["status"])}">{E(STATUS[r["status"]])}</span></a></td>')
        row_shops = [s for s in shop_ids if (c, s) in by]
        row_status = " ".join(sorted({by[(c, s)]["status"] for s in row_shops}))
        row_countries = " ".join(sorted({REGION.get(s, "") for s in row_shops if REGION.get(s)}))
        facet_rows = [by[(c, s)] for s in row_shops]
        body.append(f'<tr data-status="{E(row_status)}" data-stores="{E(" ".join(row_shops))}" data-country="{E(row_countries)}"{listings_attr(facet_rows)}><td>{E(c)}</td>{"".join(cells)}</tr>')
    return (f'<div class="table-wrap"><table class="stock ink-colors"><thead><tr><th>Color</th>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>'
            '<p class="muted small">Open a status to go straight to that shop\'s listing.</p>')

def ink_search_words(ink, rows):
    """Words the ink page's ?q= filter matches (app.js): the same name, kind, note, brand, colors and shops the homepage
    search index uses for this ink, so a search that found the ink on the homepage also finds it on this page."""
    brand = (INK_CFG.get("brands", {}).get(ink.get("brand")) or {}).get("name") or ""
    colors = sorted({r.get("color") or "" for r in rows if r.get("color")})
    shops = sorted({r.get("store") or "" for r in rows})
    words = " ".join([_search_public(ink.get("name") or ""), _search_public(ink.get("kind") or ""), _search_public(ink.get("note") or ""), brand, *colors, *shops])
    return " ".join(w for w in _search_fold(words).split() if not _SEARCH_BANNED.search(w))


def ink_card(ink, hub_brand_slug=None, heading="h3"):
    """One ink as a compare block inside its brand accordion. id=\"ink-…\" stays the anchor for search and \"not yet on sale\".
    hub_brand_slug keeps the card on the hub and points the shop table at that brand's page.
    Brand pages pass heading=\"h2\" so the page does not skip from h1 to h3."""
    rows = [r for r in INK_ROWS if r["ink_id"] == ink["id"]]
    if not rows:
        return ""
    meta = f"{E(count_line(rows).capitalize())} · {ink_checked_line(rows)}"
    about = " · ".join(E(x) for x in (ink.get("kind"), ink.get("note")) if x)
    kind = f'<p class="muted small">{about}</p>' if about else ""
    sids = " ".join(dict.fromkeys(r["store_id"] for r in rows))
    statuses = " ".join(sorted({r["status"] for r in rows}))
    countries = " ".join(sorted({REGION.get(r["store_id"], "") for r in rows if REGION.get(r["store_id"])}))
    instock = sum(1 for r in rows if r["status"] == "in_stock")
    extra = (f' data-status="{E(statuses)}" data-country="{E(countries)}" data-listings="{len(rows)}"'
             if hub_brand_slug else "")
    if hub_brand_slug:
        shop_list = E(names_and(names_by_shop(rows)))
        table = (f'<p class="muted small">{E(count_line(rows).capitalize())} at {shop_list}. '
                 f'<a href="/{INK_SLUG}/{hub_brand_slug}/#ink-{E(ink["id"])}">See every shop listing</a>.</p>')
        sold = ""
    elif ink.get("display") == "colors":
        table = ink_color_table(ink, rows)
        sold = sold_everywhere_html(rows)
    else:
        table = collapsed_status_table(rows, hint="Open a shop's name to go straight to its listing.")
        sold = sold_everywhere_html(rows)
    return f"""<section class="compare group-sec ink-card" id="ink-{E(ink['id'])}" data-stores="{E(sids)}" data-q="{E(ink_search_words(ink, rows))}"{listings_attr(rows)}{sort_attrs(rows, ink.get("name") or "")}{extra}>
  <header class="compare-head"><{heading}>{E(ink['name'])}</{heading}><p class="compare-tally">{meta}</p></header>
  {kind}
  {sold}
  {table}
</section>"""

def ink_restock_html():
    rs = sorted([c for c in INK_CHANGES if is_restock_event(c)], key=lambda c: c["at"], reverse=True)[:10]
    if not rs:
        start = min((r["first_seen"] for r in INK_ROWS if r.get("first_seen")), default=INK_STOCK.get("run_started"))
        since = f" Tracking started {time_tag(start)}." if start else ""
        return f'''<div class="empty"><p><strong>No restocks spotted yet.</strong>{since}
  A restock shows up here when a sold-out or not-yet-on-sale ink becomes available between two checks.</p></div>'''
    now = {r["url"]: display_status(r) for r in INK_ROWS}  # every ink listing URL is unique (ink_tracker.validate)
    items = []
    for c in rs:
        st = now.get(c["url"], "unknown")
        tone = {"in_stock": "live", "preorder": "hold", "sold_out": "sold"}.get(st, "past")
        ink = INKS[c["ink_id"]]["name"]
        if c.get("label") and c["label"] != ink:
            ink += " · " + c["label"]
        items.append(f'''<li class="feed-item" data-tone="{tone}" data-now="{E(st)}"><span class="feed-now">now <span class="badge {E(st)}">{E(STATUS.get(st, "Couldn't check"))}</span></span>
  <span class="feed-body">{listing_link(c['url'], ink, st)} <span class="muted">at {E(c['store'])}</span>
  <span class="feed-when">restocked {time_tag(c['at'])}</span></span></li>''')
    return f'<p class="muted small">{RESTOCK_NOW_NOTE}</p><div class="restocks" id="ink-restocks"><ol class="feed">{"".join(items)}</ol></div>'

def build_inks():
    fname = INK_SLUG + "/"
    ls = INK_ROWS
    shops = ink_shops()
    buckets, names = [], {}
    sort_products = False
    for b, info in INK_CFG["brands"].items():
        inks = [i for i in INK_CFG["inks"] if i["brand"] == b and i["id"] not in INK_RETIRED and any(r["ink_id"] == i["id"] for r in ls)]
        if not inks:
            continue
        names[b] = info["name"]
        bshops = names_and([s["name"] for s in shops_led([s for s in stores["stores"] if s["id"] in info["shops"]])])
        dealer = INK_DEALER_LABEL.get(b, info["name"] + "'s dealer list")
        note = (f'<p class="muted small">Checked at {E(bshops)}, from '
                f'<a href="{E(info["dealer_list"])}" rel="noopener" target="_blank">{E(dealer)}</a></p>')
        rows = [r for r in ls if any(r["ink_id"] == i["id"] for i in inks)]
        slug = INK_BRAND_PAGE.get(b)
        cards = [ink_card(i, hub_brand_slug=slug) for i in inks]
        if len(cards) > 1:
            sort_products = True
        if slug:
            link = (f'<p class="small brand-page-link"><a href="/{INK_SLUG}/{slug}/">{E(info["name"])} restock tracker</a>'
                    f' · {E(brand_tally(rows))}</p>')
            cards = [link] + cards
        buckets.append((b, rows, [note] + cards))
    parts = [brand_accordions_html(buckets, name_of=lambda b: names.get(b, b))]
    watching = [b for b, info in INK_CFG["brands"].items() if not any(i["brand"] == b and any(r["ink_id"] == i["id"] for r in ls) for i in INK_CFG["inks"])]
    watch_html = ""
    if watching:
        lines = "".join(f'<li>{E(INK_CFG["brands"][b]["name"])}: {E(names_and([s["name"] for s in shops_led([s for s in stores["stores"] if s["id"] in INK_CFG["brands"][b]["shops"]])]))} '
                        f'(<a href="{E(INK_CFG["brands"][b]["dealer_list"])}" rel="noopener" target="_blank">{E(INK_DEALER_LABEL.get(b, "dealer list"))}</a>)</li>' for b in watching)
        watch_html = f'<p>No limited ink from these brands is on the tracker yet. We look for new ones at the shops their dealer lists name:</p><ul>{lines}</ul>'
    retired_html = ""
    if INK_RETIRED:
        rl = "".join(f'<li>{E(v["name"])} <span class="muted small">· sold out at every shop we checked since {time_tag(v["sold_out_since"])}; no longer checked</span></li>' for v in INK_RETIRED.values())
        retired_html = f'<section class="card"><h2>No longer tracked</h2><p class="muted small">An ink leaves the tracker after it has been sold out at every shop we check for 60 days.</p><ul class="link-list">{rl}</ul></section>'
    soon_rows = [r for r in ls if r["status"] == "coming_soon"]
    soon_html = ""
    if soon_rows:
        by_ink = {}
        for r in soon_rows:
            by_ink.setdefault(r["ink_id"], set()).add(r["store"])
        li = "".join(f'<li><a href="#ink-{E(k)}">{E(INKS[k]["name"])}</a> <span class="muted small">· not yet on sale at {E(names_and(sorted(v)))}</span></li>' for k, v in by_ink.items())
        soon_html = f'<section class="card"><h2>Not yet on sale</h2><p class="muted small">Listed by the shop, but not taking orders yet. That is different from sold out.</p><ul class="link-list">{li}</ul></section>'
    faq_html, faq_ld = tracker_good_to_know(
        "Do restock emails cover inks?",
        "Yes. Tick \"Limited-edition inks\" in the signup box and we'll email you when a tracked ink comes back. Ink restocks also show on this page.")
    how = f'''<section class="card"><h2>How we pick shops</h2>
  <p>We track a brand's limited inks only at shops that appear on that brand's own dealer list. A shop calling itself an authorized dealer isn't enough. Some shops on our other trackers sell these inks too, but if the brand doesn't list them, we leave them out.</p>
  {watch_html}
  <p class="muted small">We also look through these shops' catalogs every day for new limited inks, including ones listed as coming soon or on preorder. A new find is checked right away, and it appears here once we've confirmed it.</p>
</section>'''
    body = f"""
<div class="product-page">
{crumbs((fname, INK_NAV))}
<section class="hero">
  {eyebrow("Limited-edition fountain pen ink", nshops(len(shops)), f"{N_STORES} across all trackers", f"checked {CHECK_FREQ}")}
  <h1>Limited-edition fountain pen ink tracker</h1>
  {ink_delay_notice()}
  {stock_answer_html(ls, INK_STOCK.get("run_finished"))}
  {LISTINGS_JUMP}
  <p class="lede">{E(INK_INTRO)}</p>
  {signup_for(section="inks")}
  {ink_hero_facts(ls)}
  {unchecked_detail(ls)}
  {also_tracked(fname)}
  {availability_details(fname, ls)}
  <p class="small section-switch ink-guide-line">Guide: <a href="{INKVENT_SLUG}/">where to buy Diamine Inkvent 2026</a>, shop by shop.</p>
</section>
<div class="layout solo">
  <div class="main-col">
    <section class="card"><h2>Recent restocks</h2>{ink_restock_html()}</section>
    {tracker_extra(print_drop_compact())}
    {soon_html}
    <div id="tracker" class="card-filtered">
    {listings_heading("i")}
    <p id="ink-store-note" class="muted small" hidden></p>
    {list_filter(ls, "Ink or shop", language=False, sort_products=sort_products) or group_toggle_html()}{''.join(parts)}
    <p class="muted small card-empty" hidden>Nothing on this page matches those filters.</p>
    </div>
    {retired_html}
    {how}
    {faq_html}
  </div>
</div>
</div>"""
    items = listing_item_list(
        "Limited-edition fountain pen inks: listings we track",
        sorted(ls, key=lambda l: (l["ink_id"], l.get("color") or "", l["store"])))
    desc = (f"Is a limited-edition fountain pen ink in stock? Live status for Diamine Inkvent, Sailor limiteds and more "
            f"at {nshops(len(shops))} on each brand's own dealer list.")
    return fname, page(fname, "Limited-edition fountain pen ink tracker", desc, body,
                       ld=(tracker_page_ld("Limited-edition fountain pen ink tracker", fname, ink_lastmod()),
                           crumbs_ld((fname, INK_NAV)), items, faq_ld))

def ink_brand_lede(brand, rows, inks):
    name = INK_CFG["brands"][brand]["name"]
    shops = nshops(len({r["store_id"] for r in rows}))
    ink_names = [i["name"] for i in inks]
    shown = names_and(ink_names[:6]) if ink_names else name
    extra = ""
    if len(ink_names) > 6:
        more = len(ink_names) - 6
        extra = f", plus {more} more tracked ink" + ("" if more == 1 else "s")
    dealer = INK_DEALER_LABEL.get(brand, name + "'s dealer list")
    return (f"Limited-edition {name} fountain pen inks from the limited inks tracker, shop by shop, at {shops} "
            f"on {dealer}. Tracked inks include {shown}{extra}.")

def ink_brand_desc(brand, rows):
    name = INK_CFG["brands"][brand]["name"]
    shops = nshops(len({r["store_id"] for r in rows}))
    inn = sum(1 for r in rows if r["status"] == "in_stock")
    return (f"Are {name} limited-edition fountain pen inks in stock? Live status for {inn} of {len(rows)} "
            f"listings at {shops} on the brand's dealer list.")

def build_ink_brand(brand):
    """Full limited-ink listings for one brand, linked from the hub accordion so the hub HTML stays smaller."""
    slug = INK_BRAND_PAGE[brand]
    name = INK_CFG["brands"][brand]["name"]
    fname = INK_SLUG + "/" + slug + "/"
    inks = [i for i in INK_CFG["inks"] if i["brand"] == brand and i["id"] not in INK_RETIRED
            and any(r["ink_id"] == i["id"] for r in INK_ROWS)]
    rows = [r for r in INK_ROWS if r["brand"] == brand]
    info = INK_CFG["brands"][brand]
    bshops = names_and([s["name"] for s in shops_led([s for s in stores["stores"] if s["id"] in info["shops"]])])
    dealer = INK_DEALER_LABEL.get(brand, name + "'s dealer list")
    note = (f'<p class="muted small">Checked at {E(bshops)}, from '
            f'<a href="{E(info["dealer_list"])}" rel="noopener" target="_blank">{E(dealer)}</a></p>')
    cards = [ink_card(i, heading="h2") for i in inks]
    body = f"""
<div class="product-page">
{crumbs((INK_SLUG + "/", INK_NAV), (fname, name))}
<section class="hero hero-compact">
  {eyebrow("Limited-edition fountain pen ink", nshops(len({r['store_id'] for r in rows})), f"checked {CHECK_FREQ}")}
  <h1>{E(name)} limited-edition fountain pen inks</h1>
  {ink_delay_notice()}
  {stock_answer_html(rows, INK_STOCK.get("run_finished"))}
  <p class="lede">{E(ink_brand_lede(brand, rows, inks))}</p>
  {signup_for(section="inks", compact=True)}
  <p class="small"><a href="/{INK_SLUG}/">Back to limited-edition fountain pen inks</a></p>
  {brand_sibling_html(INK_BRAND_PAGES, slug, INK_SLUG + "/", "Limited inks", live_slugs={INK_BRAND_PAGE[b] for b, _, _ in INK_BRAND_PAGES if any(r["brand"] == b for r in INK_ROWS)})}
</section>
<div class="layout solo"><div class="main-col">
  <div id="tracker" class="card-filtered">
  <p id="ink-store-note" class="muted small" hidden></p>
  {list_filter(rows, "Ink or shop", language=False, sort_products=len(cards) > 1) or group_toggle_html()}
  {note}
  {''.join(cards)}
  <p class="muted small card-empty" hidden>Nothing on this page matches those filters.</p>
  </div>
</div></div>
</div>"""
    items = listing_item_list(
        f"{name} limited-edition fountain pen inks: listings we track",
        sorted(rows, key=lambda l: (l["ink_id"], l.get("color") or "", l["store"])))
    return fname, page(fname, f"{name} limited ink restock tracker", ink_brand_desc(brand, rows), body,
                       ld=(tracker_page_ld(f"{name} limited-edition fountain pen inks", fname, brand_listings_lastmod(rows)),
                           crumbs_ld((INK_SLUG + "/", INK_NAV), (fname, name)), items))

def build_ink_brand_pages():
    return [build_ink_brand(bid) for bid, _slug, _name in INK_BRAND_PAGES
            if any(r["brand"] == bid for r in INK_ROWS)]

# --- Lamy special and limited edition release calendar ------------------------------------------------
def lamy_split(pens, today, latest_max=None, older_max=None):
    """(upcoming, latest, older). A pen is released on its official date, or, when Lamy gave none, on the day the first
    of our shops listed it. Everything else is upcoming (dated first, then TBA). Latest holds the newest latest_max;
    Older holds up to older_max more; anything past that is dropped from the page."""
    latest_max = LAMY_LATEST_MAX if latest_max is None else latest_max
    older_max = LAMY_OLDER_MAX if older_max is None else older_max
    def rel(p):
        if p.get("official_date"):
            return p["official_date"] if dt.date.fromisoformat(p["official_date"]) <= today else None
        if p.get("first_listed") and dt.date.fromisoformat(p["first_listed"]) <= today:
            return p["first_listed"]
        return None
    released = [p for p in pens if rel(p)]
    upcoming = [p for p in pens if not rel(p)]
    released.sort(key=lambda p: (rel(p), p["name"].lower()), reverse=True)
    upcoming.sort(key=lambda p: (p.get("official_date") is None, p.get("official_date") or "", p["name"].lower()))
    return upcoming, released[:latest_max], released[latest_max:latest_max + older_max]

def lamy_today():
    return dt.datetime.now(ET).date()

def lamy_status_index():
    """URL -> status, only from rows the existing checkers already publish. Link-only shops never get a status."""
    idx = {}
    for r in stock["products"] + INK_ROWS:
        if r.get("store_id") in LINK_ONLY or r.get("status") not in STATUS:
            continue
        idx[r["url"]] = r["status"]
    return idx

def lamy_shop_name(sid):
    return next((s["name"] for s in stores["stores"] if s["id"] == sid), sid)

def lamy_date_block(p, upcoming):
    if upcoming:
        if p.get("official_date"):
            d = dt.date.fromisoformat(p["official_date"])
            return (f'<div class="lamy-when"><span class="lbl">Release date</span><span class="d">{d.strftime("%b")} {d.day}</span>'
                    f'<span class="y">{d.year}</span></div>')
        return '<div class="lamy-when tba"><span class="lbl">Release date</span><span class="d">TBA</span><span class="y">not announced</span></div>'
    if p.get("official_date"):
        d, lbl, tip = dt.date.fromisoformat(p["official_date"]), "Released", "Lamy's release date"
    else:
        d, lbl, tip = dt.date.fromisoformat(p["first_listed"]), "First listed", f"First day one of these shops listed it ({lamy_shop_name(p['first_listed_store'])}). Not an official Lamy date."
    return (f'<div class="lamy-when" title="{E(tip)}"><span class="lbl">{lbl}</span><span class="d">{d.strftime("%b")} {d.day}</span>'
            f'<span class="y">{d.year}</span></div>')

def lamy_card(p, statuses, upcoming=False):
    ls = sorted(p.get("listings", []), key=lambda l: lamy_shop_name(l["store_id"]).lower())
    known = [(l, statuses.get(l["url"])) for l in ls]
    n_in = sum(st == "in_stock" for _, st in known)
    any_known = any(st for _, st in known)
    tags = f'<span class="lamy-tag">{E(p["line"])}</span><span class="lamy-tag{" lim" if "imited" in p["kind"] else ""}">{E(p["kind"])}</span>'
    if p.get("qty"):
        tags += f'<span class="lamy-tag lim">{E(p["qty"])}</span>'
    items = []
    for l, st in known:
        sid = l["store_id"]
        badge = f' <small>{E(STATUS[st].lower())}</small>' if st else ""
        out = " out" if st == "sold_out" else ""
        items.append(f'<li data-store="{E(sid)}" data-status="{E(st or "")}"><a class="lamy-shop{out}" href="{E(l["url"])}" rel="noopener" target="_blank">'
                     f'{E(lamy_shop_name(sid))}{badge}</a>{region_tag(sid)}</li>')
    summary = f'<span class="sl-t">Sold at {nshops(len(ls))}</span>' + (f'<span class="sl-s"> · {n_in} in stock</span>' if any_known else "")
    shops_html = (f'<details class="lamy-shops"><summary>{summary}</summary>'
                  f'<ul class="lamy-shoplist" aria-label="Shops selling {E(p["name"])}">{"".join(items)}</ul></details>') if ls else '<span class="sl-s muted small">No shop has listed it yet</span>'
    us = (f'<a class="lamy-shop maker" href="{E(p["lamy_us_url"])}" rel="noopener" target="_blank">Lamy US store <small>maker, link only</small></a>'
          if p.get("lamy_us_url") else "")
    src = ('<span class="lamy-src">Source: ' + ", ".join(f'<a href="{E(u)}" rel="noopener" target="_blank">{E(t)}</a>' for t, u in p.get("sources", [])) + "</span>")
    hay = " ".join([p["name"], p["line"], p["kind"], p.get("qty", ""), p.get("desc", "")] + [lamy_shop_name(l["store_id"]) for l in ls]
                   + (["Lamy US store"] if p.get("lamy_us_url") else [])).lower()
    instock_ids = " ".join(l["store_id"] for l, st in known if st == "in_stock")
    return f"""<article class="lamy-entry" id="pen-{E(p['id'])}" data-line="{E(p['line'])}" data-shops="{E(' '.join(l['store_id'] for l in ls))}" data-instock="{E(instock_ids)}" data-q="{E(hay)}">
  {lamy_date_block(p, upcoming)}<div class="lamy-body"><div class="lamy-titlerow"><h3>{E(p['name'])}</h3><span class="lamy-tags">{tags}</span></div>
  <p class="lamy-desc">{E(p.get('desc', ''))}</p>
  <div class="lamy-rowline">{shops_html}{us}{src}</div></div>
</article>"""

LAMY_INTRO = ("Lamy's special and limited edition pens, newest first, with the date each one came out and the authorized shops "
              "that sell it. Open a shop to go straight to that pen on the shop's own site.")

def lamy_lastmod():
    return latest(LAMY_CFG.get("verified"), *[p.get("first_listed") for p in LAMY_CFG["pens"]], *[p.get("official_date") for p in LAMY_CFG["pens"]])

def build_lamy(today=None):
    fname = LAMY_SLUG + "/"
    today = today or lamy_today()
    pens = LAMY_CFG["pens"]
    upcoming, newest, older = lamy_split(pens, today)
    statuses = lamy_status_index()
    shown = upcoming + newest + older
    any_status = any(statuses.get(l["url"]) for p in shown for l in p.get("listings", []))
    lines = sorted({p["line"] for p in shown}, key=str.lower)
    shop_ids = sorted({l["store_id"] for p in shown for l in p.get("listings", [])}, key=lambda s: lamy_shop_name(s).lower())
    shop_opts = "".join(f'<option value="{E(s)}">{E(lamy_shop_name(s))}</option>' for s in shop_ids)
    if any(p.get("lamy_us_url") for p in shown):
        shop_opts += '<option value="lamy-us">Lamy US store</option>'
    line_opts = "".join(f'<option value="{E(l)}">{E(l)}</option>' for l in lines)
    instock = ('<label class="lamy-chk"><input type="checkbox" id="lamy-instock"> In stock only</label>' if any_status else "")
    reviewed = dt.date.fromisoformat(LAMY_CFG.get("verified") or today.isoformat())
    reviewed_txt = f'{reviewed.strftime("%b")} {reviewed.day}, {reviewed.year}'
    up_html = ("".join(lamy_card(p, statuses, upcoming=True) for p in upcoming) if upcoming else
               f'<div class="empty lamy-empty-up"><p><strong>No upcoming Lamy special or limited editions are confirmed right now.</strong></p>'
               f'<p>A pen shows up here only once Lamy or one of these shops has published it. If there is no date yet, it says TBA. Last reviewed {reviewed_txt}.</p></div>')
    rel_html = "".join(lamy_card(p, statuses) for p in newest) or '<div class="empty"><p>No releases yet.</p></div>'
    older_n = (f"{len(older)} older, up to {LAMY_OLDER_MAX}" if older else f"None yet. When release {LAMY_LATEST_MAX + 1} arrives, the oldest moves here.")
    older_html = "".join(lamy_card(p, statuses) for p in older) or '<div class="empty"><p>Nothing here yet.</p></div>'
    year = today.year
    n_year = sum(1 for p in newest + older if (p.get("official_date") or p["first_listed"]).startswith(str(year)))
    n_lim = sum(1 for p in shown if p.get("qty"))
    shops = LAMY_CFG["shops"]
    linked = names_and([lamy_shop_name(s) for s in sorted(shops, key=lambda s: lamy_shop_name(s).lower())])
    stock_note = ("Stock shows only where our regular checker already covers that exact listing."
                  if any_status else "We don't check stock for this calendar, so there's no in-stock label here. Confirm on the shop's page before you plan around it.")
    body = f"""
<div class="product-page" id="lamy-cal">
{crumbs((fname, LAMY_NAV))}
<section class="hero">
  {eyebrow("Lamy special and limited editions", "release calendar", f"last reviewed {reviewed_txt}")}
  <h1>Lamy special and limited edition release calendar</h1>
  <p class="lede">{E(LAMY_INTRO)}</p>
  <p class="muted small">Updated {E(reviewed_txt)}. Last reviewed {E(reviewed_txt)}.</p>
  <div class="lamy-stats">
    <div class="s-up"><b>{len(upcoming)}</b><span>upcoming, confirmed</span></div>
    <div class="s-rel"><b>{n_year}</b><span>released in {year}</span></div>
    <div class="s-shop"><b>{len(shop_ids)}</b><span>authorized shops linked</span></div>
    <div><b>{n_lim}</b><span>limited-quantity editions</span></div>
  </div>
  {also_tracked(fname)}
</section>

<section class="card lamy-panel lamy-filter-panel" id="lamy-filters" tabindex="-1" aria-label="Search and filter" hidden>
  <form class="lamy-filters" role="search" onsubmit="return false">
    <label class="f-q">Search pens<input id="lamy-q" type="search" placeholder="Try pine, safari, bog oak or Goulet" autocomplete="off" spellcheck="false"></label>
    <label>Line<select id="lamy-line"><option value="">All lines</option>{line_opts}</select></label>
    <label>Shop<select id="lamy-shop"><option value="">All shops</option>{shop_opts}</select></label>
    {instock}
  </form>
  <p class="lamy-count muted small" id="lamy-count" role="status" aria-live="polite"></p>
</section>

<section class="card lamy-panel" id="upcoming" aria-labelledby="lamy-up-h">
  <div class="lamy-sec-h"><h2 id="lamy-up-h">Upcoming releases</h2><span class="small muted">Confirmed by Lamy or a shop page</span></div>
  <div class="lamy-list" id="lamy-up-list">{up_html}</div>
  <div class="empty lamy-nomatch" hidden><p>No upcoming releases match.</p></div>
</section>

<section class="card lamy-panel" id="released" aria-labelledby="lamy-rel-h">
  <div class="lamy-sec-h"><h2 id="lamy-rel-h">Latest releases</h2><span class="small muted">The {LAMY_LATEST_MAX} newest, newest first</span></div>
  <div class="lamy-list" id="lamy-rel-list">{rel_html}</div>
  <div class="empty lamy-nomatch" hidden><p>No latest releases match. Try fewer words or clear a filter.</p></div>
  <details class="lamy-older" id="lamy-older"><summary><span class="sum-t">Older releases</span> <span class="sum-n" id="lamy-older-n">{E(older_n)}</span></summary>
    <div class="lamy-list" id="lamy-older-list">{older_html}</div>
    <div class="empty lamy-nomatch" hidden><p>No older releases match.</p></div>
  </details>
</section>

<section class="card"><h2>How this calendar works</h2>
  <p>We link only to shops that are authorized Lamy retailers: {E(linked)}. Lamy's own US store is linked on the pens it sells; it's the maker's store and we never check it. Other shops may sell these pens too.</p>
  <p>"First listed" is the first day one of these shops put the pen up for sale. It is not an official Lamy date. When Lamy publishes a release date, we show that date instead. Upcoming pens move into Latest releases on their release date, or on the day the first shop lists them.</p>
  <p>{E(stock_note)} Each pen links to where its details come from.</p>
  {region_legend(shop_ids)}
</section>
</div>"""
    items = {"@context": "https://schema.org", "@type": "ItemList", "name": "Lamy special and limited edition releases",
             "numberOfItems": len(shown), "itemListElement": [
                 {"@type": "ListItem", "position": i + 1, "name": p["name"], "url": url_for(fname) + "#pen-" + p["id"]}
                 for i, p in enumerate(shown)]}
    desc = ("Lamy special and limited edition pens from safari, AL-star, studio, scala, LAMY 2000, nexx, cp1, noto and logo M+, "
            "with dates and authorized shops.")
    return fname, page(fname, "Lamy special and limited edition release calendar", desc, body,
                       ld=(tracker_page_ld("Lamy special and limited edition release calendar", fname, lamy_lastmod()),
                           crumbs_ld((fname, LAMY_NAV)), items))

# --- Traveler's Company and MIDORI takedown notice ----------------------------------------------------
# Owner-approved wording (Nov 19, 2026, with two lines added Nov 20, 2026).
# Do not edit a word of the earlier paragraphs. The Nov 20 lines are the owner's exact words.
# On the notice pages the bot sentence closes the "why" paragraph. The scalpers
# line is a card after that paragraph and before the newsletter sentence.
# The homepage card is separate and keeps the line as one sentence.
TAKEDOWN_DATE = "2026-11-19"
TAKEDOWN_HEADING = "Why Traveler's Company and MIDORI are gone"
TAKEDOWN_BOTS = "Bots don't wait for our email, they're already running auto-checkout."
TAKEDOWN_SCALPERS_Q = "Want to stop scalpers?"
TAKEDOWN_SCALPERS_ITEMS = ("Purchase limits.", "Real bot protection.", "Fair regional stock.")
TAKEDOWN_SCALPERS_CLOSE = "Not shutting down the little guy."
TAKEDOWN_PULL = "Want to stop scalpers? Purchase limits. Real bot protection. Fair regional stock. Not shutting down the little guy."
TAKEDOWN_NOTICE = (
    "On November 17, 2026, we reached out to Traveler's Company and to MIDORI's parent company, Designphil, through their official contact forms. We asked politely for permission to use their official product photos on our tracker pages.",
    "Two days later, on November 19, TRAVELER'S COMPANY USA replied. They didn't answer our request. Instead they asked us to remove every Traveler's Company and MIDORI product from Stationery Drop Watch, saying Designphil would not approve of them being here. Their reason was that a tracker telling everyone when something is back in stock \"pushes that stock toward resellers,\" and they would rather announce restocks only to their own email list.",
    "We've complied. Every listing, alert and restock email for both brands has stopped.",
    "We think you deserve to know why. Stationery Drop Watch is free, and it exists for regular people who are tired of refreshing shop pages, not for resellers. We never bought, resold or held a single item. We only pointed you to the official shops' own pages, the moment they had stock. " + TAKEDOWN_BOTS,
    "If you'd like restock news for these brands, the only route they've left you is their newsletter.",
)
# Homepage card: the original two phrases, then the Nov 20 lines, all verbatim from TAKEDOWN_NOTICE.
HOME_NOTICE_LINE = ("We asked politely for permission to use their official product photos. "
                    "Instead they asked us to remove every Traveler's Company and MIDORI product. "
                    "Bots don't wait for our email, they're already running auto-checkout. "
                    "Want to stop scalpers? Purchase limits. Real bot protection. Fair regional stock. Not shutting down the little guy.")
TAKEDOWN_DESC = ("On November 19, 2026, TRAVELER'S COMPANY USA asked us to remove every Traveler's Company and MIDORI product. "
                 "We've complied. Here is why.")

def build_takedown_notice(slug, noindex=False):
    """The notice that replaced the Traveler's Company page, the MIDORI page and the Traveler's size guide."""
    fname = slug + "/"
    items = "".join(f"<li>{E(x)}</li>" for x in TAKEDOWN_SCALPERS_ITEMS)
    callout = f'''<aside class="notice-stand" aria-labelledby="stop-scalpers">
  <h2 id="stop-scalpers">{E(TAKEDOWN_SCALPERS_Q)}</h2>
  <ul>{items}</ul>
  <p class="notice-stand-close">{E(TAKEDOWN_SCALPERS_CLOSE)}</p>
</aside>'''
    paras = "\n".join(f"<p>{E(x)}</p>" for x in TAKEDOWN_NOTICE[:4]) + "\n" + callout + "\n" + f"<p>{E(TAKEDOWN_NOTICE[4])}</p>"
    still = " · ".join([f'<a href="{HOBO_TRACKER}">Hobonichi tracker</a>']
                       + [f'<a href="{SECTIONS[k]["slug"]}/">{E(SECTIONS[k]["nav"])}</a>' for k in LIVE]
                       + ([f'<a href="{INK_SLUG}/">{E(INK_NAV)}</a>'] if INK_LIVE else []))
    body = f"""
<article class="prose takedown-notice">
{crumbs((fname, TAKEDOWN_HEADING))}
{eyebrow("Notice", "Nov 19, 2026")}
<h1>{E(TAKEDOWN_HEADING)}</h1>
{paras}
<p class="small section-switch">Still tracked here: {still}.</p>
</article>"""
    return fname, page(fname, TAKEDOWN_HEADING, TAKEDOWN_DESC, body,
                       ld=(crumbs_ld((fname, TAKEDOWN_HEADING)),), og_type="article", noindex=noindex)

def public_stock_changes(history):
    """Project raw history identically for the feed and the early checkpoint guard."""
    events = [project(c, PUBLIC_EVENT) for c in catalog.filter_stock_rows(history, stores)]
    for event in events:
        # Public history uses the display names from the pages. Leave the raw
        # events untouched for identity, queue persistence and final reconciliation.
        if event.get("store") in _STRIP:
            event["store"] = _STRIP[event["store"]]
    return events


# Public site/data/stock.json: the checker's data/stock.json minus fields no page or reader needs.
# Kept: everything the drop-alert routine reads from the LIVE file (status, status_since, checked_at, url,
# label, type, store_id, store, canonical, title, first_seen, price fields, official_note, and "method",
# which the alert gate uses to spot a variant row whose URL lost its ?variant= id). Dropped: the checker's
# per-row error text, its variant counts, and status_held and status_before_gone (the pre-gap status, only while a row is unknown).
# The full file stays in data/ for the build, tests and checker.
def publish_stock_data():
    public = _published_stock if USE_LIVE_TIMES else public_stock(json.loads((ROOT / "data/stock.json").read_text()))
    (SITE / "data/stock.json").write_text(json.dumps(public, indent=1, ensure_ascii=False) + "\n")


def publish_ink_data():
    """Ink status and changes for the drop-alert routine (it reads the LIVE site data): site/data/inks/{stock,changes}.json.

    Active ink stock uses the same eligibility filter as the HTML pages. Pending finds ("hidden": true)
    are never published. Public ink changes keep historical events that are not hidden, including
    listings that later left the catalog; that history is intentional and is not an active listing.
    """
    out = SITE / "data" / "inks"
    out.mkdir(parents=True, exist_ok=True)
    stock_p, changes_p = ROOT / "data/inks/stock.json", ROOT / "data/inks/changes.json"
    if stock_p.exists():
        stock = json.loads(stock_p.read_text())
        products = catalog.filter_ink_rows(stock.get("products") or [], stores, INK_CFG)
        stock = _published_ink if USE_LIVE_TIMES or INK_CARRIED else public_snapshot(stock, products, PUBLIC_INK)
        (out / "stock.json").write_text(json.dumps(stock, indent=1, ensure_ascii=False) + "\n")
    if changes_p.exists():
        # Historical retention: keep non-hidden ink events even if the listing later left the catalog.
        changes = [project(c, PUBLIC_EVENT) for c in json.loads(changes_p.read_text()) if catalog.ink_history_eligible(c)]
        (out / "changes.json").write_text(json.dumps(changes, indent=1, ensure_ascii=False) + "\n")


_SEARCH_TRACKERS = (
    ("h", "Hobonichi", "/" + HOBO_TRACKER),
    ("d", "Dot grid", "/" + DOTGRID_SLUG + "/"),
    ("e", "Everyday notebooks", "/" + EVERYDAY_SLUG + "/"),
    ("f", "Field Notes", "/" + FIELDNOTES_SLUG + "/"),
    ("t", "Tomoe River planners", "/" + TOMOE_SLUG + "/"),
    ("i", "Limited inks", "/" + INK_SLUG + "/"),
)
_SEARCH_SECTION_KEY = {"dotgrid": "d", "everyday": "e", "fieldnotes": "f", "tomoe": "t"}

def _search_key(row):
    """Search bucket for a row: its section's tracker, Hobonichi by default."""
    return _SEARCH_SECTION_KEY.get(section_of(row), "h")
_SEARCH_WORD = re.compile(r"[a-z0-9]+")
_SEARCH_STOP = {"a", "an", "the", "and", "of", "for", "to", "in", "on", "with", "or"}
_SEARCH_BANNED = re.compile(r"midori|designphil|travell?er'?s\s+company", re.I)
_SEARCH_BULLET = re.compile(r"\bbullet\s+journals?\b", re.I)


def _search_public(text):
    """Search copy says dot grid. A maker's own 'Bullet Journal' name is not repeated here."""
    text = _SEARCH_BULLET.sub("dot grid", text or "")
    return re.sub(r"\s{2,}", " ", text).strip()


def _search_fold(text):
    import unicodedata
    text = unicodedata.normalize("NFD", text or "")
    return "".join(c for c in text if unicodedata.category(c) != "Mn").lower()


def _search_extra(name, blobs):
    have = set(_SEARCH_WORD.findall(_search_fold(name)))
    out, seen = [], set()
    for blob in blobs:
        for word in _SEARCH_WORD.findall(_search_fold(blob or "")):
            if len(word) < 2 or word in have or word in seen or word in _SEARCH_STOP:
                continue
            seen.add(word)
            out.append(word)
    return " ".join(out)


def _search_summary(checked):
    """Same sentence as the product page. No checked rows means the listing is link-only."""
    if not checked:
        return "Link only, we don't check stock"
    return count_line(checked).capitalize()


def _search_group(sample):
    for g in GROUPS:
        if g.get("aux"):
            continue
        if g["match"](sample):
            return g
    return None


def lamy_search_item():
    """One homepage search entry for the Lamy release calendar. Pen names, lines and editions are in
    its search words, so 'lamy', 'bog oak' or 'pine' find it. No shops and no stock line: we don't check those links."""
    pens = [p for p in LAMY_CFG.get("pens", []) if not _SEARCH_BANNED.search(p.get("name") or "")]
    if not LAMY_LIVE or not pens:
        return None
    n = len(pens)
    name = "Lamy release calendar"
    blobs = ["Lamy releases", "special limited edition pen pens fountain"]
    for p in pens:
        blobs.extend((p.get("name") or "", p.get("line") or "", p.get("kind") or ""))
    extra = _search_extra(name, blobs)
    extra = " ".join(w for w in extra.split() if w != "bullet" and not _SEARCH_BANNED.search(w))
    item = {"id": "lamy-release-calendar", "n": name, "t": "p",
            "s": f"{n} special and limited edition {'pen' if n == 1 else 'pens'}, no stock checks",
            "u": "/" + LAMY_SLUG + "/", "sh": []}
    if extra:
        item["q"] = extra
    return item


def lamy_pen_search_items():
    """One homepage search entry per pen shown on the Lamy release calendar, linking to that pen's card (#pen-<id>).
    Same pens the page shows (lamy_split). The line under the name is the pen's kind and its date, as on its card."""
    if not LAMY_LIVE:
        return []
    upcoming, newest, older = lamy_split(LAMY_CFG.get("pens", []), lamy_today())
    items = []
    for p in upcoming + newest + older:
        name = _search_public(p.get("name") or "")
        if not name or _SEARCH_BANNED.search(name):
            continue
        if p in upcoming:
            when = ("Release date " + _search_date(p["official_date"])) if p.get("official_date") else "Release date TBA"
        elif p.get("official_date"):
            when = "Released " + _search_date(p["official_date"])
        else:
            when = "First listed " + _search_date(p["first_listed"])
        bits = [x for x in (p.get("kind"), p.get("qty")) if x]
        item = {"id": "lamy-" + p["id"], "n": name, "t": "p", "s": " · ".join(bits + [when]),
                "u": f"/{LAMY_SLUG}/#pen-{p['id']}", "sh": []}
        extra = _search_extra(name, ["Lamy releases", "special limited edition pen pens fountain", p.get("line") or "",
                                     p.get("kind") or "", p.get("qty") or ""])
        extra = " ".join(w for w in extra.split() if w != "bullet" and not _SEARCH_BANNED.search(w))
        if extra:
            item["q"] = extra
        items.append(item)
    return items


def _search_date(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def guide_search_items():
    """One homepage search entry per guide in GUIDES, with its /guides/ blurb as the line under the name."""
    items = []
    for h, t in GUIDES:
        name = _search_public(t)
        blurb = _search_public(guide_blurb(h) if h in GUIDE_BLURBS else "")
        if _SEARCH_BANNED.search(name) or _SEARCH_BANNED.search(blurb):
            continue
        item = {"id": "guide-" + h.strip("/"), "n": name, "t": "g", "s": blurb, "u": "/" + h, "sh": []}
        extra = _search_extra(name, ["guide guides", blurb])
        extra = " ".join(w for w in extra.split() if w != "bullet" and not _SEARCH_BANNED.search(w))
        if extra:
            item["q"] = extra
        items.append(item)
    return items


def _search_anchor(cid):
    return re.sub(r"[^A-Za-z0-9]+", "-", cid).strip("-") or "other"


def search_index():
    """Static homepage index: one record per active canonical item and each live ink.

    Counts use count_line on the listings the destination page shows. Link-only shops are
    searchable and are never included in an in-stock or checked total."""
    from urllib.parse import quote
    names = {s["id"]: s["name"] for s in stores["stores"]}
    canon = {c["id"]: c for c in stores["canonical"]}
    design_by = {design_fname(d): d for d in DESIGNS}
    track = {key: (label, url) for key, label, url in _SEARCH_TRACKERS}

    checked_by = {"h": {}, "d": {}, "e": {}, "f": {}, "t": {}, "i": {}}
    link_by = {"h": {}, "d": {}, "e": {}, "f": {}, "t": {}}

    def stash(bucket, row, link=False):
        dest = link_by if link else checked_by
        dest[bucket].setdefault(row["store_id"], []).append(row)

    for row in stock["products"]:
        stash(_search_key(row), row)
    for row in LINK_ROWS:
        stash(_search_key(row), row, link=True)
    for row in INK_ROWS:
        stash("i", row)

    shop_ids = [s["id"] for s in shops_led(list(stores["stores"]))
                if any(s["id"] in checked_by[key] or s["id"] in link_by.get(key, {}) for key in ("h", "d", "e", "f", "t", "i"))]
    shop_at = {sid: i for i, sid in enumerate(shop_ids)}
    shops = []
    for sid in shop_ids:
        pages = []
        for key in ("h", "d", "e", "f", "t", "i"):
            rows = checked_by[key].get(sid, [])
            links = link_by.get(key, {}).get(sid, [])
            if not rows and not links:
                continue
            _, base = track[key]
            pages.append({"t": key, "u": f"{base}?store={quote(sid)}", "s": _search_summary(rows), "c": len(rows)})
        shops.append({"i": sid, "n": names.get(sid, sid), "p": pages})

    by_canon = {}
    for row in stock["products"]:
        cid = row.get("canonical")
        if cid:
            by_canon.setdefault(cid, {"checked": [], "link": []})["checked"].append(row)
    for row in LINK_ROWS:
        cid = row.get("canonical")
        if cid:
            by_canon.setdefault(cid, {"checked": [], "link": []})["link"].append(row)
    order = [c["id"] for c in stores["canonical"] if c["id"] in by_canon]
    order += [cid for cid in by_canon if cid not in order]

    def shop_refs(rows):
        refs, seen = [], set()
        for row in rows:
            sid = row["store_id"]
            if sid in shop_at and sid not in seen:
                seen.add(sid)
                refs.append(shop_at[sid])
        return refs

    def search_fields(name, key, refs):
        # app.js itemHay already indexes these fields. Keep only extra
        # search words in q, leaving room for longer availability summaries.
        return " ".join([name, track[key][0], *(shops[i]["n"] for i in refs)])

    items = []
    for cid in order:
        bucket = by_canon[cid]
        checked, links = bucket["checked"], bucket["link"]
        sample = (checked or links)[0]
        label = canon.get(cid, {}).get("label") or sample.get("label") or cid
        if _SEARCH_BANNED.search(label) or _SEARCH_BANNED.search(cid):
            continue
        group = _search_group(sample)
        fname = design_page_for(checked or links)
        design = design_by.get(fname) if fname else None
        if design:
            page_rows = design_listings(design)
            # The design page's stock line counts every checked listing on that page, including a
            # sibling canonical that shares the page. Link-only pages have no checked total.
            summary = count_line(page_rows).capitalize() if page_rows else "Link only, we don't check stock"
            url = "/" + design_fname(design)
        elif group:
            summary = _search_summary(checked)
            url = f"/{group['slug']}/#{_search_anchor(cid)}"
        else:
            key = _search_key(sample)
            summary = _search_summary(checked)
            url = f"{track[key][1]}?product={quote(cid)}#tracker"
        if design:
            name = design["name"]
            short = (group or {}).get("short") or ""
            if group and g_sec(group) == "hobonichi" and short and short.lower() not in _search_public(name).lower():
                name = f"{short} · {name}"
        else:
            name = label
        name = _search_public(name)
        if _SEARCH_BANNED.search(name) or _SEARCH_BANNED.search(url):
            continue
        blobs = [_search_public(label), sample.get("type") or ""]
        if design:
            blobs.append(design.get("full") or "")
        if group:
            blobs.extend((group.get("short") or "", group.get("product") or ""))
        blobs.extend(listing_size(p) for p in checked + links)
        blobs.extend(listing_language(p) for p in checked + links)
        blobs.extend(sorted({(p.get("label") or "") for p in checked + links}))
        refs = shop_refs(checked + links)
        key = _search_key(sample)
        extra = _search_extra(search_fields(name, key, refs), blobs)
        extra = " ".join(w for w in extra.split() if w != "bullet" and not _SEARCH_BANNED.search(w))
        item = {"id": cid, "n": name, "t": key, "s": summary, "u": url, "sh": refs}
        if extra:
            item["q"] = extra
        items.append(item)

    if INK_LIVE:
        brands = {key: info.get("name") or "" for key, info in INK_CFG.get("brands", {}).items()}
        for ink in INK_CFG["inks"]:
            if ink["id"] in INK_RETIRED:
                continue
            rows = [r for r in INK_ROWS if r["ink_id"] == ink["id"]]
            if not rows or _SEARCH_BANNED.search(ink.get("name") or ""):
                continue
            colors = sorted({r.get("color") or "" for r in rows if r.get("color")})
            refs = shop_refs(rows)
            fields = search_fields(ink["name"], "i", refs)
            extra = _search_extra(fields, [_search_public(ink.get("kind") or ""), _search_public(ink.get("note") or ""),
                                           brands.get(ink.get("brand"), ""), *colors])
            extra = " ".join(w for w in extra.split() if w != "bullet" and not _SEARCH_BANNED.search(w))
            item = {"id": ink["id"], "n": _search_public(ink["name"]), "t": "i", "s": count_line(rows).capitalize(),
                    "u": f"/{INK_SLUG}/#ink-{ink['id']}", "sh": refs}
            if extra:
                item["q"] = extra
            items.append(item)

    trackers = {key: {"l": track[key][0], "u": track[key][1]} for key in
                [key for key, _, _ in _SEARCH_TRACKERS if (key != "i" or INK_LIVE) and (key != "e" or "everyday" in LIVE) and (key != "f" or "fieldnotes" in LIVE) and (key != "t" or "tomoe" in LIVE)]}
    lamy = lamy_search_item()
    if lamy:
        # Not a tracker: "p" only gives the result its tag ("Lamy releases") and the Enter-key page.
        trackers["p"] = {"l": LAMY_NAV, "u": "/" + LAMY_SLUG + "/"}
        items.append(lamy)
        items.extend(lamy_pen_search_items())
    guides = guide_search_items()
    if guides:
        # Not a tracker either: "g" gives guide results their tag ("Guides").
        trackers["g"] = {"l": "Guides", "u": "/guides/"}
        items.extend(guides)
    for item in items:
        item["u"] = safe_href(item["u"], "search item " + str(item.get("id")))
    for shop in shops:
        for page in shop.get("p", []):
            page["u"] = safe_href(page["u"], "search shop " + str(shop.get("i")))
    for tr in trackers.values():
        tr["u"] = safe_href(tr["u"], "search tracker")
    return {
        "trackers": trackers,
        "shops": shops,
        "items": items,
    }


SLASH_REDIRECT_BEGIN = "# BEGIN trailing-slash 301s (generated by scripts/build_site.py)"
SLASH_REDIRECT_END = "# END trailing-slash 301s"
REDIRECTS_PATH = ROOT / "cloudflare" / "_redirects"

def handwritten_redirects(text):
    """The hand-written rules, without the generated trailing-slash block."""
    if SLASH_REDIRECT_BEGIN in text:
        text = text.split(SLASH_REDIRECT_BEGIN, 1)[0]
    return text.rstrip() + "\n"

def parse_redirect_rules(text):
    rules = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        src, dst, code = line.split()
        rules[src] = (dst, code)
    return rules

def trailing_slash_pairs(site_dir=None, handwritten=None):
    """301 each real page's slashless URL to its slash URL.

    Cloudflare Pages already 308s a directory index the same way (auto-trailing-slash).
    A 301 in the same direction replaces that hop. The reverse (slash to slashless) and a
    splat (/* /:splat/) both loop with that 308, so neither is emitted. A path that already
    301s somewhere else stays one hop and is left out. Redirect stubs (meta refresh) are
    those paths, so they are skipped too."""
    site_dir = SITE if site_dir is None else site_dir
    if handwritten is None:
        handwritten = handwritten_redirects(REDIRECTS_PATH.read_text(encoding="utf-8"))
    taken = set(parse_redirect_rules(handwritten))
    pairs = []
    for index in sorted(site_dir.rglob("index.html")):
        if 'http-equiv="refresh"' in index.read_text(encoding="utf-8")[:800]:
            continue
        rel = index.parent.relative_to(site_dir).as_posix()
        if rel in (".", ""):
            continue
        src = "/" + rel
        if src in taken:
            continue
        pairs.append((src, src + "/"))
    return pairs

def render_redirects(handwritten, pairs):
    lines = [
        SLASH_REDIRECT_BEGIN,
        "# Pages 308s a directory URL with no slash to the slash form (auto-trailing-slash).",
        "# These 301s point the same way, so they replace that hop and do not loop.",
        "# Do not reverse them (slash to slashless) and do not use a splat: both loop with Pages.",
        "# A path that already 301s somewhere else stays one hop and is not listed here.",
    ]
    lines.extend(f"{src}  {dst}  301" for src, dst in pairs)
    lines.append(SLASH_REDIRECT_END)
    return handwritten.rstrip() + "\n\n" + "\n".join(lines) + "\n"

def sync_trailing_slash_redirects():
    raw = REDIRECTS_PATH.read_text(encoding="utf-8")
    hand = handwritten_redirects(raw)
    text = render_redirects(hand, trailing_slash_pairs(handwritten=hand))
    if text != raw:
        REDIRECTS_PATH.write_text(text, encoding="utf-8")
    return text

def main():
    require_dmca_secrets()
    write_canonical_allowlist()
    if shop_preview() and SITE.resolve() == (ROOT / "site").resolve():
        raise SystemExit("Refusing to write a shop preview into site/. Set DROPWATCH_SITE_OUT to another directory.")
    if OG_SHOPS is not None and OG_SHOPS != N_STORES:
        print(f"WARNING: og-image.png says {OG_SHOPS} shops but we check {N_STORES}; re-run scripts/brand/make_og.py")
    (SITE / "data").mkdir(parents=True, exist_ok=True)
    publish_stock_data()
    (SITE / "data" / "search-index.json").write_text(
        json.dumps(search_index(), ensure_ascii=False, separators=(",", ":")) + "\n")
    # Published feed: same active filtering as the pages (takedowns, untracked URLs, link-only shops).
    # data/changes.json keeps the checker's full history; this public copy is the active feed.
    raw_changes = json.loads((ROOT / "data/changes.json").read_text())
    (SITE / "data/changes.json").write_text(json.dumps(public_stock_changes(raw_changes), indent=1, ensure_ascii=False))
    publish_ink_data()
    remove_old_tracker_exports()
    (SITE / "index.html").write_text(build_index())
    (SITE / HOBO_TRACKER).mkdir(parents=True, exist_ok=True)
    (SITE / HOBO_TRACKER / "index.html").write_text(build_hobo_tracker())
    tdir = SITE / TRACKER_DATA_DIR
    tdir.mkdir(parents=True, exist_ok=True)
    for old in tdir.glob("*.json"):  # only the files the pages built this run point at
        if f"{TRACKER_DATA_DIR}/{old.name}" not in TRACKER_DATA_FILES:
            old.unlink()
    for rel, text in TRACKER_DATA_FILES.items():
        (SITE / rel).write_text(text)
    for fname, doc in (("hobonichi-2027/", build_hobonichi()), ("about/", build_about()), ("privacy/", build_privacy()), ("terms/", build_terms()), ("transparency/", build_transparency())):
        (SITE / fname).mkdir(parents=True, exist_ok=True)
        (SITE / fname / "index.html").write_text(doc)
    _fs_fname, _fs_doc = build_for_shops()
    (SITE / _fs_fname).mkdir(parents=True, exist_ok=True)
    (SITE / _fs_fname / "index.html").write_text(_fs_doc)
    _tpt_fname, _tpt_doc = build_tpt_page()
    (SITE / _tpt_fname).mkdir(parents=True, exist_ok=True)
    (SITE / _tpt_fname / "index.html").write_text(_tpt_doc)
    for _book in BOOK_PAGES:
        _b_fname, _b_doc = build_book_page(_book)
        (SITE / _b_fname).mkdir(parents=True, exist_ok=True)
        (SITE / _b_fname / "index.html").write_text(_b_doc)
    for flat in LEGACY_FLAT_PAGES:  # pre-Nov-21 flat files; /x.html now 301s to /x/ (cloudflare/_redirects)
        (SITE / flat).unlink(missing_ok=True)
    (SITE / "404.html").write_text(build_404())
    for g in GROUPS:
        fname, doc = build_group(g)
        check_none_claim(fname, doc)
        (SITE / fname).mkdir(parents=True, exist_ok=True)
        (SITE / fname / "index.html").write_text(doc)
    if "everyday" in LIVE:
        for fname, doc in build_everyday_brand_pages():
            check_none_claim(fname, doc)
            (SITE / fname).mkdir(parents=True, exist_ok=True)
            (SITE / fname / "index.html").write_text(doc)
    for d in DESIGNS:
        fname, doc = build_design(d)
        check_none_claim(fname, doc)
        (SITE / fname).mkdir(parents=True, exist_ok=True)
        (SITE / fname / "index.html").write_text(doc)
    if INK_LIVE:
        fname, doc = build_inks()
        check_none_claim(fname, doc)
        (SITE / fname).mkdir(parents=True, exist_ok=True)
        (SITE / fname / "index.html").write_text(doc)
        for fname, doc in build_ink_brand_pages():
            check_none_claim(fname, doc)
            (SITE / fname).mkdir(parents=True, exist_ok=True)
            (SITE / fname / "index.html").write_text(doc)
    if LAMY_LIVE:
        fname, doc = build_lamy()
        (SITE / fname).mkdir(parents=True, exist_ok=True)
        (SITE / fname / "index.html").write_text(doc)
    for build in (build_where_to_buy, build_vs, build_january_april, build_japanese_edition, build_dotgrid_guide, build_gift_guide, build_inkvent, build_christmas_cutoffs, build_field_notes_guide, build_adhd_guide, build_after_christmas_watch, build_guides_index, build_reports_index, build_report_november, build_shop, build_follow, build_contact, build_sold_out):
        fname, doc = build()
        (SITE / fname).mkdir(parents=True, exist_ok=True)
        (SITE / fname / "index.html").write_text(doc)
    for slug, hide in ((TN_SLUG, False),):
        fname, doc = build_takedown_notice(slug, noindex=hide)
        for old in SITE.joinpath(slug).glob("*/index.html"):  # old item pages; REDIRECTS rewrites the ones it knows
            old.unlink()
        (SITE / fname).mkdir(parents=True, exist_ok=True)
        (SITE / fname / "index.html").write_text(doc)
    for gone in GONE_PATHS:  # no file is left behind for a 410 path (the middleware answers before assets)
        shutil.rmtree(SITE / gone, ignore_errors=True)
    for old, new in REDIRECTS.items():
        (SITE / old).mkdir(parents=True, exist_ok=True)
        (SITE / old / "index.html").write_text(redirect_page(new))
    (SITE / "sitemap.xml").write_text(build_sitemap())
    (SITE / "robots.txt").write_text(ROBOTS)
    (SITE / "llms.txt").write_text(build_llms_txt())
    # No site/CNAME: Cloudflare Pages ignores it, and the file was only a public leftover (audit Nov 29, 2026).
    (SITE / "CNAME").unlink(missing_ok=True)
    for html_path in SITE.rglob("*.html"):
        guard_release(str(html_path.relative_to(SITE)), html_path.read_text())
    state = "preview" if shop_preview() else ("listed" if any(e.get("kind") == "insert" and etsy_listing_url(e) for e in SHOP_ETSY) else "gated")
    if not shop_preview() and SITE.resolve() == (ROOT / "site").resolve():
        sync_trailing_slash_redirects()
    print("shop release gate:", state)
    print("built", sorted(str(p.relative_to(SITE)) for p in SITE.rglob("*.html")), "+ sitemap.xml, robots.txt, llms.txt")

if __name__ == "__main__":
    main()
