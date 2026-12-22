// Rate-limit helper: skip when CF-Connecting-IP is missing; trip after LIMIT hits for one IP.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import path from "node:path";

const helper = await import(pathToFileURL(path.resolve(import.meta.dirname, "../site/functions/_rate-limit.js")).href);
const subscribe = await import(pathToFileURL(path.resolve(import.meta.dirname, "../site/functions/api/subscribe.js")).href);

const req = (ip) => new Request("https://stationerydropwatch.com/api/subscribe", {
  method: "POST",
  headers: ip ? { "cf-connecting-ip": ip } : {},
});

assert.equal(await helper.tooManyRequests(req(""), "subscribe"), false);

const ip = "203.0.113.9";
for (let i = 0; i < helper.RATE_LIMIT.LIMIT; i++) {
  assert.equal(await helper.tooManyRequests(req(ip), "subscribe-test"), false, `hit ${i + 1}`);
}
assert.equal(await helper.tooManyRequests(req(ip), "subscribe-test"), true);

const env = { KIT_API_KEY: "k", TURNSTILE_SECRET: "s" };
const post = (headers) => {
  const f = new FormData();
  f.append("email_address", "a@b.co");
  f.append("tags[]", "26280763");
  f.append("cf-turnstile-response", "tok");
  return subscribe.onRequest({
    env,
    request: new Request("https://stationerydropwatch.com/api/subscribe", {
      method: "POST",
      body: f,
      headers: { accept: "application/json", origin: "https://stationerydropwatch.com", ...headers },
    }),
  });
};

globalThis.fetch = async (url) => {
  url = String(url);
  if (url.includes("siteverify")) {
    return new Response(JSON.stringify({ success: true, hostname: "stationerydropwatch.com" }), { status: 200 });
  }
  return new Response(JSON.stringify({ subscriber: { id: 7, state: "active", email_address: "a@b.co" } }), { status: 201 });
};

const limitedIp = "203.0.113.10";
let last;
for (let i = 0; i < helper.RATE_LIMIT.LIMIT; i++) {
  last = await post({ "cf-connecting-ip": limitedIp });
  assert.equal(last.status, 200, `signup ${i + 1} should pass`);
}
last = await post({ "cf-connecting-ip": limitedIp });
assert.equal(last.status, 429);
assert.equal(last.headers.get("retry-after"), String(helper.RATE_LIMIT.WINDOW_SEC));
const body = await last.json();
assert.equal(body.ok, false);
assert.match(body.message, /Too many signup attempts/);

console.log("rate limit: all checks passed");
