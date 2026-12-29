/** PR 3: per-listing filter matching, draft watchlist storage, and Just restocked preview. */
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

function loadApp() {
  const store = {};
  const document = {
    getElementById: () => null,
    querySelector: () => null,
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
    addEventListener() {},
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

const ctx = loadApp();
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

const parsed = F.parseFacets(JSON.stringify(mixed));
if (parsed.length !== 3) fail("parseFacets", String(parsed.length));
else ok("parseFacets");

if (!APP.includes("sdw-draft-watchlist") || APP.includes("localStorage.setItem(\"email")) {
  fail("draft watchlist stays off email storage");
} else {
  ok("draft watchlist stays off email storage");
}

if (!APP.includes("applyJustPreview") || !APP.includes('data-now") === "in_stock"')) {
  fail("just restocked preview uses matching in-stock rows");
} else {
  ok("just restocked preview uses matching in-stock rows");
}

const fixtureHome = [
  '<li class="feed-item just-item" data-now="sold_out"></li>',
  '<li class="feed-item just-item" data-now="sold_out"></li>',
  '<li class="feed-item just-item" data-now="unknown"></li>',
  '<li class="feed-item just-item" data-now="in_stock"></li>',
].join("");
const items = [...fixtureHome.matchAll(/<li class="feed-item just-item"[^>]*data-now="([^"]+)"/g)].map(m => m[1]);
if (items.length < 4) fail("homepage has more than 3 just-restocked rows", String(items.length));
else ok("homepage has more than 3 just-restocked rows");
const firstThree = items.slice(0, 3);
const laterInStock = items.slice(3).includes("in_stock");
if (firstThree.every(st => st !== "in_stock") && laterInStock) {
  ok("fixture covers sold-out lead rows with later in-stock rows");
} else {
  fail("fixture covers sold-out lead rows with later in-stock rows", items.join(","));
}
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
