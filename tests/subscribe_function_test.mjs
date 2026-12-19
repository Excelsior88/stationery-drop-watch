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
const reset = () => { calls = []; state = "inactive"; turnstileOk = true; turnstileHostname = "stationerydropwatch.com"; };

// happy path: siteverify, create inactive, add to form, tracker tags, default instant cadence tag
reset();
let r = await post(base); let j = await r.json();
assert.equal(r.status, 200); assert.equal(j.ok, true);
assert.equal(calls.length, 6);
assert.ok(calls[0].url.includes("siteverify"));
assert.equal(JSON.parse(calls[1].init.body).state, "inactive");
assert.equal(JSON.parse(calls[1].init.body).email_address, "a@b.co");
assert.ok(calls[2].url.endsWith("/forms/10225471/subscribers/7"));
assert.deepEqual(calls.slice(3).map(c => c.url.match(/tags\/(\d+)/)[1]), ["26280763", "26280765", "27596425"]);
assert.equal(calls[1].init.headers["X-Kit-Api-Key"], "k");

// cadence=daily applies daily-roundup; invalid or missing cadence defaults to instant-alerts
reset(); r = await post([...base, ["cadence", "daily"]]); assert.equal(r.status, 200);
assert.deepEqual(calls.slice(3).map(c => c.url.match(/tags\/(\d+)/)[1]), ["26280763", "26280765", "27596334"]);
reset(); r = await post([...base, ["cadence", "weekly"]]); assert.equal(r.status, 200);
assert.deepEqual(calls.slice(3).map(c => c.url.match(/tags\/(\d+)/)[1]), ["26280763", "26280765", "27596425"]);
reset(); r = await post([...base, ["cadence", "INSTANT"]]); assert.equal(r.status, 200);
assert.equal(calls.slice(3).map(c => c.url.match(/tags\/(\d+)/)[1]).at(-1), "27596425");

// unknown tag ids are dropped; only unknown -> 400 and no Kit call
reset(); r = await post([["email_address", "a@b.co"], ["tags[]", "999"], ["cf-turnstile-response", "t"]]);
assert.equal(r.status, 400); assert.equal(calls.length, 0);
reset(); await post([["email_address", "a@b.co"], ["tags[]", "999"], ["tags[]", "26280764"], ["cf-turnstile-response", "t"]]);
assert.deepEqual(calls.slice(3).map(c => c.url.match(/tags\/(\d+)/)[1]), ["26280764", "27596425"]);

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

// already active: no form add, no tag changes (including cadence)
reset(); state = "active"; r = await post([...base, ["cadence", "daily"]]); assert.equal(r.status, 200); assert.equal(calls.length, 2);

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

// GET redirects to the box
r = await fn.onRequest({ env, request: new Request("https://stationerydropwatch.com/api/subscribe") });
assert.equal(r.status, 303);
console.log("subscribe function: all checks passed");
