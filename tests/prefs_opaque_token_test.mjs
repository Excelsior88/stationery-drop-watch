// Opaque preference tokens: URLs never carry the subscriber email, and store failures fail closed.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import path from "node:path";
import { memoryPrefsKv, assertNoEmailInUrl } from "./memory_prefs_kv.mjs";

const tokens = await import(pathToFileURL(path.resolve(import.meta.dirname, "../site/functions/_prefs-token.js")).href);
const fn = await import(pathToFileURL(path.resolve(import.meta.dirname, "../site/functions/api/email-prefs.js")).href);

const EMAIL = "Reader.Name+alerts@Example.COM";
const store = memoryPrefsKv();
const env = {
  KIT_API_KEY: "k",
  TURNSTILE_SECRET: "s",
  PREFS_TOKEN_SECRET: "prefs-test-secret",
  KIT_MANAGE_SEQUENCE_ID: "55",
  PREFS_TOKENS: store,
};

const manage = await tokens.mintPrefsToken(env, { email: EMAIL, purpose: "manage" });
const cadence = await tokens.mintPrefsToken(env, { email: EMAIL, purpose: "cadence", mode: "daily" });
assert.match(manage, /^[0-9a-f]{64}$/);
assert.match(cadence, /^[0-9a-f]{64}$/);
assert.notEqual(manage, cadence);

const manageLink = tokens.manageUrl(manage);
const cadenceLink = tokens.manageUrl(cadence);
assertNoEmailInUrl(assert, manageLink, EMAIL);
assertNoEmailInUrl(assert, cadenceLink, EMAIL);
assertNoEmailInUrl(assert, manage, EMAIL);
assertNoEmailInUrl(assert, cadence, EMAIL);
assert.equal(manageLink.includes("?token=" + manage), true);
assert.match(manageLink, /\?token=[0-9a-f]{64}$/);

const verifiedManage = await tokens.verifyPrefsToken(env, manage);
assert.equal(verifiedManage.ok, true);
assert.equal(verifiedManage.email, EMAIL.trim().toLowerCase());
assert.equal(verifiedManage.purpose, "manage");

const verifiedCadence = await tokens.verifyPrefsToken(env, cadence);
assert.equal(verifiedCadence.ok, true);
assert.equal(verifiedCadence.purpose, "cadence");
assert.equal(verifiedCadence.mode, "daily");

const stored = [...store.rows.values()].join("\n");
assert.match(stored, /reader\.name\+alerts@example\.com/);
assert.equal(stored.includes(manageLink), false);

const unknown = await tokens.verifyPrefsToken(env, "ab".repeat(32));
assert.equal(unknown.ok, false);
assert.equal(unknown.reason, "invalid");

const tampered = manage.slice(0, -1) + (manage.endsWith("0") ? "1" : "0");
const tamperedResult = await tokens.verifyPrefsToken(env, tampered);
assert.equal(tamperedResult.ok, false);
assert.equal(tamperedResult.reason, "invalid");

const expired = await tokens.mintPrefsToken(env, { email: EMAIL, purpose: "manage", ttlSec: -10 });
const expiredResult = await tokens.verifyPrefsToken(env, expired);
assert.equal(expiredResult.ok, false);
assert.equal(expiredResult.reason, "expired");

await assert.rejects(
  () => tokens.mintPrefsToken({ PREFS_TOKEN_SECRET: "prefs-test-secret" }, { email: EMAIL, purpose: "manage" }),
  /PREFS token store is not configured/,
);

const failing = memoryPrefsKv();
failing.failPut = true;
await assert.rejects(
  () => tokens.mintPrefsToken({ ...env, PREFS_TOKENS: failing }, { email: EMAIL, purpose: "cadence", mode: "instant" }),
  /PREFS token store write failed/,
);

store.failGet = true;
const readFail = await tokens.verifyPrefsToken(env, manage);
assert.equal(readFail.ok, false);
assert.equal(readFail.reason, "unavailable");
store.failGet = false;

globalThis.fetch = async (url) => {
  url = String(url);
  const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });
  if (url.includes("siteverify")) return json({ success: true, hostname: "stationerydropwatch.com" });
  if (url.includes("/v4/subscribers?")) return json({ subscribers: [{ id: 7, state: "active", email_address: EMAIL.toLowerCase() }] });
  if (url.includes("/tags")) return json({ tags: [], pagination: { has_next_page: false } });
  return json({}, 404);
};

const get = (qs, useEnv = env) => fn.onRequest({
  env: useEnv,
  request: new Request("https://stationerydropwatch.com/api/email-prefs" + qs),
});

let res = await get("?token=" + manage);
assert.equal(res.status, 200);
let html = await res.text();
assert.doesNotMatch(html, /reader\.name\+alerts@example\.com/i);
assertNoEmailInUrl(assert, html, EMAIL);

res = await get("?token=" + expired);
assert.equal(res.status, 400);
html = await res.text();
assert.match(html, /expired or was already used/);

res = await get("?token=" + tampered);
assert.equal(res.status, 400);

store.failGet = true;
res = await get("?token=" + manage);
assert.equal(res.status, 503);
html = await res.text();
assert.match(html, /unavailable just now/);
store.failGet = false;

res = await get("?token=" + manage, { KIT_API_KEY: "k", TURNSTILE_SECRET: "s", PREFS_TOKEN_SECRET: "prefs-test-secret" });
assert.equal(res.status, 503);

const logs = [];
const origError = console.error;
console.error = (...args) => { logs.push(args.map(String).join(" ")); };
failing.failPut = true;
const f = new FormData();
f.append("action", "request");
f.append("email", EMAIL);
f.append("cf-turnstile-response", "tok");
res = await fn.onRequest({
  env: { ...env, PREFS_TOKENS: failing },
  request: new Request("https://stationerydropwatch.com/api/email-prefs", {
    method: "POST",
    body: f,
    headers: { origin: "https://stationerydropwatch.com" },
  }),
});
html = await res.text();
assert.equal(res.status, 200);
assert.match(html, /If that address is subscribed and mail delivery is available/);
assert.ok(logs.some((line) => /token_store_failed/.test(line)));
assert.ok(logs.every((line) => !line.toLowerCase().includes("reader.name") && !/token=/i.test(line)));
console.error = origError;

console.log("opaque prefs tokens: all checks passed");
