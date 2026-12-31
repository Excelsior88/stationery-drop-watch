// Opaque preference tokens: URLs never carry the subscriber email, and store failures fail closed.
import assert from "node:assert/strict";
import { memoryManageLimiter } from "./memory_manage_limiter.mjs";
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
  CF_EMAIL_API_TOKEN: "cf-email-token",
  CF_ACCOUNT_ID: "acct-test",
  MANAGE_EMAIL_FROM: "admin@stationerydropwatch.com",
  MANAGE_LINK_LIMITER: memoryManageLimiter(),
  PREFS_TOKENS: store,
};

const manage = await tokens.mintPrefsToken(env, { email: EMAIL, purpose: "manage" });
assert.match(manage, /^[0-9a-f]{64}$/);
await assert.rejects(
  () => tokens.mintPrefsToken(env, { email: EMAIL, purpose: "cadence" }),
  /only supports manage links/,
);

const manageLink = tokens.manageUrl(manage);
assertNoEmailInUrl(assert, manageLink, EMAIL);
assertNoEmailInUrl(assert, manage, EMAIL);
assert.equal(manageLink.includes("?token=" + manage), true);
assert.match(manageLink, /\?token=[0-9a-f]{64}$/);

const verifiedManage = await tokens.verifyPrefsToken(env, manage);
assert.equal(verifiedManage.ok, true);
assert.equal(verifiedManage.email, EMAIL.trim().toLowerCase());
assert.equal(verifiedManage.purpose, "manage");

const cadenceToken = "cd".repeat(32);
await store.put("prefs:" + cadenceToken, JSON.stringify({
  v: 1,
  e: EMAIL.trim().toLowerCase(),
  p: "cadence",
  m: "daily",
  exp: Math.floor(Date.now() / 1000) + 3600,
  n: "ab".repeat(16),
}), { expirationTtl: 3600 });
const verifiedCadence = await tokens.verifyPrefsToken(env, cadenceToken);
assert.equal(verifiedCadence.ok, false);
assert.equal(verifiedCadence.reason, "invalid");

const stored = [...store.rows.values()].join("\n");
assert.match(stored, /reader\.name\+alerts@example\.com/);
assert.equal(stored.includes(manageLink), false);
const manageWrite = store.writes.find((row) => row.key === "prefs:" + manage);
assert.ok(manageWrite);
assert.equal(manageWrite.expirationTtl, 24 * 3600);

for (const [ttlSec, expected] of [[90, 90], [86400, 86400], [172800, 86400]]) {
  const start = Math.floor(Date.now() / 1000);
  const token = await tokens.mintPrefsToken(env, { email: EMAIL, ttlSec });
  const write = store.writes.at(-1);
  assert.equal(write.key, "prefs:" + token);
  assert.equal(write.expirationTtl, expected);
  const { exp } = JSON.parse(write.value);
  assert.ok(exp >= start + expected && exp <= Math.floor(Date.now() / 1000) + expected);
}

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
  () => tokens.mintPrefsToken({ ...env, PREFS_TOKENS: failing }, { email: EMAIL, purpose: "manage" }),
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
  if (url.includes("/tags")) return json({ tags: [{ id: 26280763, name: "hobonichi" }, { id: 27596425, name: "instant-alerts" }], pagination: { has_next_page: false } });
  if (url.includes("/email/sending/send")) {
    return json({
      success: true,
      errors: [],
      messages: [],
      result: { message_id: "<test@example.com>", delivered: [], queued: [EMAIL.toLowerCase()], permanent_bounces: [], suppressed_recipients: [] },
    });
  }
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
assert.match(html, />Save</);

res = await get("?token=" + cadenceToken);
assert.equal(res.status, 400);
html = await res.text();
assert.match(html, /incomplete or invalid/);

res = await get("?token=" + expired);
assert.equal(res.status, 400);
html = await res.text();
assert.match(html, /expired or was already used/);

res = await get("?token=" + tampered);
assert.equal(res.status, 400);

const legacy = "eyJ2IjoxLCJlIjoicmVhZGVyLm5hbWUrYWxlcnRzQGV4YW1wbGUuY29tIn0.dGVzdHNpZw";
res = await get("?token=" + encodeURIComponent(legacy));
assert.equal(res.status, 400);
html = await res.text();
assert.match(html, /incomplete or invalid/);
assert.doesNotMatch(html, /reader\.name/i);

const retryStore = memoryPrefsKv();
const retryEnv = { ...env, PREFS_TOKENS: retryStore };
const retryTok = await tokens.mintPrefsToken(retryEnv, { email: EMAIL, purpose: "manage" });
retryStore.missOnce.add("prefs:" + retryTok);
const retryVerified = await tokens.verifyPrefsToken(retryEnv, retryTok);
assert.equal(retryVerified.ok, true);
assert.equal(retryVerified.email, EMAIL.trim().toLowerCase());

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
assert.match(html, /If that address is subscribed, a management link is on its way/);
assert.ok(logs.some((line) => /token_store_failed/.test(line)));
assert.ok(logs.every((line) => !line.toLowerCase().includes("reader.name") && !/token=/i.test(line)));
console.error = origError;

const post = (fields, useEnv = env) => {
  const form = new FormData();
  for (const [k, v] of fields) form.append(k, v);
  return fn.onRequest({
    env: useEnv,
    request: new Request("https://stationerydropwatch.com/api/email-prefs", {
      method: "POST",
      body: form,
      headers: { origin: "https://stationerydropwatch.com" },
    }),
  });
};

const isolateStore = memoryPrefsKv();
const isolateEnv = { ...env, PREFS_TOKENS: isolateStore };
assert.equal(isolateEnv.PREFS_NONCES, undefined);
const isolateTok = await tokens.mintPrefsToken(isolateEnv, { email: EMAIL, purpose: "manage" });
const isolateVerified = await tokens.verifyPrefsToken(isolateEnv, isolateTok);
res = await get("?token=" + isolateTok, isolateEnv);
html = await res.text();
const isolateLoaded = (html.match(/name="loaded" value="([^"]*)"/) || [])[1] || "";
await isolateStore.put("nonce:" + isolateVerified.nonce, "1", { expirationTtl: 60 });
res = await post([
  ["token", isolateTok],
  ["action", "manage"],
  ["loaded", isolateLoaded],
  ["tags[]", "26280763"],
  ["mode", "instant"],
  ["cf-turnstile-response", "tok"],
], isolateEnv);
html = await res.text();
assert.equal(res.status, 400);
assert.match(html, /expired or was already used/);

const nonceGetFail = memoryPrefsKv();
const nonceGetEnv = { ...env, PREFS_TOKENS: nonceGetFail };
const nonceGetTok = await tokens.mintPrefsToken(nonceGetEnv, { email: EMAIL, purpose: "manage" });
nonceGetFail.failGetPrefix = "nonce:";
res = await get("?token=" + nonceGetTok, nonceGetEnv);
assert.equal(res.status, 503);
nonceGetFail.failGetPrefix = "";
res = await get("?token=" + nonceGetTok, { ...nonceGetEnv, MANAGE_LINK_LIMITER: undefined });
assert.equal(res.status, 503);
res = await get("?token=" + nonceGetTok, nonceGetEnv);
html = await res.text();
const nonceLoaded = (html.match(/name="loaded" value="([^"]*)"/) || [])[1] || "";
res = await post([
  ["token", nonceGetTok],
  ["action", "manage"],
  ["loaded", nonceLoaded],
  ["tags[]", "26280763"],
  ["mode", "instant"],
  ["cf-turnstile-response", "tok"],
], {
  ...nonceGetEnv,
  MANAGE_LINK_LIMITER: {
    idFromName: (key) => key,
    get: () => ({ fetch: async () => { throw new Error("storage failed"); } }),
  },
});
assert.equal(res.status, 503);

const consumeStore = memoryPrefsKv();
const consumeLimiter = memoryManageLimiter();
const consumeEnv = { ...env, PREFS_TOKENS: consumeStore, MANAGE_LINK_LIMITER: consumeLimiter };
const consumeTok = await tokens.mintPrefsToken(consumeEnv, { email: EMAIL, purpose: "manage" });
const consumeVerified = await tokens.verifyPrefsToken(consumeEnv, consumeTok);
const consumed = await tokens.consumeNonce(consumeEnv, consumeVerified.nonce, consumeVerified.exp, consumeTok);
assert.equal(consumed.ok, true);
assert.equal(consumeStore.rows.has("prefs:" + consumeTok), false);
assert.equal(consumeStore.rows.has("nonce:" + consumeVerified.nonce), false);
{
  const marker = consumeLimiter.objects.get("used:" + consumeVerified.nonce);
  assert.ok(marker);
  assert.equal(Number(marker.storage.kv.get("used")), consumeVerified.exp);
  assert.equal(marker.storage.nextAlarm, consumeVerified.exp * 1000);
  const replay = await tokens.consumeNonce(consumeEnv, consumeVerified.nonce, consumeVerified.exp, consumeTok);
  assert.equal(replay.ok, false);
  assert.equal(replay.reason, "used");
}

{
  const raceStore = memoryPrefsKv();
  const raceLimiter = memoryManageLimiter();
  const raceEnv = { ...env, PREFS_TOKENS: raceStore, MANAGE_LINK_LIMITER: raceLimiter };
  const raceTok = await tokens.mintPrefsToken(raceEnv, { email: EMAIL, purpose: "manage" });
  const raceVerified = await tokens.verifyPrefsToken(raceEnv, raceTok);
  const results = await Promise.all(Array.from({ length: 12 }, () => (
    tokens.consumeNonce(raceEnv, raceVerified.nonce, raceVerified.exp, raceTok)
  )));
  assert.equal(results.filter((row) => row.ok).length, 1);
  assert.equal(results.filter((row) => row.reason === "used").length, 11);
}

{
  const hangEnv = {
    ...env,
    PREFS_TOKENS: memoryPrefsKv(),
    MANAGE_LINK_LIMITER: {
      idFromName: (key) => key,
      get: () => ({ fetch: () => new Promise(() => {}) }),
    },
  };
  const hangTok = await tokens.mintPrefsToken(hangEnv, { email: EMAIL, purpose: "manage" });
  const hangVerified = await tokens.verifyPrefsToken(hangEnv, hangTok);
  const hung = await tokens.consumeNonce(hangEnv, hangVerified.nonce, hangVerified.exp, hangTok);
  assert.equal(hung.ok, false);
  assert.equal(hung.reason, "unavailable");
}

console.log("opaque prefs tokens: all checks passed");

// An exhausted request must not even start a KV call. A timed-out mint
// cannot fall through to verification or issue a second write.
{
  const { requestBindings } = await import("../site/functions/_deadline.js");
  let writes = 0, reads = 0;
  const mock = { ...env, PREFS_TOKENS: {
    get: () => { reads++; return new Promise(() => {}); },
    put: () => { writes++; return new Promise(() => {}); },
  } };
  const expiredRequest = requestBindings(mock, 0);
  assert.equal((await tokens.verifyPrefsToken(expiredRequest, manage)).reason, "unavailable");
  await assert.rejects(tokens.mintPrefsToken(expiredRequest, { email: EMAIL }), /write failed/);
  assert.deepEqual([reads, writes], [0, 0]);
  await assert.rejects(tokens.mintPrefsToken(requestBindings(mock, 100), {email: EMAIL}), /write failed/);
  assert.equal((await tokens.verifyPrefsToken(requestBindings(mock, 100), manage)).reason, "unavailable");
  assert.deepEqual([reads, writes], [1, 1]);
}
