/** PR 3: per-listing filter matching, draft watchlist storage, and Just restocked preview. */
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const APP = fs.readFileSync(path.join(ROOT, "site/assets/app.js"), "utf8");
const HOME = fs.readFileSync(path.join(ROOT, "site/index.html"), "utf8");

function fail(name, detail) {
  console.error("FAIL " + name + (detail ? " — " + detail : ""));
  process.exitCode = 1;
}
function ok(name) {
  console.log("ok  " + name);
}

function loadApp(justFeed) {
  const events = new EventTarget();
  const store = {};
  const document = {
    getElementById: () => null,
    querySelector: selector => selector === ".just-restocks" ? justFeed : null,
    querySelectorAll: () => [],
    addEventListener() {},
    documentElement: { style: { setProperty() {} } },
    body: { insertBefore() {}, firstChild: null },
    createElement: () => ({ style: {}, setAttribute() {}, append() {}, addEventListener() {} }),
  };
  const context = {
    document,
    location: { pathname: "/", search: "", hash: "", href: "", replace() {} },
    history: { replaceState() {}, pushState() {} },
    URLSearchParams,
    fetch: async () => ({ ok: false }),
    console,
    setTimeout,
    clearTimeout,
    addEventListener: events.addEventListener.bind(events),
    dispatchEvent: events.dispatchEvent.bind(events),
    matchMedia() { return { matches: false }; },
    localStorage: {
      getItem: (k) => (k in store ? store[k] : null),
      setItem: (k, v) => { store[k] = String(v); },
      removeItem: (k) => { delete store[k]; },
    },
    requestAnimationFrame: (fn) => { fn(); return 1; },
  };
  context.window = context;
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(APP, context);
  return context;
}

// Supply the feed before app.js runs so it registers its real change and hash handlers.
function classList() {
  const names = new Set();
  return {
    add: name => names.add(name),
    remove: name => names.delete(name),
    contains: name => names.has(name),
    toggle: (name, on) => on ? names.add(name) : names.delete(name),
  };
}
const inStock = new EventTarget();
inStock.checked = false;
const items = ["sold_out", "sold_out", "unknown", "in_stock"].map(status => ({
  getAttribute: name => name === "data-now" ? status : null,
  classList: classList(),
}));
const feed = {
  classList: classList(),
  querySelector: selector => selector === ".restock-in" ? inStock : null,
  querySelectorAll(selector) {
    if (selector === ".feed-item") return items;
    if (selector === "input[name='hub-restocks-view']") return [inStock];
    return [];
  },
};
const ctx = loadApp(feed);
const F = ctx.DropWatchFilters;
if (!F) {
  fail("exports DropWatchFilters");
} else {
  ok("exports DropWatchFilters");
}

const mixed = [
  { s: "buchan", st: "sold_out", c: "CA", z: "A5", l: "", n: "Buchan's", q: "Fox Red ruled" },
  { s: "cultpens", st: "in_stock", c: "UK", z: "A5", l: "", n: "Cult Pens", q: "Fox Red ruled" },
  { s: "bosc", st: "in_stock", c: "US", z: "A5", l: "", n: "Bosc", q: "Black ruled" },
];

if (F.cardMatches(mixed, { store: "buchan", status: "in_stock" })) {
  fail("buchan sold-out does not match in_stock", JSON.stringify(mixed));
} else {
  ok("buchan sold-out does not match in_stock");
}
if (!F.cardMatches(mixed, { store: "buchan", status: "sold_out" })) {
  fail("buchan sold-out matches store+sold_out");
} else {
  ok("buchan sold-out matches store+sold_out");
}
if (!F.cardMatches(mixed, { store: "cultpens", status: "in_stock", country: "UK" })) {
  fail("cult pens in stock UK matches");
} else {
  ok("cult pens in stock UK matches");
}
if (F.cardMatches(mixed, { store: "cultpens", status: "sold_out" })) {
  fail("cult pens is not sold out");
} else {
  ok("cult pens is not sold out");
}

// Compare the shipped matcher with an independent set of actual shop/status
// pairs for every generated card, including combinations that must be hidden.
for (const slug of ["everyday-notebooks", "dot-grid-journal-restock-tracker", "limited-edition-fountain-pen-ink"]) {
  const doc = fs.readFileSync(path.join(ROOT, "site", slug, "index.html"), "utf8");
  const cards = [...doc.matchAll(/data-listing-facets="([^"]+)"/g)];
  assert.ok(cards.length, slug);
  for (const [, raw] of cards) {
    const rows = F.parseFacets(raw.replaceAll("&quot;", '"'));
    const pairs = new Set(rows.map(row => row.s + "|" + row.st));
    const stores = new Set(rows.map(row => row.s));
    assert.ok(stores.size, slug);
    for (const store of stores) {
      for (const status of ["in_stock", "sold_out", "preorder", "coming_soon", "unknown", "gone_confirmed", "link_only"]) {
        assert.equal(F.cardMatches(rows, { store, status }), pairs.has(store + "|" + status),
          slug + " " + store + " " + status);
      }
    }
  }
  ok(slug + " checked " + cards.length + " filter payloads");
}

const parsed = F.parseFacets(JSON.stringify(mixed));
if (parsed.length !== 3) fail("parseFacets", String(parsed.length));
else ok("parseFacets");

if (!APP.includes("sdw-draft-watchlist") || APP.includes("localStorage.setItem(\"email")) {
  fail("draft watchlist stays off email storage");
} else {
  ok("draft watchlist stays off email storage");
}

function visibleRows() {
  return items.flatMap((item, i) => item.classList.contains("just-over") ? [] : [i + 1]);
}
assert.ok(feed.classList.contains("just-ready"), "preview initialized");
assert.deepEqual(visibleRows(), [1, 2, 3], "All previews the first three rows");
inStock.checked = true;
inStock.dispatchEvent(new Event("change"));
assert.deepEqual(visibleRows(), [4], "In stock now finds matches below the first three rows");
inStock.checked = false;
inStock.dispatchEvent(new Event("change"));
assert.deepEqual(visibleRows(), [1, 2, 3], "All restores the preview");
ctx.location.hash = "#restocked-all";
ctx.dispatchEvent(new Event("hashchange"));
assert.deepEqual(visibleRows(), [1, 2, 3, 4], "See all reveals every row");
ok("just restocked preview filters before limiting and expands on demand");

const liveItems = [...HOME.matchAll(/<li class="feed-item just-item"[^>]*data-now="([^"]+)"/g)].map(m => m[1]);
if (!HOME.includes("Just restocked")) fail("homepage keeps the Just restocked section");
else if (liveItems.length === 0 && !/Nothing new/.test(HOME)) fail("empty homepage restock feed names the empty state");
else ok("homepage just-restocked order recorded: " + liveItems.slice(0, 6).join(","));

if (!APP.includes("Alerts still need setup") || !APP.includes("Add to watchlist")) {
  fail("watchlist copy");
} else {
  ok("watchlist copy");
}

if (APP.includes("empty.innerHTML") || !APP.includes("empty.replaceChildren()")) {
  fail("empty filter state writes search text as text, not HTML");
} else {
  ok("empty filter state writes search text as text, not HTML");
}

const atlas = [
  { s: "atlas", st: "in_stock", n: "Atlas Stationers" },
  { s: "atlas", st: "sold_out", n: "Atlas Stationers" },
  { s: "atlas", st: "in_stock", n: "Atlas Stationers" },
  { s: "goulet", st: "in_stock", n: "The Goulet Pen Company" },
];
const matchedAtlas = F.matchingListings(atlas, { store: "atlas", status: "in_stock" });
if (F.distinctShopIds(matchedAtlas).length !== 1 || matchedAtlas.length !== 2) {
  fail("store filter counts distinct shops separately from listings", JSON.stringify(matchedAtlas));
} else {
  ok("store filter counts distinct shops separately from listings");
}
const atlasCopy = F.filteredCardCopy(atlas, matchedAtlas, { store: "atlas", status: "in_stock" });
if (!/Atlas Stationers/.test(atlasCopy) || !/2 of 3 listings in stock/.test(atlasCopy) || !/All shops/.test(atlasCopy) || /2 matching shops/.test(atlasCopy)) {
  fail("store filter tally uses that shop listing count", atlasCopy);
} else {
  ok("store filter tally uses that shop listing count");
}
if (APP.includes("Hide the other inks") || APP.includes('card.hidden = !hit')) {
  fail("ink tracker no longer has a second visibility pass");
} else {
  ok("ink tracker no longer has a second visibility pass");
}

// Retired listings stay discoverable but never inflate an availability denominator.
const available = {s:"paper", st:"in_stock", n:"Paper"};
const removed = {s:"paper", st:"gone_confirmed", n:"Paper"};
const withRemoved = [available, removed, {s:"link", st:"link_only"}];
assert.equal(F.listingTallyCopy(withRemoved, "in_stock"), "1 of 1 listing in stock · 1 listing unavailable");
assert.equal(F.listingTallyCopy([{st:"unknown", gc:true}], ""), "1 listing unavailable");
assert.equal(F.listingTallyCopy([removed, removed], ""), "2 listings unavailable");
const counts = F.filteredCardParts(withRemoved, [available], {store:"paper", status:"in_stock"});
assert.match(counts.primary, /1 of 1 listing in stock · 1 listing unavailable/);
assert.match(counts.secondary, /1 of 1 listing in stock or on preorder · 1 listing unavailable/);
assert.match(F.filteredCardParts(withRemoved, [removed], {status:"gone_confirmed"}).primary, /1 unavailable listing/);
assert.match(F.listingTallyCopy([available, {st:"unknown"}], ""), /1 of 2 listings/);
ok("filtered totals distinguish unavailable listings from temporary errors and link-only shops");
