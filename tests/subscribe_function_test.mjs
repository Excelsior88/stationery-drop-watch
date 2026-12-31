// Runs site/functions/api/subscribe.js against a mocked fetch (no network). Exit code 1 on any failed check.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import path from "node:path";
const fn = await import(pathToFileURL(path.resolve(import.meta.dirname, "../site/functions/api/subscribe.js")).href);

let calls = [];
let state = "inactive";
let turnstileOk = true;
let turnstileHostname = "stationerydropwatch.com";
let tagCreateStatus = 201;
let tagCreateOk = true;
let heldTags = [];
let failTagAfter = 0;
let tagAddCount = 0;
let tagsGetCount = 0;
let verifyTagsIncomplete = false;
let formEnrollCount = 0;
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
const TAG_NAMES = {
  26280763: "hobonichi",
  26280764: "dot-grid",
  26280765: "inks",
  27283429: "everyday-notebooks",
  27299974: "field-notes",
  27864106: "tomoe-river-planners",
  27596425: "instant-alerts",
  27596334: "daily-roundup",
};
function rememberTag(id, name) {
  const sid = String(id);
  if (!heldTags.some((t) => String(t.id) === sid)) heldTags.push({ id: Number(id) || id, name: name || TAG_NAMES[id] || String(id) });
}
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  calls.push({ url, init });
  const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });
  if (url.includes("siteverify")) {
    const verdict = { success: turnstileOk };
    if (turnstileHostname !== null) verdict.hostname = turnstileHostname;
    return json(verdict);
  }
  if (url.endsWith("/v4/subscribers") && (!init.method || init.method === "POST")) {
    return json({ subscriber: { id: 7, state, email_address: "a@b.co" } }, 201);
  }
  if (url.includes("/v4/forms/10225471/subscribers/7")) {
    formEnrollCount += 1;
    return json({ subscriber: { id: 7 } }, 201);
  }
  if (init.method === "GET" && /\/v4\/subscribers\/7\/tags/.test(url)) {
    tagsGetCount += 1;
    // After writes succeed, a later read can still come back incomplete. Signup must not confirm then.
    const tags = verifyTagsIncomplete && tagsGetCount > 1 ? heldTags.slice(0, Math.max(0, heldTags.length - 1)) : heldTags;
    return json({ tags, pagination: { has_next_page: false, per_page: 1000 } });
  }
  if (url.endsWith("/v4/tags") && init && init.method === "POST") {
    if (!tagCreateOk) return json({ errors: ["nope"] }, 500);
    const name = JSON.parse(init.body).name;
    let id = MIRROR_IDS[name] || ITEM_IDS[name];
    if (!id && name.startsWith("item:")) {
      id = 92000 + Object.keys(ITEM_IDS).length + 1;
      ITEM_IDS[name] = id;
    }
    if (!id) return json({ errors: ["unknown tag"] }, 422);
    TAG_NAMES[id] = name;
    return json({ tag: { id, name } }, tagCreateStatus);
  }
  const tagged = url.match(/\/v4\/tags\/(\d+)\/subscribers\/7/);
  if (tagged && init.method === "POST") {
    tagAddCount += 1;
    if (failTagAfter && tagAddCount > failTagAfter) return json({ errors: ["unavailable"] }, 500);
    rememberTag(tagged[1], TAG_NAMES[tagged[1]]);
    return json({ subscriber: { id: 7 } }, 201);
  }
  if (tagged && init.method === "DELETE") {
    heldTags = heldTags.filter((t) => String(t.id) !== tagged[1]);
    return new Response(null, { status: 204 });
  }
  return json({}, 404);
};
const env = { KIT_API_KEY: "k", TURNSTILE_SECRET: "s" };
const post = (fields, headers = {}) => {
  const f = new FormData();
  for (const [k, v] of fields) f.append(k, v);
  return fn.onRequest({ env, request: new Request("https://stationerydropwatch.com/api/subscribe", { method: "POST", body: f, headers: { accept: "application/json", ...headers } }) });
};
const base = [["email_address", "A@B.co"], ["tags[]", "26280763"], ["tags[]", "26280765"], ["cf-turnstile-response", "tok"]];
const reset = () => {
  calls = [];
  state = "inactive";
  turnstileOk = true;
  turnstileHostname = "stationerydropwatch.com";
  tagCreateStatus = 201;
  tagCreateOk = true;
  heldTags = [];
  failTagAfter = 0;
  tagAddCount = 0;
  tagsGetCount = 0;
  verifyTagsIncomplete = false;
  formEnrollCount = 0;
};
const appliedTagIds = () => calls.filter(c => c.init && c.init.method === "POST" && /\/v4\/tags\/\d+\/subscribers\/7/.test(c.url)).map(c => c.url.match(/tags\/(\d+)/)[1]);
const deletedTagIds = () => calls.filter(c => c.init && c.init.method === "DELETE").map(c => c.url.match(/tags\/(\d+)/)[1]);
const createdMirrorNames = () => calls.filter(c => c.url.endsWith("/v4/tags") && c.init && c.init.method === "POST").map(c => JSON.parse(c.init.body).name);
const kitCalls = () => calls.filter(c => c.url.includes("/v4/"));
const formCalls = () => calls.filter(c => c.url.includes("/forms/10225471/subscribers/"));
const firstTagIndex = () => calls.findIndex(c => c.init && c.init.method === "POST" && /\/v4\/tags\/\d+\/subscribers\/7/.test(c.url));
const formIndex = () => calls.findIndex(c => c.url.includes("/forms/10225471/subscribers/7"));
const tagListIndexes = () => calls.map((c, i) => (c.init && c.init.method === "GET" && /\/v4\/subscribers\/7\/tags/.test(c.url) ? i : -1)).filter(i => i >= 0);

reset();
let r = await post(base); let j = await r.json();
assert.equal(r.status, 200); assert.equal(j.ok, true);
assert.ok(calls[0].url.includes("siteverify"));
assert.equal(JSON.parse(calls[1].init.body).state, "inactive");
assert.equal(JSON.parse(calls[1].init.body).email_address, "a@b.co");
assert.ok(firstTagIndex() > 1, "tags must be applied before confirmation");
assert.ok(formIndex() > firstTagIndex(), "confirmation form must wait until tags are applied");
assert.ok(tagListIndexes().some(i => i > firstTagIndex() && i < formIndex()), "tags must be verified before confirmation");
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "91001", "91003", "27596425"]);
assert.deepEqual(createdMirrorNames(), ["instant:hobonichi", "instant:inks"]);
assert.equal(calls[1].init.headers["X-Kit-Api-Key"], "k");
assert.equal(formEnrollCount, 1);

reset(); r = await post([...base, ["cadence", "daily"]]); assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "27596334"]);
assert.deepEqual(createdMirrorNames(), []);
reset(); r = await post([...base, ["cadence", "weekly"]]); assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "91001", "91003", "27596425"]);
reset(); r = await post([...base, ["cadence", "INSTANT"]]); assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "91001", "91003", "27596425"]);

reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "26280763"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "91001", "27596425"]);
assert.deepEqual(createdMirrorNames(), ["instant:hobonichi"]);

reset(); r = await post([
  ["email_address", "a@b.co"],
  ["tags[]", "26280763"], ["tags[]", "26280764"], ["tags[]", "26280765"], ["tags[]", "27283429"], ["tags[]", "27299974"], ["tags[]", "27864106"],
  ["cf-turnstile-response", "t"],
]);
assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280764", "26280765", "27283429", "27299974", "27864106", "91001", "91002", "91003", "91004", "91005", "91006", "27596425"]);
assert.deepEqual(createdMirrorNames(), ["instant:hobonichi", "instant:dot-grid", "instant:inks", "instant:everyday-notebooks", "instant:field-notes", "instant:tomoe-river-planners"]);

reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "27864106"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["27864106", "91006", "27596425"]);
assert.deepEqual(createdMirrorNames(), ["instant:tomoe-river-planners"]);

reset(); tagCreateStatus = 200; r = await post(base); assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "91001", "91003", "27596425"]);

reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "999"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 400); assert.equal(calls.length, 0);
reset(); await post([["email_address", "a@b.co"], ["tags[]", "999"], ["tags[]", "26280764"], ["cf-turnstile-response", "t"]]);
assert.deepEqual(appliedTagIds(), ["26280764", "91002", "27596425"]);
assert.deepEqual(createdMirrorNames(), ["instant:dot-grid"]);
reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "instant:hobonichi"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 400); assert.equal(calls.length, 0);
reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "instant:hobonichi"], ["tags[]", "26280765"], ["cadence", "daily"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280765", "27596334"]);
assert.deepEqual(createdMirrorNames(), []);

reset(); r = await post([["email_address", "nope"], ["tags[]", "26280763"], ["cf-turnstile-response", "t"]]); assert.equal(r.status, 400); assert.equal(calls.length, 0);
reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "26280763"]]); assert.equal(r.status, 400); assert.equal(calls.length, 0);
reset(); turnstileOk = false; r = await post(base); assert.equal(r.status, 400); assert.equal(calls.length, 1);
reset(); r = await post([...base, ["website", "http://spam"]]); assert.equal(r.status, 200); assert.equal(calls.length, 0);

reset(); turnstileHostname = "stationerydropwatch.com"; r = await post(base); j = await r.json();
assert.equal(r.status, 200); assert.equal(j.ok, true); assert.ok(calls.some(c => c.url.includes("/v4/subscribers")));
reset(); turnstileHostname = null; r = await post(base); j = await r.json();
assert.equal(r.status, 400); assert.equal(j.ok, false); assert.match(j.message, /anti-spam check/); assert.equal(calls.length, 1);
reset(); turnstileHostname = ""; r = await post(base); j = await r.json();
assert.equal(r.status, 400); assert.equal(j.ok, false); assert.match(j.message, /anti-spam check/); assert.equal(calls.length, 1);
reset(); turnstileHostname = "www.stationerydropwatch.com"; r = await post(base); assert.equal(r.status, 400); assert.equal(calls.length, 1);
reset(); turnstileHostname = "stationery-drop-watch.pages.dev"; r = await post(base); assert.equal(r.status, 400); assert.equal(calls.length, 1);

reset(); state = "active"; r = await post([...base, ["cadence", "daily"]]); assert.equal(r.status, 200); assert.equal(calls.length, 2);
reset(); state = "active"; r = await post(base); assert.equal(r.status, 200); assert.equal(calls.length, 2);
assert.deepEqual(createdMirrorNames(), []);
assert.equal(formEnrollCount, 0);
assert.deepEqual(appliedTagIds(), []);

reset(); r = await post(base); const okNew = await r.json();
reset(); state = "active"; r = await post(base); const okActive = await r.json();
reset(); state = "cancelled"; r = await post(base); j = await r.json(); assert.equal(r.status, 200); assert.equal(calls.length, 2);
assert.deepEqual(j, okNew); assert.deepEqual(j, okActive); assert.equal(j.ok, true);
assert.equal(j.rejoin, true); assert.doesNotMatch(j.message, /This address unsubscribed/);
assert.equal(j.message, "Almost done! New here? Check your inbox for a confirmation email and click the link in it (check spam if it doesn't show up).");
assert.doesNotMatch(j.message, /https?:|kit\.com/);
reset(); r = await post(base, { origin: "null" }); j = await r.json(); assert.equal(j.rejoin, undefined);
reset(); state = "cancelled"; r = await post(base, { accept: "text/html" }); { const t = await r.text();
  assert.match(t, /Unsubscribed before\? <a href="https:\/\/stationery-drop-watch\.kit\.com\/ada05fa216" target="_blank" rel="noopener">Rejoin here<\/a>\./);
  assert.match(t, /Almost done! New here\?/); }

reset(); r = await post(base, { origin: "https://evil.example" }); assert.equal(r.status, 403); assert.equal(calls.length, 0);
for (const bad of ["null", "", " ", "not a url", "https://"]) {
  reset(); r = await post(base, { origin: bad }); j = await r.json();
  assert.equal(r.status, 403, `origin ${JSON.stringify(bad)}`); assert.equal(j.ok, false); assert.match(j.message, /didn't come from our site/); assert.equal(calls.length, 0);
}
reset(); r = await post(base, { origin: "null", accept: "text/html" }); assert.equal(r.status, 403); assert.match(await r.text(), /We couldn't sign you up/);
reset(); r = await post(base, { origin: "https://stationerydropwatch.com" }); assert.equal(r.status, 200);
reset(); r = await post(base); assert.equal(r.status, 200);

reset(); r = await post(base, { accept: "text/html" });
assert.match(r.headers.get("content-type"), /text\/html/); assert.match(await r.text(), /Check your email/);
reset(); r = await post([["email_address", "x"]], { accept: "text/html" });
assert.equal(r.status, 400); assert.match(await r.text(), /Stationery Drop Watch/);

reset(); const real = globalThis.fetch;
globalThis.fetch = async (u) => String(u).includes("siteverify") ? new Response(JSON.stringify({ success: true, hostname: "stationerydropwatch.com" })) : new Response("{}", { status: 500 });
r = await post(base); j = await r.json(); assert.equal(r.status, 502); assert.equal(j.ok, false); assert.ok(!JSON.stringify(j).includes("X-Kit"));
globalThis.fetch = real;

reset(); tagCreateOk = false; r = await post(base); j = await r.json();
assert.equal(r.status, 502); assert.equal(j.ok, false);
assert.equal(formEnrollCount, 0);
assert.equal(formCalls().length, 0);

reset();
r = await post([["email_address", "a@b.co"], ["item", "weeks-midnight-blue"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), ["item:weeks-midnight-blue"]);
assert.deepEqual(appliedTagIds(), ["92001", "27596425"]);
assert.ok(!appliedTagIds().includes("26280763"));
assert.ok(!createdMirrorNames().some(n => n.startsWith("instant:")));

reset();
r = await post([["email_address", "a@b.co"], ["item", "weeks-midnight-blue"], ["cadence", "daily"], ["tags[]", "26280763"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), ["item:weeks-midnight-blue"]);
assert.deepEqual(appliedTagIds(), ["92001", "27596425"]);
assert.ok(!appliedTagIds().includes("26280763"));
assert.ok(!appliedTagIds().includes("27596334"));
assert.ok(!createdMirrorNames().some(n => n.startsWith("instant:")));

for (const bad of ["not-a-real-item", "item:weeks-midnight-blue", "weeks-midnight-blue;drop", "../weeks-midnight-blue", "instant:hobonichi"]) {
  reset();
  r = await post([["email_address", "a@b.co"], ["item", bad], ["tags[]", "26280763"], ["cf-turnstile-response", "t"]]);
  j = await r.json();
  assert.equal(r.status, 400, bad);
  assert.equal(j.ok, false);
  assert.match(j.message, /isn't one we track/);
  assert.equal(calls.length, 0, bad);
}

reset();
r = await post([...base, ["item", ""]]);
assert.equal(r.status, 200);
assert.deepEqual(appliedTagIds(), ["26280763", "26280765", "91001", "91003", "27596425"]);
assert.deepEqual(createdMirrorNames(), ["instant:hobonichi", "instant:inks"]);

const WATCH_ITEMS = [
  "weeks-midnight-blue", "original-a6-en", "cousin-a5-en", "ao-a5-blank", "ao-a5-lined",
  "ao-antique-floral", "ao-apothecary-shelf", "ao-berries-vines", "ao-bewitched", "ao-coffee-and-books",
  "ao-cozy-critters",
];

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

reset();
r = await post([["email_address", "a@b.co"], ...WATCH_ITEMS.slice(0, 10).map(id => ["items[]", id]), ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), WATCH_ITEMS.slice(0, 10).map(id => `item:${id}`));
assert.equal(appliedTagIds().at(-1), "27596425");
assert.equal(appliedTagIds().length, 11);

reset();
r = await post([["email_address", "a@b.co"], ...WATCH_ITEMS.map(id => ["items[]", id]), ["tags[]", "26280763"], ["cf-turnstile-response", "t"]]);
j = await r.json();
assert.equal(r.status, 400);
assert.equal(j.ok, false);
assert.match(j.message, /up to 10 items/);
assert.equal(calls.length, 0);

reset();
r = await post([["email_address", "a@b.co"], ...Array.from({ length: 11 }, () => ["items[]", "weeks-midnight-blue"]), ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), ["item:weeks-midnight-blue"]);
assert.deepEqual(appliedTagIds(), [String(ITEM_IDS["item:weeks-midnight-blue"]), "27596425"]);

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

// SDW-09: a second pending signup replaces stale managed tags and keeps unrelated Kit tags.
reset();
heldTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
  { id: 91001, name: "instant:hobonichi" },
  { id: 92001, name: "item:weeks-midnight-blue" },
  { id: 99999, name: "some-other-tag" },
];
r = await post([["email_address", "a@b.co"], ["tags[]", "26280765"], ["cadence", "daily"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.ok(appliedTagIds().includes("26280765"));
assert.ok(appliedTagIds().includes("27596334"));
assert.ok(deletedTagIds().includes("26280763"));
assert.ok(deletedTagIds().includes("27596425"));
assert.ok(deletedTagIds().includes("91001"));
assert.ok(deletedTagIds().includes("92001"));
assert.ok(!deletedTagIds().includes("99999"));
assert.ok(heldTags.some((t) => String(t.id) === "99999"));
assert.ok(!heldTags.some((t) => String(t.id) === "26280763"));
assert.ok(heldTags.some((t) => String(t.id) === "26280765"));
assert.ok(heldTags.some((t) => String(t.id) === "27596334"));

reset();
heldTags = WATCH_ITEMS.slice(0, 10).map((id, i) => ({ id: 93000 + i, name: `item:${id}` }));
heldTags.push({ id: 27596425, name: "instant-alerts" });
r = await post([["email_address", "a@b.co"], ["items[]", "weeks-midnight-blue"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 200);
assert.equal(heldTags.filter((t) => String(t.name).startsWith("item:")).length, 1);
assert.ok(heldTags.some((t) => t.name === "item:weeks-midnight-blue"));

// SDW-07: oversized Content-Length, missing Content-Length with a huge stream, malformed payloads.
reset();
r = await fn.onRequest({
  env,
  request: new Request("https://stationerydropwatch.com/api/subscribe", {
    method: "POST",
    headers: { accept: "application/json", "content-type": "application/json", "content-length": "20000" },
    body: JSON.stringify({ email_address: "a@b.co", tags: ["26280763"], "cf-turnstile-response": "t" }),
  }),
});
j = await r.json();
assert.equal(r.status, 413);
assert.equal(j.ok, false);
assert.doesNotMatch(j.message, /a@b.co/);
assert.equal(kitCalls().length, 0);

reset();
{
  const huge = "x".repeat(17000);
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(huge));
      controller.close();
    },
  });
  r = await fn.onRequest({
    env,
    request: new Request("https://stationerydropwatch.com/api/subscribe", {
      method: "POST",
      headers: { accept: "application/json", "content-type": "application/json" },
      body: stream,
      duplex: "half",
    }),
  });
  j = await r.json();
  assert.equal(r.status, 413);
  assert.equal(kitCalls().length, 0);
  assert.doesNotMatch(JSON.stringify(j), /xxxx/);
}

reset();
r = await fn.onRequest({
  env,
  request: new Request("https://stationerydropwatch.com/api/subscribe", {
    method: "POST",
    headers: { accept: "application/json", "content-type": "application/json" },
    body: "{not json",
  }),
});
assert.equal(r.status, 400);
assert.equal(kitCalls().length, 0);

reset();
r = await fn.onRequest({
  env,
  request: new Request("https://stationerydropwatch.com/api/subscribe", {
    method: "POST",
    headers: { accept: "application/json", "content-type": "text/plain" },
    body: "email_address=a@b.co",
  }),
});
assert.equal(r.status, 400);
assert.equal(kitCalls().length, 0);

reset();
r = await fn.onRequest({
  env,
  request: new Request("https://stationerydropwatch.com/api/subscribe", {
    method: "POST",
    headers: { accept: "application/json", "content-type": "application/json" },
    body: JSON.stringify({ email_address: "a@b.co", tags: ["26280763"], "cf-turnstile-response": "tok" }),
  }),
});
assert.equal(r.status, 200);

r = await fn.onRequest({ env, request: new Request("https://stationerydropwatch.com/api/subscribe") });
assert.equal(r.status, 303);

// SDW-04: a Kit failure midway through tagging must not start double-opt-in confirmation.
// A later retry of the still-inactive subscriber must finish the full intended tag set, then confirm.
reset();
failTagAfter = 2;
r = await post(base); j = await r.json();
assert.equal(r.status, 502);
assert.equal(j.ok, false);
assert.equal(formEnrollCount, 0);
assert.equal(formCalls().length, 0);
assert.ok(appliedTagIds().length >= 2);
assert.ok(heldTags.length < 5, "mid-tagging failure must leave an incomplete tag set");
assert.ok(!heldTags.some((t) => String(t.id) === "27596425") || heldTags.length < 5);

failTagAfter = 0;
tagAddCount = 0;
tagsGetCount = 0;
calls = [];
r = await post(base); j = await r.json();
assert.equal(r.status, 200);
assert.equal(j.ok, true);
assert.equal(formEnrollCount, 1);
assert.ok(formIndex() > firstTagIndex());
assert.ok(heldTags.some((t) => String(t.id) === "26280763"));
assert.ok(heldTags.some((t) => String(t.id) === "26280765"));
assert.ok(heldTags.some((t) => String(t.id) === "91001"));
assert.ok(heldTags.some((t) => String(t.id) === "91003"));
assert.ok(heldTags.some((t) => String(t.id) === "27596425"));
assert.equal(heldTags.filter((t) => ["26280763", "26280765", "91001", "91003", "27596425"].includes(String(t.id))).length, 5);

// SDW-04: if tag writes succeed but the verification read is incomplete, confirmation still must not start.
reset();
verifyTagsIncomplete = true;
r = await post(base); j = await r.json();
assert.equal(r.status, 502);
assert.equal(j.ok, false);
assert.equal(formEnrollCount, 0);
assert.equal(formCalls().length, 0);

verifyTagsIncomplete = false;
tagsGetCount = 0;
tagAddCount = 0;
calls = [];
r = await post(base); j = await r.json();
assert.equal(r.status, 200);
assert.equal(formEnrollCount, 1);
assert.ok(heldTags.some((t) => String(t.id) === "26280763"));
assert.ok(heldTags.some((t) => String(t.id) === "26280765"));
assert.ok(heldTags.some((t) => String(t.id) === "27596425"));

// SDW-04: existing active subscribers keep their tags; signup must not leak list membership or rewrite alerts.
reset();
state = "active";
heldTags = [
  { id: 26280764, name: "dot-grid" },
  { id: 27596334, name: "daily-roundup" },
  { id: 99999, name: "some-other-tag" },
];
r = await post([...base, ["cadence", "instant"]]); j = await r.json();
assert.equal(r.status, 200);
assert.equal(j.ok, true);
assert.equal(j.message, "Almost done! New here? Check your inbox for a confirmation email and click the link in it (check spam if it doesn't show up).");
assert.equal(calls.length, 2);
assert.equal(formEnrollCount, 0);
assert.deepEqual(appliedTagIds(), []);
assert.deepEqual(deletedTagIds(), []);
assert.deepEqual(heldTags.map((t) => String(t.id)).sort(), ["26280764", "27596334", "99999"]);

reset();
state = "active";
heldTags = [{ id: 26280763, name: "hobonichi" }, { id: 27596425, name: "instant-alerts" }];
r = await post(base); const activeOk = await r.json();
reset();
r = await post(base); const inactiveOk = await r.json();
assert.deepEqual(activeOk, inactiveOk);
assert.equal(activeOk.ok, true);

console.log("subscribe function: all checks passed");

// Body reads share the same deadline as the upstream headers. No blind retries.
{
  const { requestBindings, boundedFetch } = await import("../site/functions/_deadline.js");
  const { kitRequest } = await import("../site/functions/api/_sdw-tags.js");
  const original = globalThis.fetch;
  const seen = [];
  try {
    globalThis.fetch = async (url, init) => {
      seen.push(init.signal);
      return { status: 201, text: () => new Promise(() => {}) };
    };
    const env = requestBindings({ KIT_API_KEY: "fake" }, 30);
    await assert.rejects(kitRequest(env, "POST", "/tags/1/subscribers/7", {}), { name: "TimeoutError" });
    assert.equal(seen[0].aborted, true);
    await assert.rejects(kitRequest(requestBindings({}, 0), "GET", "/subscribers"), { name: "TimeoutError" });
    assert.equal(seen.length, 1);
    globalThis.fetch = async (_, init) => { seen.push(init.signal); return new Promise(() => {}); };
    await assert.rejects(boundedFetch(requestBindings({}, 30), "https://example.test/verify", { method: "POST" }, r => r.json()), { name: "TimeoutError" });
    assert.equal(seen.length, 2);
    assert.equal(seen[1].aborted, true);
  } finally { globalThis.fetch = original; }
}
