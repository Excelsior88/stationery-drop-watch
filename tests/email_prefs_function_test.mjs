// Runs site/functions/api/email-prefs.js against a mocked fetch (no network). Exit code 1 on any failed check.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import path from "node:path";
const fn = await import(pathToFileURL(path.resolve(import.meta.dirname, "../site/functions/api/email-prefs.js")).href);

let calls = [];
let lookup = { subscribers: [{ id: 7, state: "active", email_address: "a@b.co" }] };
let lookupStatus = 200;
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  calls.push({ url, init });
  const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });
  if (url.includes("/v4/subscribers?")) return json(lookup, lookupStatus);
  if (init.method === "POST" && /\/v4\/tags\/\d+\/subscribers\/7$/.test(url)) return json({ subscriber: { id: 7 } }, 201);
  if (init.method === "DELETE" && /\/v4\/tags\/\d+\/subscribers\/7$/.test(url)) return new Response(null, { status: 204 });
  return json({}, 404);
};
const env = { KIT_API_KEY: "k" };
const reset = () => {
  calls = [];
  lookup = { subscribers: [{ id: 7, state: "active", email_address: "a@b.co" }] };
  lookupStatus = 200;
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

// GET renders the confirmation form and never calls Kit (scanner pre-fetch must not change tags).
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
assert.doesNotMatch(t, /<script/i);
assert.equal(r.headers.get("cache-control"), "no-store");
assert.match(r.headers.get("content-security-policy"), /form-action 'self'/);
assert.equal(r.headers.get("set-cookie"), null);

reset();
r = await get("?email=a%40b.co&mode=instant");
t = await r.text();
assert.equal(r.status, 200);
assert.equal(calls.length, 0);
assert.match(t, /Switch back to instant restock alerts/);
assert.match(t, /name="mode" value="instant"/);

// missing or invalid email/mode: friendly page, still no Kit call
for (const qs of ["", "?email=a%40b.co", "?mode=daily", "?email=nope&mode=daily", "?email=a%40b.co&mode=weekly"]) {
  reset();
  r = await get(qs);
  t = await r.text();
  assert.equal(r.status, 400, qs);
  assert.equal(calls.length, 0, qs);
  assert.match(t, /incomplete or invalid/);
}

// POST daily: add daily-roundup, remove instant-alerts
reset();
r = await post([["email", "A@B.co"], ["mode", "daily"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /Preference saved/);
assert.match(t, /https:\/\/stationerydropwatch.com\//);
assert.equal(calls.length, 3);
assert.match(calls[0].url, /\/v4\/subscribers\?email_address=a%40b.co/);
assert.equal(calls[0].init.method, "GET");
assert.equal(calls[0].init.headers["X-Kit-Api-Key"], "k");
assert.ok(calls[1].url.endsWith("/tags/27596334/subscribers/7"));
assert.equal(calls[1].init.method, "POST");
assert.ok(calls[2].url.endsWith("/tags/27596425/subscribers/7"));
assert.equal(calls[2].init.method, "DELETE");
assert.doesNotMatch(t, /KIT_API_KEY|X-Kit-Api-Key/);

// POST instant: add instant-alerts, remove daily-roundup
reset();
r = await post([["email", "a@b.co"], ["mode", "instant"]]);
assert.equal(r.status, 200);
assert.ok(calls[1].url.endsWith("/tags/27596425/subscribers/7"));
assert.equal(calls[1].init.method, "POST");
assert.ok(calls[2].url.endsWith("/tags/27596334/subscribers/7"));
assert.equal(calls[2].init.method, "DELETE");

// Referer can stand in when Origin is absent (same-origin form POST from older browsers)
reset();
{
  const f = new FormData();
  f.append("email", "a@b.co");
  f.append("mode", "daily");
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
assert.equal(calls.length, 3);

// cross-origin POST is refused and Kit is not called
reset();
r = await post([["email", "a@b.co"], ["mode", "daily"]], { origin: "https://evil.example" });
t = await r.text();
assert.equal(r.status, 403);
assert.equal(calls.length, 0);
  assert.match(t, /didn(?:'|&#39;)t come from our site/);
reset();
r = await post([["email", "a@b.co"], ["mode", "daily"]], { origin: "null" });
assert.equal(r.status, 403);
assert.equal(calls.length, 0);
reset();
r = await fn.onRequest({
  env,
  request: new Request("https://stationerydropwatch.com/api/email-prefs", {
    method: "POST",
    body: (() => { const f = new FormData(); f.append("email", "a@b.co"); f.append("mode", "daily"); return f; })(),
  }),
});
assert.equal(r.status, 403);
assert.equal(calls.length, 0);

// unknown address: lookup happens, tags are not changed, same saved page (no leak)
reset();
lookup = { subscribers: [] };
r = await post([["email", "nobody@example.com"], ["mode", "daily"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /Preference saved/);
assert.match(t, /If this address is on our restock list/);
assert.equal(calls.length, 1);
assert.doesNotMatch(t, /not subscribed|no subscriber|unknown/i);

// unsubscribed / inactive: lookup, no tag mutation, same page
for (const state of ["cancelled", "inactive", "bounced", "complained"]) {
  reset();
  lookup = { subscribers: [{ id: 7, state, email_address: "a@b.co" }] };
  r = await post([["email", "a@b.co"], ["mode", "instant"]]);
  t = await r.text();
  assert.equal(r.status, 200, state);
  assert.equal(calls.length, 1, state);
  assert.match(t, /Preference saved/);
}

// invalid POST body
reset();
r = await post([["email", "nope"], ["mode", "daily"]]);
assert.equal(r.status, 400);
assert.equal(calls.length, 0);

// Kit lookup failure: friendly 502, key not leaked
reset();
lookupStatus = 500;
r = await post([["email", "a@b.co"], ["mode", "daily"]]);
t = await r.text();
assert.equal(r.status, 502);
assert.match(t, /couldn(?:'|&#39;)t update/);
assert.doesNotMatch(t, /KIT_API_KEY|X-Kit-Api-Key/);

console.log("email-prefs function: all checks passed");
