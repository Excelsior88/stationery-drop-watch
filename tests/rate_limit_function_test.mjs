// Rate-limit helper: skip when CF-Connecting-IP is missing; trip after LIMIT hits for one IP.
// Keys are salted hashes: the raw IP must not appear in memory keys or Cache API URLs.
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

const keys = helper.rateLimitMemoryKeys();
assert.ok(keys.length >= 1);
for (const key of keys) {
  assert.equal(key.includes(ip), false, key);
  assert.match(key, /^[0-9a-f]{64}$/);
}
const hashed = await helper.hashClientKey(ip, "subscribe-test", Math.floor(Date.now() / (helper.RATE_LIMIT.WINDOW_SEC * 1000)), {});
assert.equal(hashed.includes(ip), false);
assert.notEqual(hashed, ip);

const cacheUrls = [];
globalThis.caches = {
  default: {
    async match(request) {
      cacheUrls.push(String(request.url || request));
      return undefined;
    },
    async put(request) {
      cacheUrls.push(String(request.url || request));
    },
  },
};
assert.equal(await helper.tooManyRequests(req("198.51.100.20"), "cache-bucket", { RATE_LIMIT_SALT: "salt" }), false);
assert.ok(cacheUrls.length >= 1);
for (const url of cacheUrls) {
  assert.equal(url.includes("198.51.100.20"), false, url);
  assert.match(url, /\/\.well-known\/rate-limit\/[0-9a-f]{64}$/);
}
delete globalThis.caches;

let nativeCalls = 0;
const nativeEnv = {
  RATE_LIMITER: {
    async limit({ key }) {
      nativeCalls += 1;
      assert.equal(String(key).includes("203.0.113.77"), false);
      return { success: nativeCalls <= helper.RATE_LIMIT.LIMIT };
    },
  },
};
for (let i = 0; i < helper.RATE_LIMIT.LIMIT; i++) {
  assert.equal(await helper.tooManyRequests(req("203.0.113.77"), "native", nativeEnv), false);
}
assert.equal(await helper.tooManyRequests(req("203.0.113.77"), "native", nativeEnv), true);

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

globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  if (url.includes("siteverify")) {
    return new Response(JSON.stringify({ success: true, hostname: "stationerydropwatch.com" }), { status: 200 });
  }
  if (url.endsWith("/v4/subscribers")) {
    return new Response(JSON.stringify({ subscriber: { id: 7, state: "active", email_address: "a@b.co" } }), { status: 201 });
  }
  if (init.method === "GET" && /\/tags/.test(url)) {
    return new Response(JSON.stringify({ tags: [], pagination: { has_next_page: false } }), { status: 200 });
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

assert.ok(helper.RATE_LIMIT.MAX_MEMORY >= 1);
assert.ok(helper.rateLimitMemorySize() <= helper.RATE_LIMIT.MAX_MEMORY);

helper.resetRateLimitMemory();
const recipient = "Reader.Name+alerts@Example.COM";
for (let i = 0; i < helper.RECIPIENT_RATE_LIMIT.LIMIT; i++) {
  assert.equal(await helper.tooManyRecipientRequests(recipient, "email-prefs-manage", { PREFS_TOKEN_SECRET: "prefs-test-secret" }), false, `recipient hit ${i + 1}`);
}
assert.equal(await helper.tooManyRecipientRequests(recipient, "email-prefs-manage", { PREFS_TOKEN_SECRET: "prefs-test-secret" }), true);
assert.equal(await helper.tooManyRecipientRequests("other@example.com", "email-prefs-manage", { PREFS_TOKEN_SECRET: "prefs-test-secret" }), false);
assert.equal(await helper.tooManyRecipientRequests("", "email-prefs-manage", {}), false);
for (const key of helper.rateLimitMemoryKeys()) {
  assert.equal(key.includes("reader.name"), false, key);
  assert.equal(key.includes("example.com"), false, key);
  assert.equal(key.includes(recipient), false, key);
  assert.match(key, /^[0-9a-f]{64}$/);
}

console.log("rate limit: all checks passed");
