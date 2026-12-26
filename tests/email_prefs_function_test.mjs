// Runs site/functions/api/email-prefs.js against a mocked fetch (no network). Exit code 1 on any failed check.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import path from "node:path";
const fn = await import(pathToFileURL(path.resolve(import.meta.dirname, "../site/functions/api/email-prefs.js")).href);

let calls = [];
let lookup = { subscribers: [{ id: 7, state: "active", email_address: "a@b.co" }] };
let lookupStatus = 200;
let turnstileOk = true;
let turnstileHostname = "stationerydropwatch.com";
let subscriberTags = [];
const MIRROR_IDS = {
  "instant:hobonichi": 91001,
  "instant:dot-grid": 91002,
  "instant:inks": 91003,
  "instant:everyday-notebooks": 91004,
  "instant:field-notes": 91005,
  "instant:tomoe-river-planners": 91006,
};
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  calls.push({ url, init });
  const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });
  if (url.includes("siteverify")) {
    const verdict = { success: turnstileOk };
    if (turnstileHostname !== null) verdict.hostname = turnstileHostname;
    return json(verdict);
  }
  if (url.includes("/v4/subscribers?")) return json(lookup, lookupStatus);
  if (init.method === "GET" && /\/v4\/subscribers\/7\/tags/.test(url)) {
    return json({ tags: subscriberTags, pagination: { has_next_page: false, per_page: 1000 } });
  }
  if (init.method === "POST" && url.endsWith("/v4/tags")) {
    const name = JSON.parse(init.body).name;
    const id = MIRROR_IDS[name];
    if (!id) return json({ errors: ["unknown tag"] }, 422);
    return json({ tag: { id, name } }, 200);
  }
  if (init.method === "POST" && /\/v4\/tags\/\d+\/subscribers\/7$/.test(url)) return json({ subscriber: { id: 7 } }, 201);
  if (init.method === "DELETE" && /\/v4\/tags\/\d+\/subscribers\/7$/.test(url)) return new Response(null, { status: 204 });
  return json({}, 404);
};
const env = { KIT_API_KEY: "k", TURNSTILE_SECRET: "s" };
const reset = () => {
  calls = [];
  lookup = { subscribers: [{ id: 7, state: "active", email_address: "a@b.co" }] };
  lookupStatus = 200;
  turnstileOk = true;
  turnstileHostname = "stationerydropwatch.com";
  subscriberTags = [];
};
const get = (qs) => fn.onRequest({ env, request: new Request("https://stationerydropwatch.com/api/email-prefs" + qs) });
const post = (fields, headers = {}) => {
  const f = new FormData();
  for (const [k, v] of fields) f.append(k, v);
  return fn.onRequest({
    env,
    request: new Request("https://stationerydropwatch.com/api/email-prefs", {
      method: "POST",
      body: f,
      headers: { origin: "https://stationerydropwatch.com", ...headers },
    }),
  });
};
const kitCalls = () => calls.filter((c) => c.url.includes("/v4/"));
const verifyCalls = () => calls.filter((c) => c.url.includes("siteverify"));
const deletedTagIds = () => kitCalls().filter((c) => c.init.method === "DELETE").map((c) => c.url.match(/tags\/(\d+)/)[1]);
const postedTagIds = () => kitCalls().filter((c) => c.init.method === "POST" && /\/tags\/\d+\/subscribers\/7$/.test(c.url)).map((c) => c.url.match(/tags\/(\d+)/)[1]);
const createdMirrorNames = () => kitCalls().filter((c) => c.init.method === "POST" && c.url.endsWith("/v4/tags")).map((c) => JSON.parse(c.init.body).name);

// GET renders the confirmation form with Turnstile and never calls Kit (scanner pre-fetch must not change tags).
reset();
let r = await get("?email=A%40B.co&mode=daily");
let t = await r.text();
assert.equal(r.status, 200);
assert.equal(calls.length, 0);
assert.match(t, /Switch to once-a-day evening roundup \(8:30 PM ET\)/);
assert.match(t, /<form method="POST" action="\/api\/email-prefs">/);
assert.match(t, /name="email" value="a@b.co"/);
assert.match(t, /name="mode" value="daily"/);
assert.match(t, /Confirm/);
assert.match(t, /Stationery Drop Watch/);
assert.match(t, /class="cf-turnstile"/);
assert.match(t, /data-sitekey="0x4AAAAAAGM1G3F90gZdAcnK"/);
assert.match(t, /challenges\.cloudflare\.com\/turnstile\/v0\/api\.js/);
assert.match(t, /color:#2d2a32/);
assert.doesNotMatch(t, /color:#2a2420/);
assert.equal(r.headers.get("cache-control"), "no-store");
assert.match(r.headers.get("content-security-policy"), /form-action 'self'/);
assert.match(r.headers.get("content-security-policy"), /challenges\.cloudflare\.com/);
assert.equal(r.headers.get("set-cookie"), null);

reset();
r = await get("?email=a%40b.co&mode=instant");
t = await r.text();
assert.equal(r.status, 200);
assert.equal(calls.length, 0);
assert.match(t, /Switch back to instant restock alerts/);
assert.match(t, /name="mode" value="instant"/);
assert.match(t, /class="cf-turnstile"/);

// missing or invalid email/mode: friendly page, still no Kit call
for (const qs of ["", "?email=a%40b.co", "?mode=daily", "?email=nope&mode=daily", "?email=a%40b.co&mode=weekly"]) {
  reset();
  r = await get(qs);
  t = await r.text();
  assert.equal(r.status, 400, qs);
  assert.equal(calls.length, 0, qs);
  assert.match(t, /incomplete or invalid/);
}

// POST without a Turnstile token is rejected and Kit is not called
reset();
r = await post([["email", "A@B.co"], ["mode", "daily"]]);
t = await r.text();
assert.equal(r.status, 400);
assert.match(t, /anti-spam check/);
assert.equal(kitCalls().length, 0);
assert.equal(verifyCalls().length, 0);

// POST with a failed Turnstile check is rejected and Kit is not called
reset();
turnstileOk = false;
r = await post([["email", "A@B.co"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
t = await r.text();
assert.equal(r.status, 400);
assert.match(t, /anti-spam check/);
assert.equal(verifyCalls().length, 1);
assert.equal(kitCalls().length, 0);

// Turnstile hostname must be stationerydropwatch.com
reset();
turnstileHostname = "stationery-drop-watch.pages.dev";
r = await post([["email", "a@b.co"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 400);
assert.equal(kitCalls().length, 0);

// POST daily with a valid Turnstile token: add daily-roundup, remove instant-alerts
reset();
r = await post([["email", "A@B.co"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /Preference saved/);
assert.match(t, /https:\/\/stationerydropwatch.com\//);
assert.equal(verifyCalls().length, 1);
assert.equal(kitCalls().length, 4);
assert.match(kitCalls()[0].url, /\/v4\/subscribers\?email_address=a%40b.co/);
assert.equal(kitCalls()[0].init.method, "GET");
assert.equal(kitCalls()[0].init.headers["X-Kit-Api-Key"], "k");
assert.ok(kitCalls()[1].url.endsWith("/tags/27596334/subscribers/7"));
assert.equal(kitCalls()[1].init.method, "POST");
assert.ok(kitCalls()[2].url.endsWith("/tags/27596425/subscribers/7"));
assert.equal(kitCalls()[2].init.method, "DELETE");
assert.match(kitCalls()[3].url, /\/v4\/subscribers\/7\/tags/);
assert.equal(kitCalls()[3].init.method, "GET");
assert.doesNotMatch(t, /KIT_API_KEY|X-Kit-Api-Key|TURNSTILE_SECRET/);

// POST instant: add instant-alerts, remove daily-roundup
reset();
r = await post([["email", "a@b.co"], ["mode", "instant"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.ok(kitCalls()[1].url.endsWith("/tags/27596425/subscribers/7"));
assert.equal(kitCalls()[1].init.method, "POST");
assert.ok(kitCalls()[2].url.endsWith("/tags/27596334/subscribers/7"));
assert.equal(kitCalls()[2].init.method, "DELETE");
assert.match(kitCalls()[3].url, /\/v4\/subscribers\/7\/tags/);

// Instant -> daily removes instant:<tracker> mirrors and leaves tracker tags alone
reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 26280765, name: "inks" },
  { id: 27596334, name: "daily-roundup" },
  { id: 91001, name: "instant:hobonichi" },
  { id: 91003, name: "instant:inks" },
  { id: 99999, name: "some-other-tag" },
];
r = await post([["email", "a@b.co"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.deepEqual(deletedTagIds(), ["27596425", "91001", "91003"]);
assert.ok(!deletedTagIds().includes("26280763"));
assert.ok(!deletedTagIds().includes("26280765"));
assert.ok(!deletedTagIds().includes("99999"));
assert.deepEqual(createdMirrorNames(), []);

// Item-only subscriber: cadence swap does not add tracker mirrors (no tracker tags held)
reset();
subscriberTags = [
  { id: 92001, name: "item:weeks-midnight-blue" },
  { id: 27596425, name: "instant-alerts" },
];
r = await post([["email", "a@b.co"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.deepEqual(deletedTagIds(), ["27596425"]);
assert.ok(!deletedTagIds().includes("92001"));
assert.deepEqual(createdMirrorNames(), []);
reset();
subscriberTags = [
  { id: 92001, name: "item:weeks-midnight-blue" },
  { id: 27596334, name: "daily-roundup" },
];
r = await post([["email", "a@b.co"], ["mode", "instant"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), []);
assert.deepEqual(postedTagIds(), ["27596425"]);
assert.ok(!postedTagIds().includes("92001"));

// Daily -> instant adds instant:<tracker> mirrors for the tracker tags the subscriber holds
reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27283429, name: "everyday-notebooks" },
  { id: 27596425, name: "instant-alerts" },
];
r = await post([["email", "a@b.co"], ["mode", "instant"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), ["instant:hobonichi", "instant:everyday-notebooks"]);
assert.deepEqual(postedTagIds(), ["27596425", "91001", "91004"]);
assert.deepEqual(deletedTagIds(), ["27596334"]);
assert.ok(!postedTagIds().includes("26280764"));
assert.ok(!createdMirrorNames().includes("instant:dot-grid"));

// Daily -> instant also mirrors Tomoe River planners when that tracker tag is held
reset();
subscriberTags = [
  { id: 27864106, name: "tomoe-river-planners" },
  { id: 27596425, name: "instant-alerts" },
];
r = await post([["email", "a@b.co"], ["mode", "instant"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.deepEqual(createdMirrorNames(), ["instant:tomoe-river-planners"]);
assert.deepEqual(postedTagIds(), ["27596425", "91006"]);
assert.ok(!postedTagIds().includes("27864106"));
assert.deepEqual(deletedTagIds(), ["27596334"]);

// Referer can stand in when Origin is absent (same-origin form POST from older browsers)
reset();
{
  const f = new FormData();
  f.append("email", "a@b.co");
  f.append("mode", "daily");
  f.append("cf-turnstile-response", "tok");
  r = await fn.onRequest({
    env,
    request: new Request("https://stationerydropwatch.com/api/email-prefs", {
      method: "POST",
      body: f,
      headers: { referer: "https://stationerydropwatch.com/api/email-prefs?email=a%40b.co&mode=daily" },
    }),
  });
}
assert.equal(r.status, 200);
assert.equal(kitCalls().length, 4);

// cross-origin POST is refused and Kit is not called
reset();
r = await post([["email", "a@b.co"], ["mode", "daily"], ["cf-turnstile-response", "tok"]], { origin: "https://evil.example" });
t = await r.text();
assert.equal(r.status, 403);
assert.equal(calls.length, 0);
  assert.match(t, /didn(?:'|&#39;)t come from our site/);
reset();
r = await post([["email", "a@b.co"], ["mode", "daily"], ["cf-turnstile-response", "tok"]], { origin: "null" });
assert.equal(r.status, 403);
assert.equal(calls.length, 0);
reset();
r = await fn.onRequest({
  env,
  request: new Request("https://stationerydropwatch.com/api/email-prefs", {
    method: "POST",
    body: (() => { const f = new FormData(); f.append("email", "a@b.co"); f.append("mode", "daily"); f.append("cf-turnstile-response", "tok"); return f; })(),
  }),
});
assert.equal(r.status, 403);
assert.equal(calls.length, 0);

// unknown address: lookup happens, tags are not changed, same saved page (no leak)
reset();
lookup = { subscribers: [] };
r = await post([["email", "nobody@example.com"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /Preference saved/);
assert.match(t, /If this address is on our restock list/);
assert.equal(kitCalls().length, 1);
assert.doesNotMatch(t, /not subscribed|no subscriber|unknown/i);

// unsubscribed / inactive: lookup, no tag mutation, same page
for (const state of ["cancelled", "inactive", "bounced", "complained"]) {
  reset();
  lookup = { subscribers: [{ id: 7, state, email_address: "a@b.co" }] };
  r = await post([["email", "a@b.co"], ["mode", "instant"], ["cf-turnstile-response", "tok"]]);
  t = await r.text();
  assert.equal(r.status, 200, state);
  assert.equal(kitCalls().length, 1, state);
  assert.match(t, /Preference saved/);
}

// invalid POST body
reset();
r = await post([["email", "nope"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 400);
assert.equal(calls.length, 0);

// Kit lookup failure: friendly 502, key not leaked
reset();
lookupStatus = 500;
r = await post([["email", "a@b.co"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
t = await r.text();
assert.equal(r.status, 502);
assert.match(t, /couldn(?:'|&#39;)t update/);
assert.doesNotMatch(t, /KIT_API_KEY|X-Kit-Api-Key|TURNSTILE_SECRET/);

console.log("email-prefs function: all checks passed");
