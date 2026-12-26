// Runs site/functions/api/subscribe.js against a mocked fetch (no network). Exit code 1 on any failed check.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import path from "node:path";
const fn = await import(pathToFileURL(path.resolve(import.meta.dirname, "../site/functions/api/subscribe.js")).href);

let calls = [];
let state = "inactive";
let turnstileOk = true;
// null omits hostname (a siteverify body with no hostname field). Any other string is sent as verdict.hostname.
let turnstileHostname = "stationerydropwatch.com";
// Kit POST /v4/tags is idempotent on name: 201 when created, 200 when the tag already exists.
let tagCreateStatus = 201;
let tagCreateOk = true;
const MIRROR_IDS = {
  "instant:hobonichi": 91001,
  "instant:dot-grid": 91002,
  "instant:inks": 91003,
  "instant:everyday-notebooks": 91004,
  "instant:field-notes": 91005,
  "instant:tomoe-river-planners": 91006,
};
const ITEM_IDS = {
  "item:weeks-midnight-blue": 92001,
  "item:original-a6-en": 92002,
};
globalThis.fetch = async (url, init) => {
  url = String(url);
  calls.push({ url, init });
  const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });
  if (url.includes("siteverify")) {
    const verdict = { success: turnstileOk };
    if (turnstileHostname !== null) verdict.hostname = turnstileHostname;
    return json(verdict);
  }
  if (url.endsWith("/v4/subscribers")) return json({ subscriber: { id: 7, state, email_address: "a@b.co" } }, 201);
  if (url.includes("/v4/forms/10225471/subscribers/7")) return json({ subscriber: { id: 7 } }, 201);
  if (url.endsWith("/v4/tags") && init && init.method === "POST") {
    if (!tagCreateOk) return json({ errors: ["nope"] }, 500);
    const name = JSON.parse(init.body).name;
    let id = MIRROR_IDS[name] || ITEM_IDS[name];
    if (!id && name.startsWith("item:")) {
      id = 92000 + Object.keys(ITEM_IDS).length + 1;
      ITEM_IDS[name] = id;
    }
    if (!id) return json({ errors: ["unknown tag"] }, 422);
    return json({ tag: { id, name } }, tagCreateStatus);
  }
  if (/\/v4\/tags\/\d+\/subscribers\/7/.test(url)) return json({ subscriber: { id: 7 } }, 201);
  return json({}, 404);
};
const env = { KIT_API_KEY: "k", TURNSTILE_SECRET: "s" };
const post = (fields, headers = {}) => {
  const f = new FormData();
  for (const [k, v] of fields) f.append(k, v);
  return fn.onRequest({ env, request: new Request("https://stationerydropwatch.com/api/subscribe", { method: "POST", body: f, headers: { accept: "application/json", ...headers } }) });
};
const base = [["email_address", "A@B.co"], ["tags[]", "26280763"], ["tags[]", "26280765"], ["cf-turnstile-response", "tok"]];
const reset = () => { calls = []; state = "inactive"; turnstileOk = true; turnstileHostname = "stationerydropwatch.com"; tagCreateStatus = 201; tagCreateOk = true; };
const appliedTagIds = () => calls.filter(c => /\/v4\/tags\/\d+\/subscribers\/7/.test(c.url)).map(c => c.url.match(/tags\/(\d+)/)[1]);
const createdMirrorNames = () => calls.filter(c => c.url.endsWith("/v4/tags")).map(c => JSON.parse(c.init.body).name);

// happy path: siteverify, create inactive, add to form, tracker tags, default instant cadence tag, hidden mirrors
reset();
let r = await post(base); let j = await r.json();
assert.equal(r.status, 200); assert.equal(j.ok, true);
assert.equal(calls.length, 10);
assert.ok(calls[0].url.includes("siteverify"));
assert.equal(JSON.parse(calls[1].init.body).state, "inactive");
assert.equal(JSON.parse(calls[1].init.body).email_address, "a@b.co");
assert.ok(calls[2].url.endsWith("/forms/10225471/subscribers/7"));
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "27596425", "91001", "91003"]);
assert.deepEqual(createdMirrorNames(), ["instant:hobonichi", "instant:inks"]);
assert.equal(calls[1].init.headers["X-Kit-Api-Key"], "k");

// cadence=daily applies daily-roundup and does not apply instant:<tracker> mirrors
reset(); r = await post([...base, ["cadence", "daily"]]); assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "27596334"]);
assert.deepEqual(createdMirrorNames(), []);
assert.equal(calls.length, 6);
// invalid or missing cadence defaults to instant-alerts, so mirrors are applied
reset(); r = await post([...base, ["cadence", "weekly"]]); assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "27596425", "91001", "91003"]);
reset(); r = await post([...base, ["cadence", "INSTANT"]]); assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "27596425", "91001", "91003"]);

// instant-alerts + a single tracker applies that tracker, instant-alerts, and the matching mirror
reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "26280763"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "27596425", "91001"]);
assert.deepEqual(createdMirrorNames(), ["instant:hobonichi"]);

// instant-alerts + every tracker applies all six mirrors
reset(); r = await post([
  ["email_address", "a@b.co"],
  ["tags[]", "26280763"], ["tags[]", "26280764"], ["tags[]", "26280765"], ["tags[]", "27283429"], ["tags[]", "27299974"], ["tags[]", "27864106"],
  ["cf-turnstile-response", "t"],
]);
assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280764", "26280765", "27283429", "27299974", "27864106", "27596425", "91001", "91002", "91003", "91004", "91005", "91006"]);
assert.deepEqual(createdMirrorNames(), ["instant:hobonichi", "instant:dot-grid", "instant:inks", "instant:everyday-notebooks", "instant:field-notes", "instant:tomoe-river-planners"]);

// instant-alerts + Tomoe River planners applies that tracker, instant-alerts, and instant:tomoe-river-planners
reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "27864106"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["27864106", "27596425", "91006"]);
assert.deepEqual(createdMirrorNames(), ["instant:tomoe-river-planners"]);

// Kit returning 200 for an existing mirror tag is treated as success (idempotent create)
reset(); tagCreateStatus = 200; r = await post(base); assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "27596425", "91001", "91003"]);

// unknown tag ids are dropped; only unknown -> 400 and no Kit call
reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "999"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 400); assert.equal(calls.length, 0);
reset(); await post([["email_address", "a@b.co"], ["tags[]", "999"], ["tags[]", "26280764"], ["cf-turnstile-response", "t"]]);
assert.deepEqual(appliedTagIds(), ["26280764", "27596425", "91002"]);
assert.deepEqual(createdMirrorNames(), ["instant:dot-grid"]);
// injected hidden mirror names are not public tags: alone they 400; mixed with a real tracker they are dropped
reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "instant:hobonichi"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 400); assert.equal(calls.length, 0);
reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "instant:hobonichi"], ["tags[]", "26280765"], ["cadence", "daily"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280765", "27596334"]);
assert.deepEqual(createdMirrorNames(), []);

// bad email, no token, failed turnstile, honeypot
reset(); r = await post([["email_address", "nope"], ["tags[]", "26280763"], ["cf-turnstile-response", "t"]]); assert.equal(r.status, 400); assert.equal(calls.length, 0);
reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "26280763"]]); assert.equal(r.status, 400); assert.equal(calls.length, 0);
reset(); turnstileOk = false; r = await post(base); assert.equal(r.status, 400); assert.equal(calls.length, 1);
reset(); r = await post([...base, ["website", "http://spam"]]); assert.equal(r.status, 200); assert.equal(calls.length, 0);

// Turnstile hostname: stationerydropwatch.com succeeds; missing or any other host is the same rejection as a failed check, and Kit is not called.
reset(); turnstileHostname = "stationerydropwatch.com"; r = await post(base); j = await r.json();
assert.equal(r.status, 200); assert.equal(j.ok, true); assert.ok(calls.some(c => c.url.includes("/v4/subscribers")));
reset(); turnstileHostname = null; r = await post(base); j = await r.json();
assert.equal(r.status, 400); assert.equal(j.ok, false); assert.match(j.message, /anti-spam check/); assert.equal(calls.length, 1);
reset(); turnstileHostname = ""; r = await post(base); j = await r.json();
assert.equal(r.status, 400); assert.equal(j.ok, false); assert.match(j.message, /anti-spam check/); assert.equal(calls.length, 1);
reset(); turnstileHostname = "www.stationerydropwatch.com"; r = await post(base); assert.equal(r.status, 400); assert.equal(calls.length, 1);
reset(); turnstileHostname = "stationery-drop-watch.pages.dev"; r = await post(base); assert.equal(r.status, 400); assert.equal(calls.length, 1);

// already active: no form add, no tag changes (including cadence and hidden mirrors)
reset(); state = "active"; r = await post([...base, ["cadence", "daily"]]); assert.equal(r.status, 200); assert.equal(calls.length, 2);
reset(); state = "active"; r = await post(base); assert.equal(r.status, 200); assert.equal(calls.length, 2);
assert.deepEqual(createdMirrorNames(), []);

// unsubscribed before: change nothing, and give the same reply as a new or active address (no "you unsubscribed" leak).
// The shared reply sets rejoin: true; the page script turns that into a link to the Kit signup page.
reset(); r = await post(base); const okNew = await r.json();
reset(); state = "active"; r = await post(base); const okActive = await r.json();
reset(); state = "cancelled"; r = await post(base); j = await r.json(); assert.equal(r.status, 200); assert.equal(calls.length, 2);
assert.deepEqual(j, okNew); assert.deepEqual(j, okActive); assert.equal(j.ok, true);
assert.equal(j.rejoin, true); assert.doesNotMatch(j.message, /This address unsubscribed/);
assert.equal(j.message, "Almost done! New here? Check your inbox for a confirmation email and click the link in it (check spam if it doesn't show up).");
assert.doesNotMatch(j.message, /https?:|kit\.com/);  // no raw URL in the text; the page script adds the link
// errors never carry the rejoin flag
reset(); r = await post(base, { origin: "null" }); j = await r.json(); assert.equal(j.rejoin, undefined);
// no-JS success page has the same short reply plus a real rejoin link
reset(); state = "cancelled"; r = await post(base, { accept: "text/html" }); { const t = await r.text();
  assert.match(t, /Unsubscribed before\? <a href="https:\/\/stationery-drop-watch\.kit\.com\/ada05fa216" target="_blank" rel="noopener">Rejoin here<\/a>\./);
  assert.match(t, /Almost done! New here\?/); }

// cross-origin refused
reset(); r = await post(base, { origin: "https://evil.example" }); assert.equal(r.status, 403); assert.equal(calls.length, 0);
// Origin "null", blank or junk: the friendly 403 (JSON when asked), never an uncaught 500; Kit and Turnstile not called.
for (const bad of ["null", "", " ", "not a url", "https://"]) {
  reset(); r = await post(base, { origin: bad }); j = await r.json();
  assert.equal(r.status, 403, `origin ${JSON.stringify(bad)}`); assert.equal(j.ok, false); assert.match(j.message, /didn't come from our site/); assert.equal(calls.length, 0);
}
reset(); r = await post(base, { origin: "null", accept: "text/html" }); assert.equal(r.status, 403); assert.match(await r.text(), /We couldn't sign you up/);
// same-origin and no Origin header still work
reset(); r = await post(base, { origin: "https://stationerydropwatch.com" }); assert.equal(r.status, 200);
reset(); r = await post(base); assert.equal(r.status, 200);

// no-JS fallback returns branded HTML
reset(); r = await post(base, { accept: "text/html" });
assert.match(r.headers.get("content-type"), /text\/html/); assert.match(await r.text(), /Check your email/);
reset(); r = await post([["email_address", "x"]], { accept: "text/html" });
assert.equal(r.status, 400); assert.match(await r.text(), /Stationery Drop Watch/);

// Kit failure -> friendly 502, no secrets leaked
reset(); const real = globalThis.fetch;
globalThis.fetch = async (u) => String(u).includes("siteverify") ? new Response(JSON.stringify({ success: true, hostname: "stationerydropwatch.com" })) : new Response("{}", { status: 500 });
r = await post(base); j = await r.json(); assert.equal(r.status, 502); assert.equal(j.ok, false); assert.ok(!JSON.stringify(j).includes("X-Kit"));
globalThis.fetch = real;

// mirror tag create failure -> friendly 502, signup does not succeed
reset(); tagCreateOk = false; r = await post(base); j = await r.json();
assert.equal(r.status, 502); assert.equal(j.ok, false);

// valid item signup: item:<canonical> + instant-alerts, no tracker tag, no instant:<tracker> mirror
reset();
r = await post([["email_address", "a@b.co"], ["item", "weeks-midnight-blue"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), ["item:weeks-midnight-blue"]);
assert.deepEqual(appliedTagIds(), ["92001", "27596425"]);
assert.ok(!appliedTagIds().includes("26280763"));
assert.ok(!createdMirrorNames().some(n => n.startsWith("instant:")));
assert.equal(calls.filter(c => c.url.includes("/v4/")).length, 5);

// item + cadence=daily still applies instant-alerts, never daily-roundup, still no tracker or mirror tags
reset();
r = await post([["email_address", "a@b.co"], ["item", "weeks-midnight-blue"], ["cadence", "daily"], ["tags[]", "26280763"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), ["item:weeks-midnight-blue"]);
assert.deepEqual(appliedTagIds(), ["92001", "27596425"]);
assert.ok(!appliedTagIds().includes("26280763"));
assert.ok(!appliedTagIds().includes("27596334"));
assert.ok(!createdMirrorNames().some(n => n.startsWith("instant:")));

// unknown / injected item is rejected with 400 before Kit (and before Turnstile)
for (const bad of ["not-a-real-item", "item:weeks-midnight-blue", "weeks-midnight-blue;drop", "../weeks-midnight-blue", "instant:hobonichi"]) {
  reset();
  r = await post([["email_address", "a@b.co"], ["item", bad], ["tags[]", "26280763"], ["cf-turnstile-response", "t"]]);
  j = await r.json();
  assert.equal(r.status, 400, bad);
  assert.equal(j.ok, false);
  assert.match(j.message, /isn't one we track/);
  assert.equal(calls.length, 0, bad);
}

// empty item keeps the existing tracker-wide instant path
reset();
r = await post([...base, ["item", ""]]);
assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "27596425", "91001", "91003"]);
assert.deepEqual(createdMirrorNames(), ["instant:hobonichi", "instant:inks"]);

const WATCH_ITEMS = [
  "weeks-midnight-blue", "original-a6-en", "cousin-a5-en", "ao-a5-blank", "ao-a5-lined",
  "ao-antique-floral", "ao-apothecary-shelf", "ao-berries-vines", "ao-bewitched", "ao-coffee-and-books",
  "ao-cozy-critters",
];

// items[] is deduped and applies item:<canonical> for each unique id plus instant-alerts
reset();
r = await post([
  ["email_address", "a@b.co"],
  ["items[]", "weeks-midnight-blue"],
  ["items[]", "original-a6-en"],
  ["items[]", "weeks-midnight-blue"],
  ["cf-turnstile-response", "t"],
]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), ["item:weeks-midnight-blue", "item:original-a6-en"]);
assert.deepEqual(appliedTagIds(), [String(ITEM_IDS["item:weeks-midnight-blue"]), String(ITEM_IDS["item:original-a6-en"]), "27596425"]);
assert.ok(!appliedTagIds().includes("26280763"));
assert.ok(!createdMirrorNames().some(n => n.startsWith("instant:")));

// items[] + cadence=daily still applies instant-alerts, never daily-roundup, still no tracker or mirror tags
reset();
r = await post([
  ["email_address", "a@b.co"],
  ["items[]", "weeks-midnight-blue"],
  ["items[]", "original-a6-en"],
  ["cadence", "daily"],
  ["tags[]", "26280763"],
  ["cf-turnstile-response", "t"],
]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), ["item:weeks-midnight-blue", "item:original-a6-en"]);
assert.deepEqual(appliedTagIds(), [String(ITEM_IDS["item:weeks-midnight-blue"]), String(ITEM_IDS["item:original-a6-en"]), "27596425"]);
assert.ok(!appliedTagIds().includes("26280763"));
assert.ok(!appliedTagIds().includes("27596334"));
assert.ok(!createdMirrorNames().some(n => n.startsWith("instant:")));

// 10 unique items are accepted
reset();
r = await post([["email_address", "a@b.co"], ...WATCH_ITEMS.slice(0, 10).map(id => ["items[]", id]), ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), WATCH_ITEMS.slice(0, 10).map(id => `item:${id}`));
assert.equal(appliedTagIds().at(-1), "27596425");
assert.equal(appliedTagIds().length, 11);

// more than 10 unique items is rejected with 400 before Kit and Turnstile
reset();
r = await post([["email_address", "a@b.co"], ...WATCH_ITEMS.map(id => ["items[]", id]), ["tags[]", "26280763"], ["cf-turnstile-response", "t"]]);
j = await r.json();
assert.equal(r.status, 400);
assert.equal(j.ok, false);
assert.match(j.message, /up to 10 items/);
assert.equal(calls.length, 0);

// 11 copies of the same valid id dedupe to one item and succeed
reset();
r = await post([["email_address", "a@b.co"], ...Array.from({ length: 11 }, () => ["items[]", "weeks-midnight-blue"]), ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), ["item:weeks-midnight-blue"]);
assert.deepEqual(appliedTagIds(), [String(ITEM_IDS["item:weeks-midnight-blue"]), "27596425"]);

// an invalid item mixed with valid items is rejected with 400 before Kit and Turnstile
reset();
r = await post([
  ["email_address", "a@b.co"],
  ["items[]", "weeks-midnight-blue"],
  ["items[]", "not-a-real-item"],
  ["items[]", "original-a6-en"],
  ["tags[]", "26280763"],
  ["cf-turnstile-response", "t"],
]);
j = await r.json();
assert.equal(r.status, 400);
assert.equal(j.ok, false);
assert.match(j.message, /isn't one we track/);
assert.equal(calls.length, 0);

// GET redirects to the box
r = await fn.onRequest({ env, request: new Request("https://stationerydropwatch.com/api/subscribe") });
assert.equal(r.status, 303);
console.log("subscribe function: all checks passed");
