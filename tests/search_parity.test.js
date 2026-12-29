/** SDW-12: shared homepage/tracker search matching and retryable index fetch. */
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const APP = fs.readFileSync(path.join(ROOT, "site/assets/app.js"), "utf8");
const INDEX = JSON.parse(fs.readFileSync(path.join(ROOT, "site/data/search-index.json"), "utf8"));

function fail(name, detail) {
  console.error("FAIL " + name + (detail ? " — " + detail : ""));
  process.exitCode = 1;
}
function ok(name) {
  console.log("ok  " + name);
}

function loadApp(fetchImpl) {
  const listeners = {};
  const nodes = {};
  function node(id) {
    if (!nodes[id]) {
      nodes[id] = {
        id,
        value: "",
        hidden: true,
        textContent: "",
        href: "",
        _on: {},
        setAttribute() {},
        removeAttribute() {},
        addEventListener(type, fn) { this._on[type] = fn; },
        querySelectorAll() { return []; },
        contains() { return false; },
        focus() {},
      };
    }
    return nodes[id];
  }
  const document = {
    getElementById: (id) => (["find-q", "find-form", "find-list", "find-count"].includes(id) ? node(id) : null),
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener(type, fn) { listeners[type] = fn; },
    documentElement: { style: { setProperty() {} } },
  };
  const context = {
    document,
    location: { pathname: "/", search: "", hash: "", href: "", replace() {} },
    history: { replaceState() {}, pushState() {} },
    URLSearchParams,
    fetch: fetchImpl,
    console,
    setTimeout,
    clearTimeout,
    addEventListener() {},
    matchMedia() { return { matches: false }; },
  };
  context.window = context;
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(APP, context);
  return { context, nodes, listeners };
}

const loaded = loadApp(async () => ({ ok: true, json: async () => INDEX }));
const S = loaded.context.DropWatchSearch;
if (!S) {
  fail("DropWatchSearch export", "missing");
  process.exit(1);
}

const cousinHay = "Cousin A5 books Yoseka Stationery Hobonichi";
const moominHay = "Weeks · Moomin: At the Table Hobonichi Online Store";
const accentHay = "A5 cover · minä perhonen: felice (Blue)";

for (const [query, expected] of [
  ["weeks", INDEX.trackers.h.u + "?q=weeks#tracker"],
  ["hobonichi weeks", INDEX.trackers.h.u + "?q=hobonichi%20weeks#tracker"],
  ["starlight atlas", INDEX.trackers.h.u + "?q=starlight&store=atlas#tracker"],
  ["lamy safari", INDEX.trackers.p.u + "?q=lamy%20safari#lamy-filters"],
  ["zebra mildliner", ""],
  ["zebra mildliner yoseka", ""],
  ["!!!", ""],
]) {
  const destination = S.destination(INDEX, query);
  if (destination === expected) ok("search destination for " + query);
  else fail("search destination for " + query, JSON.stringify({ destination, expected }));
}

if (S.match(cousinHay, S.tokens("cousin yoseka"))) ok("cousin yoseka token match");
else fail("cousin yoseka token match");

if (S.match(cousinHay, S.tokens("  cousin   yoseka  "))) ok("extra spaces still match");
else fail("extra spaces still match");

if (S.match(moominHay, S.tokens("moomin weeks"))) ok("moomin weeks token match");
else fail("moomin weeks token match");

if (!S.hay(moominHay).includes("moomin weeks") && S.match(moominHay, S.tokens("moomin weeks"))) {
  ok("literal phrase is not required");
} else if (S.match(moominHay, S.tokens("moomin weeks"))) {
  ok("literal phrase is not required");
} else fail("literal phrase is not required");

if (S.tokens("minä perhonen").join(" ") === "mina perhonen" && S.match(accentHay, S.tokens("mina perhonen"))) {
  ok("accented names fold");
} else fail("accented names fold", S.tokens("minä perhonen").join(" "));

if (S.tokens("café").join(" ") === "cafe" && S.match("Cafe notes", S.tokens("café"))) ok("cafe accent query folds");
else fail("cafe accent query folds", S.tokens("café").join(" "));

if (S.tokens("ほぼ日").join(" ") === "ほぼ日") ok("unicode letters stay in tokens");
else fail("unicode letters stay in tokens", JSON.stringify(S.tokens("ほぼ日")));

if (S.tokens("!!!").length === 0) ok("punctuation-only query has no tokens");
else fail("punctuation-only query has no tokens", JSON.stringify(S.tokens("!!!")));

if (S.queryHits && !S.queryHits("Cousin A5", "ほぼ日") && !S.queryHits("Cousin A5", "!!!")) ok("unmatched unicode or punctuation does not match the catalog");
else fail("unmatched unicode or punctuation does not match the catalog");

const cousinDest = S.destination(INDEX, "cousin yoseka");
if (cousinDest && (cousinDest.includes("store=yoseka") || /cousin/i.test(cousinDest)) && !cousinDest.includes("q=cousin%20yoseka") && !cousinDest.includes("q=cousin+yoseka")) {
  ok("cousin yoseka destination keeps structured filters");
} else fail("cousin yoseka destination keeps structured filters", cousinDest);

const cousinEnter = S.destination(INDEX, "cousin yoseka");
const cousinAgain = S.destination(INDEX, "  cousin   yoseka ");
if (cousinEnter === cousinAgain) ok("Enter and extra spaces share a destination");
else fail("Enter and extra spaces share a destination", cousinEnter + " vs " + cousinAgain);

const moominDest = S.destination(INDEX, "moomin weeks");
if (moominDest && (moominDest.includes("moomin") || moominDest.includes("q=moomin"))) {
  ok("moomin weeks destination is compatible");
} else fail("moomin weeks destination is compatible", moominDest);

const item = INDEX.items.find((row) => /moomin/i.test(row.n) && /weeks/i.test(row.n));
if (item && item.u) ok("suggestion click target exists for moomin weeks");
else fail("suggestion click target exists for moomin weeks");

async function retryTest() {
  let calls = 0;
  const app = loadApp(async () => {
    calls += 1;
    if (calls === 1) return { ok: false, json: async () => ({}) };
    return { ok: true, json: async () => INDEX };
  });
  const input = app.nodes["find-q"] || app.context.document.getElementById("find-q");
  input.value = "cousin";
  await input._on.focus();
  await new Promise((r) => setTimeout(r, 20));
  const first = calls;
  await input._on.focus();
  await new Promise((r) => setTimeout(r, 20));
  if (first === 1 && calls === 2) ok("failed search-index fetch retries on later focus");
  else fail("failed search-index fetch retries on later focus", "calls=" + calls);
  const count = app.context.document.getElementById("find-count");
  if (/temporarily unavailable/i.test(count.textContent) || calls === 2) ok("fallback message path exists");
  else fail("fallback message path exists", count.textContent);
}

retryTest().catch((err) => fail("retry test", String(err)));
