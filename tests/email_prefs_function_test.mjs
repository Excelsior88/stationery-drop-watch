// Runs site/functions/api/email-prefs.js against a mocked fetch (no network). Exit code 1 on any failed check.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { memoryManageLimiter } from "./memory_manage_limiter.mjs";
import { pathToFileURL } from "node:url";
import path from "node:path";
import { memoryPrefsKv, assertNoEmailInUrl } from "./memory_prefs_kv.mjs";
const fn = await import(pathToFileURL(path.resolve(import.meta.dirname, "../site/functions/api/email-prefs.js")).href);
const tokens = await import(pathToFileURL(path.resolve(import.meta.dirname, "../site/functions/_prefs-token.js")).href);

const prefsClient = await readFile(new URL("../site/assets/email-prefs.js", import.meta.url));
const prefsVersion = createHash("sha256").update(prefsClient).digest("hex").slice(0, 12);
function assertCurrentPrefsScript(html) {
  const urls = [...html.matchAll(/<script src="(\/assets\/email-prefs\.js[^"]*)"/g)].map(match => match[1]);
  assert.deepEqual(urls, [`/assets/email-prefs.js?v=${prefsVersion}`],
    `Update PREFS_SCRIPT to match the browser client (?v=${prefsVersion})`);
}

let calls = [];
let lookup = { subscribers: [{ id: 7, state: "active", email_address: "a@b.co" }] };
let lookupStatus = 200;
let lookupRaw = null;
let turnstileOk = true;
let turnstileHostname = "stationerydropwatch.com";
let subscriberTags = [];
let tagsStatus = 200;
let tagsRaw = null;
let tagsPayload = null;
let tagsFailAfter = 0;
let tagsGetCount = 0;
let sequenceStatus = 200;
let cfSendStatus = 200;
let cfSendPayload = null;
let cfSendThrow = false;
let cfSendHang = false;
let failAddAfter = 0;
let addCount = 0;
let failRemove = false;
let kitWritesNoop = false;
const ITEM_IDS = {};
let nextItemId = 92001;
const TAG_NAMES = {
  26280763: "hobonichi",
  26280764: "dot-grid",
  26280765: "inks",
  27283429: "everyday-notebooks",
  27299974: "field-notes",
  27864106: "tomoe-river-planners",
  27596425: "instant-alerts",
  27596334: "daily-roundup",
  91001: "instant:hobonichi",
  91002: "instant:dot-grid",
  91003: "instant:inks",
  91004: "instant:everyday-notebooks",
  91005: "instant:field-notes",
  91006: "instant:tomoe-river-planners",
};
const MIRROR_IDS = {
  "instant:hobonichi": 91001,
  "instant:dot-grid": 91002,
  "instant:inks": 91003,
  "instant:everyday-notebooks": 91004,
  "instant:field-notes": 91005,
  "instant:tomoe-river-planners": 91006,
};
const logs = [];
const origError = console.error;
console.error = (...args) => { logs.push(args.map(String).join(" ")); };
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  calls.push({ url, init });
  const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });
  if (url.includes("siteverify")) {
    const verdict = { success: turnstileOk };
    if (turnstileHostname !== null) verdict.hostname = turnstileHostname;
    return json(verdict);
  }
  if (url.includes("/v4/subscribers?")) {
    if (lookupRaw != null) return new Response(lookupRaw, { status: lookupStatus, headers: { "content-type": "application/json" } });
    return json(lookup, lookupStatus);
  }
  if (init.method === "GET" && /\/v4\/subscribers\/7\/tags/.test(url)) {
    tagsGetCount += 1;
    if (tagsFailAfter && tagsGetCount > tagsFailAfter) {
      return json({ errors: ["unavailable"] }, 503);
    }
    if (tagsRaw != null) return new Response(tagsRaw, { status: tagsStatus, headers: { "content-type": "application/json" } });
    if (tagsPayload) return json(tagsPayload, tagsStatus);
    return json({ tags: subscriberTags, pagination: { has_next_page: false, per_page: 1000 } }, tagsStatus);
  }
  if (init.method === "POST" && url.endsWith("/v4/tags")) {
    const name = JSON.parse(init.body).name;
    let id = MIRROR_IDS[name] || 0;
    if (!id && name.startsWith("item:")) {
      if (!ITEM_IDS[name]) ITEM_IDS[name] = nextItemId++;
      id = ITEM_IDS[name];
    }
    if (!id) return json({ errors: ["unknown tag"] }, 422);
    TAG_NAMES[id] = name;
    return json({ tag: { id, name } }, 200);
  }
  if (init.method === "POST" && /\/v4\/tags\/\d+\/subscribers\/7$/.test(url)) {
    addCount += 1;
    if (failAddAfter && addCount > failAddAfter) return json({ errors: ["unavailable"] }, 503);
    if (!kitWritesNoop) {
      const id = Number(url.match(/tags\/(\d+)/)[1]);
      if (!subscriberTags.some((tag) => Number(tag.id) === id)) {
        subscriberTags.push({ id, name: TAG_NAMES[id] || "" });
      }
    }
    return json({ subscriber: { id: 7 } }, 201);
  }
  if (init.method === "DELETE" && /\/v4\/tags\/\d+\/subscribers\/7$/.test(url)) {
    if (failRemove) return json({ errors: ["unavailable"] }, 503);
    if (!kitWritesNoop) {
      const id = String(url.match(/tags\/(\d+)/)[1]);
      subscriberTags = subscriberTags.filter((tag) => String(tag.id) !== id);
    }
    return new Response(null, { status: 204 });
  }
  if (init.method === "PUT" && /\/v4\/subscribers\/7$/.test(url)) return json({ subscriber: { id: 7 } }, 200);
  if (init.method === "POST" && /\/v4\/sequences\//.test(url)) return json({ subscriber: { id: 7 } }, sequenceStatus);
  if (init.method === "POST" && url.endsWith("/v4/subscribers")) return json({ subscriber: { id: 7 } }, 200);
  if (url.includes("/email/sending/send")) {
    if (cfSendThrow) throw new Error("cf email network");
    if (cfSendHang === "body") {
      return new Response(new ReadableStream({
        start(controller) {
          controller.enqueue(new TextEncoder().encode('{"success":'));
          init.signal.addEventListener("abort", () => controller.error(init.signal.reason));
        },
      }));
    }
    if (cfSendHang) {
      await new Promise((_, reject) => {
        const signal = init.signal;
        if (signal) {
          if (signal.aborted) reject(Object.assign(new Error("aborted"), { name: "AbortError" }));
          signal.addEventListener("abort", () => reject(Object.assign(new Error("aborted"), { name: "AbortError" })));
        }
      });
    }
    const body = cfSendPayload || {
      success: true,
      errors: [],
      messages: [],
      result: {
        message_id: "<test@example.com>",
        delivered: [],
        permanent_bounces: [],
        queued: ["a@b.co"],
        suppressed_recipients: [],
      },
    };
    return json(body, cfSendStatus);
  }
  return json({}, 404);
};
const prefsKv = memoryPrefsKv();
const env = {
  KIT_API_KEY: "k",
  TURNSTILE_SECRET: "s",
  PREFS_TOKEN_SECRET: "prefs-test-secret",
  CF_EMAIL_API_TOKEN: "cf-email-token",
  CF_ACCOUNT_ID: "acct-test",
  MANAGE_EMAIL_FROM: "admin@stationerydropwatch.com",
  MANAGE_LINK_LIMITER: memoryManageLimiter(),
  PREFS_TOKENS: prefsKv,
};
const SENT = "If that address is subscribed, a management link is on its way";
const reset = () => {
  calls = [];
  lookup = { subscribers: [{ id: 7, state: "active", email_address: "a@b.co" }] };
  lookupStatus = 200;
  lookupRaw = null;
  turnstileOk = true;
  turnstileHostname = "stationerydropwatch.com";
  subscriberTags = [];
  tagsStatus = 200;
  tagsRaw = null;
  tagsPayload = null;
  tagsFailAfter = 0;
  tagsGetCount = 0;
  sequenceStatus = 200;
  cfSendStatus = 200;
  cfSendPayload = null;
  cfSendThrow = false;
  cfSendHang = false;
  failAddAfter = 0;
  addCount = 0;
  failRemove = false;
  kitWritesNoop = false;
  logs.length = 0;
  env.MANAGE_LINK_LIMITER.objects.clear();
};
const cfCalls = () => calls.filter((c) => c.url.includes("/email/sending/send"));
const failRecords = () => prefsKv.writes.filter((row) => String(row.key).startsWith("manage-fail:"));
const assertStrictOrigin = (res) => {
  assert.equal(res.headers.get("referrer-policy"), "strict-origin");
  assert.notEqual(res.headers.get("referrer-policy"), "no-referrer");
};
const loadedFrom = (html) => {
  const m = String(html).match(/name="loaded" value="([^"]*)"/);
  return m ? m[1] : "";
};
const get = (qs, useEnv = env) => fn.onRequest({ env: useEnv, request: new Request("https://stationerydropwatch.com/api/email-prefs" + qs) });
const post = (fields, headers = {}, useEnv = env) => {
  const f = new FormData();
  for (const [k, v] of fields) f.append(k, v);
  return fn.onRequest({
    env: useEnv,
    request: new Request("https://stationerydropwatch.com/api/email-prefs", {
      method: "POST",
      body: f,
      headers: { origin: "https://stationerydropwatch.com", ...headers },
    }),
  });
};
const kitCalls = () => calls.filter((c) => c.url.startsWith("https://api.kit.com/v4/"));
const verifyCalls = () => calls.filter((c) => c.url.includes("siteverify"));
const deletedTagIds = () => kitCalls().filter((c) => c.init.method === "DELETE").map((c) => c.url.match(/tags\/(\d+)/)[1]);
const postedTagIds = () => kitCalls().filter((c) => c.init.method === "POST" && /\/tags\/\d+\/subscribers\/7$/.test(c.url)).map((c) => c.url.match(/tags\/(\d+)/)[1]);
const createdMirrorNames = () => kitCalls().filter((c) => c.init.method === "POST" && c.url.endsWith("/v4/tags")).map((c) => JSON.parse(c.init.body).name);
const mint = async (opts) => {
  const token = await tokens.mintPrefsToken(env, { email: opts.email, purpose: "manage", ttlSec: opts.ttlSec });
  assertNoEmailInUrl(assert, token, opts.email);
  assertNoEmailInUrl(assert, tokens.manageUrl(token), opts.email);
  return token;
};
async function managePost(tok, fields = []) {
  const html = await (await get("?token=" + encodeURIComponent(tok))).text();
  const loaded = loadedFrom(html);
  return post([["token", tok], ["action", "manage"], ["loaded", loaded], ...fields, ["cf-turnstile-response", "tok"]]);
}

// A lost response after the Worker acquired the lease does not spend the link.
// Work against the real limiter with only the transport and stores mocked.
async function interruptedSave(stage) {
  reset();
  const token = await mint({ email: "a@b.co" });
  const alt = await mint({ email: "a@b.co" });
  const fields = [["tags[]", "26280763"], ["mode", "daily"]];
  const loaded = loadedFrom(await (await get("?token=" + token)).text());
  const form = [["action", "manage"], ["token", token], ["loaded", loaded],
    ...fields, ["cf-turnstile-response", "tok"]];
  const ns = env.MANAGE_LINK_LIMITER;
  const clock = Date.now;
  const start = clock();
  let elapsed = 0, entered = false, finish, watchdog;
  const pending = new Promise(resolve => { finish = resolve; });
  const kv = Object.create(prefsKv);
  const limiter = {
    idFromName: ns.idFromName,
    get: id => ({ fetch: async (url, init) => {
      const result = await ns.get(id).fetch(url, init);
      if (url.endsWith("/save") && init.method === "PUT") {
        assert.equal(result.status, 204);
        if (stage === "lost") throw new Error("lost lock response");
        if (stage === "read") elapsed = 24950;
      }
      if (url.includes("/consume?") && stage === "delete") elapsed = 24950;
      return result;
    } }),
  };
  kv.get = key => {
    if (key.startsWith("nonce:") && stage === "read") { entered = true; return pending; }
    return prefsKv.get(key);
  };
  kv.delete = key => {
    if (stage === "delete") { entered = true; return pending; }
    return prefsKv.delete(key);
  };
  try {
    Date.now = () => start + elapsed;
    const response = await Promise.race([
      post(form, {}, { ...env, PREFS_TOKENS: kv, MANAGE_LINK_LIMITER: limiter }),
      new Promise((_, reject) => {
        watchdog = setTimeout(() => reject(new Error("Exceeded remaining budget at " + stage)), 1000);
      }),
    ]);
    clearTimeout(watchdog);
    assert.equal(response.status, 503);
    assert.equal(entered, stage !== "lost");
    assert.doesNotMatch(await response.text(), /Preference saved|confirmed-watch-items/);
    const state = await tokens.verifyPrefsToken(env, token);
    assert.equal(state.ok, true);
    assert.equal((await tokens.nonceConsumed(env, state.nonce)).consumed, stage === "delete");
    if (stage === "delete") {
      // The marker was committed but cleanup is outstanding. Even a stale KV
      // copy cannot authorize another write, and a second link stays unused.
      assert.equal((await get("?token=" + token)).status, 400);
      assert.equal((await managePost(alt, fields)).status, 409);
      assert.ok(prefsKv.rows.has("prefs:" + alt));
    } else if (stage === "lost") {
      const retry = await post(form);
      assert.equal(retry.status, 409);
      const body = await retry.text();
      assert.match(body, /Wait a minute, then reopen your link/);
      assert.doesNotMatch(body, /expired or was already used/);
      assert.equal((await get("?token=" + token)).status, 200);
      prefsKv.failGetPrefix = "nonce:";
      try { assert.equal((await post(form)).status, 503); }
      finally { prefsKv.failGetPrefix = ""; }
    }
    elapsed = 61000;
    finish(null);
    await new Promise(resolve => setImmediate(resolve));
    assert.ok(kitCalls().every(c => c.init.method === "GET"));
    assert.equal((await managePost(stage === "delete" ? alt : token, fields)).status, 200);
    assert.deepEqual(postedTagIds().filter(id => id === "26280763"), ["26280763"]);
  } finally {
    clearTimeout(watchdog);
    Date.now = clock;
    finish(null);
  }
}
for (const stage of ["lost", "read", "delete"]) await interruptedSave(stage);

// A failed alarm registration must leave no orphaned record or second writer.
{
  const ns = memoryManageLimiter(), stub = ns.get("save:alarm");
  const storage = ns.objects.get("save:alarm").storage;
  const headers = { "X-SDW-Claim": "e".repeat(64), "X-SDW-Owner": crypto.randomUUID() };
  const lock = () => stub.fetch("https://limiter.internal/save", { method: "PUT", headers });
  const original = storage.setAlarm;
  storage.setAlarm = async () => { throw new Error("alarm failed"); };
  await assert.rejects(lock(), /alarm failed/);
  assert.equal(storage.kv.get("save"), undefined);
  storage.setAlarm = original;
  assert.equal((await lock()).status, 204);
  assert.equal(storage.nextAlarm, storage.kv.get("save").until);
}

// The state proof must use the exact encoding and bind this link and its tags.
reset();
{
  const tok = await mint({ email: "a@b.co" });
  const loaded = loadedFrom(await (await get("?token=" + tok)).text());
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
  const alias = loaded.slice(0, -1) + alphabet[alphabet.indexOf(loaded.at(-1)) + 1];
  assert.deepEqual(Buffer.from(alias, "base64url"), Buffer.from(loaded, "base64url"));
  for (const bad of [alias, loaded + "=", "!" + loaded.slice(1),
    (loaded[0] === "Z" ? "Y" : "Z") + loaded.slice(1)]) {
    const res = await post([["token", tok], ["action", "manage"], ["loaded", bad],
      ["tags[]", "26280763"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
    assert.equal(res.status, 409);
  }
  assert.equal(prefsKv.rows.has("prefs:" + tok), true);
  assert.ok(kitCalls().every(c => c.init.method === "GET"));
}

// Even the link delivery and its error record share the original request clock.
reset();
{
  const clock = Date.now;
  const start = clock();
  let elapsed = 0;
  const kv = Object.create(prefsKv);
  kv.get = async key => {
    const row = await prefsKv.get(key);
    if (key.startsWith("prefs:")) elapsed = 24950;
    return row;
  };
  const realFetch = globalThis.fetch;
  let aborted = false, attempts = 0, watchdog;
  const before = failRecords().length;
  try {
    Date.now = () => start + elapsed;
    globalThis.fetch = (url, init) => {
      if (!url.includes("/email/sending/send")) return realFetch(url, init);
      attempts++;
      init.signal.addEventListener("abort", () => { aborted = true; elapsed = 25000; });
      return new Promise(() => {});
    };
    const response = await Promise.race([
      post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]],
        {}, { ...env, PREFS_TOKENS: kv }),
      new Promise((_, reject) => {
        watchdog = setTimeout(() => reject(new Error("Management email exceeded budget")), 1000);
      }),
    ]);
    assert.equal(response.status, 200);
    assert.equal(attempts, 1);
    assert.equal(aborted, true);
    assert.equal(failRecords().length, before);
  } finally {
    clearTimeout(watchdog);
    Date.now = clock;
    globalThis.fetch = realFetch;
  }
}

reset();
let r = await get("");
let t = await r.text();
assert.equal(r.status, 200);
assert.equal(calls.length, 0);
assertStrictOrigin(r);
assert.match(t, /Manage existing alerts/);
assert.match(t, /admin@stationerydropwatch.com/);
assert.match(t, /name="action" value="request"/);
assert.match(t, /class="cf-turnstile"/);
assert.match(t, /data-size="flexible"/);
assert.doesNotMatch(t, /data-size="compact"/);
assert.match(t, /\.cf-turnstile\{[^}]*min-width:min\(100%,300px\)/);
assert.match(t, /\.cf-turnstile iframe\{[^}]*max-width:100%/);
assert.doesNotMatch(t, /name="email" value=/);
assert.match(t, /<button class="btn" type="submit">Email me a management link<\/button>/);
assert.match(t, /<a class="back-link" href="https:\/\/stationerydropwatch.com\/">Back to the site<\/a>/);
assert.doesNotMatch(t, /<a class="btn" href="https:\/\/stationerydropwatch.com\/">Back to the site<\/a>/);
assert.match(t, /\.back-link\{[^}]*text-decoration:underline/);
assert.match(t, /\.btn\{[^}]*background:#a8452e/);

reset();
r = await get("?email=A%40B.co&mode=daily");
t = await r.text();
assert.equal(r.status, 303);
assert.equal(r.headers.get("location"), "/api/email-prefs");
assert.equal(r.headers.get("cache-control"), "no-store");
assertStrictOrigin(r);
assert.equal(calls.length, 0);
assert.doesNotMatch(t, /a@b.co/i);
assert.doesNotMatch(String(r.headers.get("location") || ""), /a@b.co|email=|mode=/i);

reset();
r = await get("?mode=instant");
t = await r.text();
assert.equal(r.status, 303);
assert.equal(r.headers.get("location"), "/api/email-prefs");
assert.doesNotMatch(t + String(r.headers.get("location") || ""), /mode=instant/);

reset();
r = await get("?email=A%40B.co&mode=daily&token=abc");
t = await r.text();
assert.equal(r.status, 400);
assert.match(t, /incomplete or invalid/);
assert.doesNotMatch(t, /a@b.co/i);

reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
const dailyTok = await mint({ email: "a@b.co" });
r = await get("?token=" + encodeURIComponent(dailyTok));
t = await r.text();
assert.equal(r.status, 200);
assert.ok(kitCalls().every((c) => c.init.method === "GET"));
assert.match(t, /Manage existing alerts/);
assert.match(t, /<form method="POST" action="\/api\/email-prefs"/);
assert.match(t, /name="token"/);
assert.doesNotMatch(t, /name="email"/);
assert.doesNotMatch(t, /a@b.co/);
assert.match(t, />Save</);
assert.doesNotMatch(t, /Switch to once-a-day evening roundup/);
assert.match(t, /class="cf-turnstile"/);
assert.match(t, /data-size="flexible"/);
assert.doesNotMatch(t, /data-size="compact"/);
assert.match(t, /\.cf-turnstile\{[^}]*max-width:100%/);
assert.match(t, /\.cf-turnstile iframe\{[^}]*max-width:100%/);
assert.equal(r.headers.get("cache-control"), "no-store");
assert.match(r.headers.get("content-security-policy"), /form-action 'self'/);
assert.equal(r.headers.get("set-cookie"), null);
assertStrictOrigin(r);

reset();
{
  const cadenceTok = "cd".repeat(32);
  await prefsKv.put("prefs:" + cadenceTok, JSON.stringify({
    v: 1, e: "a@b.co", p: "cadence", m: "daily",
    exp: Math.floor(Date.now() / 1000) + 3600, n: "ab".repeat(16),
  }), { expirationTtl: 3600 });
  r = await get("?token=" + cadenceTok);
  t = await r.text();
  assert.equal(r.status, 400);
  assert.match(t, /incomplete or invalid/);
  assert.doesNotMatch(t, /Switch to once-a-day|Confirm/);
  r = await post([["token", cadenceTok], ["mode", "daily"], ["action", "cadence"], ["cf-turnstile-response", "tok"]]);
  assert.equal(r.status, 400);
  assert.equal(kitCalls().filter((c) => c.init.method !== "GET").length, 0);
}

reset();
r = await get("?token=not-a-valid-token");
assert.equal(r.status, 400);
assert.equal(kitCalls().length, 0);

reset();
r = await get("?token=" + encodeURIComponent("eyJ2IjoxLCJlIjoiYUBiLmNvIn0.abc123"));
t = await r.text();
assert.equal(r.status, 400);
assert.match(t, /incomplete or invalid/);
assert.equal(kitCalls().length, 0);
assert.doesNotMatch(t, /a@b.co/);

reset();
const expired = await mint({ email: "a@b.co", ttlSec: -10 });
r = await get("?token=" + encodeURIComponent(expired));
t = await r.text();
assert.equal(r.status, 400);
assert.match(t, /expired or was already used/);
assert.equal(kitCalls().length, 0);

reset();
r = await get("?token=" + encodeURIComponent(dailyTok), { KIT_API_KEY: "k", TURNSTILE_SECRET: "s" });
assert.equal(r.status, 503);

reset();
r = await post([["email", "A@B.co"], ["mode", "daily"]]);
t = await r.text();
assert.equal(r.status, 400);
assert.match(t, /anti-spam check/);
assert.equal(kitCalls().length, 0);
assert.equal(verifyCalls().length, 0);

reset();
turnstileOk = false;
r = await managePost(dailyTok, [["tags[]", "26280763"], ["mode", "instant"]]);
assert.equal(r.status, 400);
assert.equal(kitCalls().filter((c) => c.init.method !== "GET").length, 0);

reset();
turnstileHostname = "stationery-drop-watch.pages.dev";
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
r = await managePost(dailyTok, [["tags[]", "26280763"], ["mode", "instant"]]);
assert.equal(r.status, 400);
assert.equal(kitCalls().filter((c) => c.init.method !== "GET").length, 0);

reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
const dailyTok2 = await mint({ email: "a@b.co" });
r = await managePost(dailyTok2, [["tags[]", "26280763"], ["mode", "daily"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /Preference saved/);
assert.equal(verifyCalls().length, 1);
assert.ok(kitCalls().some((c) => c.url.includes("/v4/subscribers?email_address=a%40b.co")));
assert.ok(kitCalls().some((c) => c.url.endsWith("/tags/27596334/subscribers/7") && c.init.method === "POST"));
assert.ok(kitCalls().some((c) => c.url.endsWith("/tags/27596425/subscribers/7") && c.init.method === "DELETE"));
assert.doesNotMatch(t, /KIT_API_KEY|X-Kit-Api-Key|TURNSTILE_SECRET|prefs-test-secret/);
assert.doesNotMatch(t, /a@b.co/);
assert.equal(env.PREFS_NONCES, undefined);
assert.equal([...prefsKv.rows.keys()].some((key) => key.startsWith("nonce:")), false);
assert.equal(prefsKv.rows.has("prefs:" + dailyTok2), false);
{
  const usedNames = [...env.MANAGE_LINK_LIMITER.objects.keys()].filter((name) => String(name).startsWith("used:"));
  assert.equal(usedNames.length, 1);
  const marker = env.MANAGE_LINK_LIMITER.objects.get(usedNames[0]);
  assert.ok(Number(marker.storage.kv.get("used")) > Math.floor(Date.now() / 1000));
  assert.equal(marker.storage.kv.get("expires"), undefined);
  const stored = JSON.stringify([marker.storage.kv.get("used")]);
  assert.doesNotMatch(stored, /a@b\.co/);
  assert.equal(stored.includes(dailyTok2), false);
}

reset();
r = await post([["token", dailyTok2], ["action", "manage"], ["loaded", "x"], ["tags[]", "26280763"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
t = await r.text();
assert.equal(r.status, 400);
assert.match(t, /incomplete or invalid|expired or was already used/);

reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596334, name: "daily-roundup" },
];
const instantTok2 = await mint({ email: "a@b.co" });
r = await managePost(instantTok2, [["tags[]", "26280763"], ["mode", "instant"]]);
assert.equal(r.status, 200);
assert.ok(postedTagIds().includes("27596425"));
assert.ok(deletedTagIds().includes("27596334"));

reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
{
  const tok = await mint({ email: "a@b.co" });
  const html = await (await get("?token=" + encodeURIComponent(tok))).text();
  const loaded = loadedFrom(html);
  const f = new FormData();
  f.append("token", tok);
  f.append("action", "manage");
  f.append("loaded", loaded);
  f.append("tags[]", "26280763");
  f.append("mode", "daily");
  f.append("cf-turnstile-response", "tok");
  r = await fn.onRequest({
    env,
    request: new Request("https://stationerydropwatch.com/api/email-prefs", {
      method: "POST",
      body: f,
      headers: { referer: "https://stationerydropwatch.com/api/email-prefs?token=redacted" },
    }),
  });
}
assert.equal(r.status, 200);

reset();
r = await post([["token", dailyTok], ["action", "manage"], ["cf-turnstile-response", "tok"]], { origin: "https://evil.example" });
assert.equal(r.status, 403);
assert.equal(calls.length, 0);
reset();
r = await post([["token", dailyTok], ["action", "manage"], ["cf-turnstile-response", "tok"]], { origin: "null" });
assert.equal(r.status, 403);
assert.equal(calls.length, 0);
reset();
r = await fn.onRequest({
  env,
  request: new Request("https://stationerydropwatch.com/api/email-prefs", {
    method: "POST",
    body: (() => { const f = new FormData(); f.append("token", dailyTok); f.append("action", "manage"); f.append("cf-turnstile-response", "tok"); return f; })(),
  }),
});
assert.equal(r.status, 403);
assert.equal(calls.length, 0);

reset();
lookup = { subscribers: [] };
subscriberTags = [];
const unknownTok = await mint({ email: "nobody@example.com" });
r = await managePost(unknownTok, [["tags[]", "26280763"], ["mode", "instant"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /Preference saved/);
assert.match(t, /If this address is on our restock list/);
assert.equal(kitCalls().filter((c) => c.init.method !== "GET").length, 0);
assert.doesNotMatch(t, /not subscribed|no subscriber|unknown/i);
assert.doesNotMatch(t, /confirmed-watch-items/);

const missingItemsTok = await mint({ email: "nobody@example.com", purpose: "manage" });
r = await managePost(missingItemsTok, [["items[]", "original-a6-en"], ["mode", "instant"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.doesNotMatch(t, /confirmed-watch-items/, "a neutral reply cannot erase an unverified draft");

for (const state of ["cancelled", "inactive", "bounced", "complained"]) {
  reset();
  lookup = { subscribers: [{ id: 7, state, email_address: "a@b.co" }] };
  const tok = await mint({ email: "a@b.co" });
  r = await managePost(tok, [["tags[]", "26280763"], ["mode", "instant"]]);
  t = await r.text();
  assert.equal(r.status, 200, state);
  assert.equal(kitCalls().filter((c) => c.init.method === "POST" || c.init.method === "DELETE").length, 0, state);
  assert.match(t, /Preference saved/);
}

reset();
r = await post([["token", "bogus"], ["action", "manage"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 400);
assert.equal(kitCalls().length, 0);

reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
const failTok = await mint({ email: "a@b.co" });
{
  const html = await (await get("?token=" + encodeURIComponent(failTok))).text();
  const loaded = loadedFrom(html);
  lookupStatus = 500;
  r = await post([["token", failTok], ["action", "manage"], ["loaded", loaded], ["tags[]", "26280763"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
}
t = await r.text();
assert.equal(r.status, 502);
assert.match(t, /couldn(?:'|&#39;)t update that preference/);
assert.doesNotMatch(t, /KIT_API_KEY|X-Kit-Api-Key|TURNSTILE_SECRET/);

// Unsigned email+mode POST must not change Kit tags.
reset();
r = await post([["email", "a@b.co"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 400);
assert.equal(kitCalls().length, 0);

// SDW-08 request flow stays neutral and only emails active subscribers.
reset();
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /If that address is subscribed, a management link is on its way/);
assert.match(t, /admin@stationerydropwatch.com/);
assert.doesNotMatch(t, /we sent a management link/);
assert.ok(kitCalls().some((c) => c.url.includes("/v4/subscribers?")));
assert.equal(cfCalls().length, 1);
assert.ok(!kitCalls().some((c) => /\/sequences\//.test(c.url)));
assert.doesNotMatch(t, /a@b.co/);
{
  const send = cfCalls()[0];
  assert.match(send.url, /\/accounts\/acct-test\/email\/sending\/send$/);
  assert.equal(send.init.headers.authorization, "Bearer cf-email-token");
  const payload = JSON.parse(send.init.body);
  assert.equal(payload.to, "a@b.co");
  assert.deepEqual(payload.from, { address: "admin@stationerydropwatch.com", name: "Stationery Drop Watch" });
  assert.equal(payload.subject, "Your Stationery Drop Watch management link");
  assert.match(payload.text, /Stationery Drop Watch/);
  assert.match(payload.text, /expires in 1 day and works once/);
  assert.match(payload.text, /If you didn't ask for this, you can ignore this email/);
  assert.doesNotMatch(payload.text, /[\u{1F300}-\u{1FAFF}]/u);
  const manageUrl = payload.text.match(/https:\/\/stationerydropwatch.com\/api\/email-prefs\?token=[0-9a-f]{64}/)[0];
  assertNoEmailInUrl(assert, manageUrl, "a@b.co");
  assert.match(payload.html, /Stationery Drop Watch/);
}

reset();
lookup = { subscribers: [] };
r = await post([["action", "request"], ["email", "nobody@example.com"], ["cf-turnstile-response", "tok"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /If that address is subscribed, a management link is on its way/);
assert.equal(cfCalls().length, 0);
assert.equal(failRecords().filter((row) => row.key !== "manage-fail:last").length, failRecords().length);
{
  const beforeUnknown = failRecords().length;
  reset();
  lookup = { subscribers: [] };
  r = await post([["action", "request"], ["email", "nobody@example.com"], ["cf-turnstile-response", "tok"]]);
  assert.equal(failRecords().length, beforeUnknown);
}

reset();
lookup = { subscribers: [{ id: 7, state: "cancelled", email_address: "a@b.co" }] };
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /management link/);
assert.equal(cfCalls().length, 0);

// Manage token GET is read-only and shows current trackers.
reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
const manageTok = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(manageTok));
t = await r.text();
assert.equal(r.status, 200);
assertCurrentPrefsScript(t);
assert.ok(kitCalls().every((c) => c.init.method === "GET"));
assert.match(t, /Manage existing alerts/);
assert.match(t, /name="tags\[\]" value="26280763" checked/);
assert.match(t, /name="loaded" value="[^"]+"/);
assert.match(t, />Save</);
assert.doesNotMatch(t, /a@b.co/);

reset();
subscriberTags = [
  { id: 92001, name: "item:weeks-midnight-blue" },
  { id: 27596425, name: "instant-alerts" },
];
const manageItems = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(manageItems));
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /Selected items/);
assert.match(t, /id="prefs-summary"/);
assert.match(t, /id="prefs-cadence-daily"[^>]*disabled/);
assert.match(t, /Item alerts need Instant delivery/);
assert.match(t, /tracker checkboxes are paused/);
assert.match(t, /Weeks · Colors: Midnight Blue/);
assert.match(t, /Item alerts need Instant delivery/);
assert.match(t, /tracker checkboxes are paused/);
assert.doesNotMatch(t, /While any watched item is checked, alerts stay Instant for those items only/);
assert.match(t, /Find an eligible item to add/);
assert.ok(kitCalls().every((c) => c.init.method === "GET"));

reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
  { id: 99999, name: "some-other-tag" },
];
const manageTok2 = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(manageTok2));
t = await r.text();
const loaded2 = loadedFrom(t);
assert.ok(loaded2);
r = await post([
  ["token", manageTok2],
  ["action", "manage"],
  ["loaded", loaded2],
  ["tags[]", "26280765"],
  ["mode", "daily"],
  ["cf-turnstile-response", "tok"],
]);
assert.equal(r.status, 200);
assert.ok(postedTagIds().includes("26280765"));
assert.ok(postedTagIds().includes("27596334"));
assert.doesNotMatch(await r.text(), /confirmed-watch-items/, "tracker-only save leaves saved items alone");

// R8: a failed Kit lookup must not render an editable Save form, and a follow-up POST cannot wipe unseen tags.
reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 26280765, name: "inks" },
  { id: 27596425, name: "instant-alerts" },
];
lookupStatus = 500;
const failManage = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(failManage));
t = await r.text();
assert.equal(r.status, 503);
assert.match(t, /couldn(?:'|&#39;)t load your current alert choices/);
assert.match(t, /Try again/);
assert.doesNotMatch(t, />Save</);
assert.doesNotMatch(t, /name="tags\[\]"/);
assert.doesNotMatch(t, /name="loaded"/);
lookupStatus = 200;
r = await post([
  ["token", failManage],
  ["action", "manage"],
  ["tags[]", "26280764"],
  ["mode", "instant"],
  ["cf-turnstile-response", "tok"],
]);
t = await r.text();
assert.equal(r.status, 409);
assert.deepEqual(deletedTagIds(), []);
assert.deepEqual(postedTagIds(), []);
assert.ok(subscriberTags.some((tag) => tag.id === 26280763));
assert.ok(subscriberTags.some((tag) => tag.id === 26280765));

reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
tagsStatus = 500;
const failTags = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(failTags));
t = await r.text();
assert.equal(r.status, 503);
assert.doesNotMatch(t, />Save</);
tagsStatus = 200;
r = await get("?token=" + encodeURIComponent(failTags));
t = await r.text();
assert.equal(r.status, 200);
const loadedRetry = loadedFrom(t);
assert.ok(loadedRetry);
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 26280765, name: "inks" },
  { id: 27596425, name: "instant-alerts" },
];
r = await post([
  ["token", failTags],
  ["action", "manage"],
  ["loaded", loadedRetry],
  ["tags[]", "26280763"],
  ["mode", "instant"],
  ["cf-turnstile-response", "tok"],
]);
assert.equal(r.status, 409);
assert.deepEqual(deletedTagIds(), []);
assert.ok(subscriberTags.some((tag) => tag.id === 26280765));

// Body limits
reset();
r = await fn.onRequest({
  env,
  request: new Request("https://stationerydropwatch.com/api/email-prefs", {
    method: "POST",
    headers: { origin: "https://stationerydropwatch.com", "content-type": "application/json", "content-length": "20000" },
    body: JSON.stringify({ action: "request", email: "a@b.co" }),
  }),
});
assert.equal(r.status, 413);
assert.equal(kitCalls().length, 0);

reset();
{
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode("x".repeat(17000)));
      controller.close();
    },
  });
  r = await fn.onRequest({
    env,
    request: new Request("https://stationerydropwatch.com/api/email-prefs", {
      method: "POST",
      headers: { origin: "https://stationerydropwatch.com", "content-type": "application/json" },
      body: stream,
      duplex: "half",
    }),
  });
  assert.equal(r.status, 413);
  assert.equal(kitCalls().length, 0);
}

reset();
r = await fn.onRequest({
  env,
  request: new Request("https://stationerydropwatch.com/api/email-prefs", {
    method: "POST",
    headers: { origin: "https://stationerydropwatch.com", "content-type": "application/json" },
    body: "{bad",
  }),
});
assert.equal(r.status, 400);
assert.equal(kitCalls().length, 0);

// R9: provider rejection keeps a uniform public reply and records a 30-day fail without email/token.
reset();
cfSendStatus = 500;
cfSendPayload = { success: false, errors: [{ code: 10002, message: "email.sending.error.internal_server" }], result: null };
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /If that address is subscribed, a management link is on its way/);
assert.doesNotMatch(t, /we sent a management link/);
assert.doesNotMatch(t, /a@b.co/);
assert.ok(logs.some((line) => /manage_email_send_failed/.test(line) && /cf_email_rejected/.test(line)));
assert.ok(logs.every((line) => !/a@b\.co/i.test(line) && !/token=/i.test(line) && !/manage_url/.test(line)));
{
  const recorded = failRecords().at(-1);
  assert.ok(recorded);
  assert.equal(recorded.expirationTtl, 30 * 24 * 3600);
  assert.doesNotMatch(recorded.key, /last$/);
  assert.doesNotMatch(recorded.value, /a@b\.co/i);
  assert.equal(prefsKv.rows.has("manage-fail:last"), false);
  const parsed = JSON.parse(recorded.value);
  assert.equal(parsed.reason, "cf_email_rejected");
  assert.equal(parsed.status, 500);
  assert.ok(parsed.at);
  assert.equal("email" in parsed, false);
}

reset();
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]], {}, {
  KIT_API_KEY: "k", TURNSTILE_SECRET: "s", PREFS_TOKEN_SECRET: "prefs-test-secret", PREFS_TOKENS: prefsKv,
});
t = await r.text();
assert.equal(r.status, 503);
assert.match(t, /unavailable just now/);
assert.match(t, /admin@stationerydropwatch.com/);
assert.ok(logs.some((line) => /manage_email_unconfigured/.test(line)));
assert.ok(logs.every((line) => !/a@b\.co/i.test(line)));
assert.equal(kitCalls().length, 0);
assert.equal(cfCalls().length, 0);

reset();
lookup = { subscribers: [] };
r = await post([["action", "request"], ["email", "nobody@example.com"], ["cf-turnstile-response", "tok"]], {}, {
  KIT_API_KEY: "k", TURNSTILE_SECRET: "s", PREFS_TOKEN_SECRET: "prefs-test-secret", PREFS_TOKENS: prefsKv,
});
assert.equal(r.status, 503);
assert.equal(kitCalls().length, 0);

reset();
r = await get("", {
  KIT_API_KEY: "k", TURNSTILE_SECRET: "s", PREFS_TOKEN_SECRET: "prefs-test-secret", PREFS_TOKENS: prefsKv,
});
t = await r.text();
assert.equal(r.status, 503);
assert.match(t, /unavailable just now/);
assert.match(t, /admin@stationerydropwatch.com/);
assert.doesNotMatch(t, /name="action" value="request"/);
assertStrictOrigin(r);

// R9 / SDW-09: a mid-save Kit failure reports honestly and offers a fresh-link recovery path.
reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
  { id: 91001, name: "instant:hobonichi" },
];
const failSaveTok = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(failSaveTok));
t = await r.text();
const loadedFailSave = loadedFrom(t);
assert.doesNotMatch(t, /confirmed-watch-items/);
failAddAfter = 1;
r = await post([
  ["token", failSaveTok],
  ["action", "manage"],
  ["loaded", loadedFailSave],
  ["items[]", "weeks-midnight-blue"],
  ["items[]", "original-a6-en"],
  ["mode", "instant"],
  ["cf-turnstile-response", "tok"],
]);
t = await r.text();
assert.equal(r.status, 502);
assert.match(t, /We couldn(?:'|&#39;)t finish updating those preferences/);
assert.match(t, /Some changes may already have been applied/);
assert.match(t, /Last settings we could verify/);
assert.match(t, /Current tags[^<]*Hobonichi/);
assert.match(t, /Requested/);
assert.doesNotMatch(t, /confirmed-watch-items/);
assert.match(t, /Request a new management link/);
assert.match(t, /already been used/);
assert.equal((t.match(/already been used/g) || []).length, 1);
assert.equal((t.match(/review the current choices and save again/g) || []).length, 1);
assert.match(t, /href="\/api\/email-prefs"/);
assert.doesNotMatch(t, /try again in a few minutes/i);
assert.doesNotMatch(t, /Preference saved/);
assert.doesNotMatch(t, /Reload this page/);
assert.ok(!logs.join("\n").includes("a@b.co"));
assert.ok(!logs.join("\n").includes(failSaveTok));
assert.ok(postedTagIds().length >= 1);
assert.deepEqual(deletedTagIds(), []);
r = await post([
  ["token", failSaveTok],
  ["action", "manage"],
  ["loaded", loadedFailSave],
  ["tags[]", "26280763"],
  ["mode", "instant"],
  ["cf-turnstile-response", "tok"],
]);
t = await r.text();
assert.equal(r.status, 400);
assert.match(t, /incomplete or invalid|expired or was already used/);
assert.doesNotMatch(t, /Preference saved/);

// SDW-08: human-readable held names, ineligible explanation, search/add, reject unknown ids.
reset();
subscriberTags = [
  { id: 92001, name: "item:weeks-midnight-blue" },
  { id: 92002, name: "item:nt-tsuki-160" },
  { id: 27596425, name: "instant-alerts" },
];
ITEM_IDS["item:weeks-midnight-blue"] = 92001;
ITEM_IDS["item:nt-tsuki-160"] = 92002;
const namedTok = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(namedTok));
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /Weeks · Colors: Midnight Blue/);
assert.match(t, /Notebook Therapy · Tsuki 160GSM Bullet Journal/);
assert.match(t, /no longer monitored for individual alerts/);
assert.doesNotMatch(t, /name="items\[\]" value="nt-tsuki-160"/);

r = await get("?token=" + encodeURIComponent(namedTok) + "&q=Original%20A6");
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /Original A6 book \(English\)|original-a6-en/);
assert.match(t, /name="items\[\]" value="original-a6-en"/);

// Multi-word item search ignores punctuation between label parts and matches every token.
reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
const searchTok = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(searchTok));
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /data-size="flexible"/);
assert.doesNotMatch(t, /data-size="compact"/);
assert.match(t, /\*,\*::before,\*::after\{box-sizing:border-box\}/);
assert.match(t, /input\[type=email\],input\[type=search\]\{width:100%;max-width:100%/);
assert.match(t, /\.cf-turnstile\{[^}]*width:100%;max-width:100%/);
assert.match(t, /\.cf-turnstile iframe\{[^}]*max-width:100%/);

async function searchItems(qs) {
  const res = await get("?token=" + encodeURIComponent(searchTok) + "&q=" + encodeURIComponent(qs));
  const html = await res.text();
  assert.equal(res.status, 200, qs);
  return html;
}
function addIds(html) {
  return [...html.matchAll(/data-add-item="([^"]+)"/g)].map((m) => m[1]);
}

t = await searchItems("leo lionni");
assert.ok(addIds(t).includes("weeks-lionni-frederick"), "leo lionni");
assert.match(t, /Weeks · Leo Lionni: Frederick \(Poet\)/);

t = await searchItems("weeks leo lionni");
assert.ok(addIds(t).includes("weeks-lionni-frederick"), "weeks leo lionni");
assert.match(t, /name="items\[\]" value="weeks-lionni-frederick"/);
assert.doesNotMatch(t, /No eligible items match that search/);

t = await searchItems("lionni leo weeks");
assert.ok(addIds(t).includes("weeks-lionni-frederick"), "reversed word order");

t = await searchItems("WeEkS LeO LiOnNi");
assert.ok(addIds(t).includes("weeks-lionni-frederick"), "mixed case");

t = await searchItems("weeks · leo lionni: frederick (poet)");
assert.ok(addIds(t).includes("weeks-lionni-frederick"), "punctuation in query");

t = await searchItems("weeks lionni-frederick");
assert.ok(addIds(t).includes("weeks-lionni-frederick"), "hyphenated id tokens");

t = await searchItems("weeks rhodia");
assert.ok(!addIds(t).includes("weeks-lionni-frederick"), "non-matching multi-word");
assert.match(t, /No eligible items match that search/);

t = await searchItems("leo lionni planner");
assert.ok(!addIds(t).includes("weeks-lionni-frederick"), "extra non-matching token");
assert.match(t, /No eligible items match that search/);

t = await searchItems("···");
assert.equal(addIds(t).length, 0);
assert.match(t, /No eligible items match that search/);

t = await searchItems("weeks");
assert.ok(addIds(t).length <= 25);
assert.ok(addIds(t).length > 0);

const loadedNamed = loadedFrom(await (await get("?token=" + encodeURIComponent(namedTok))).text());
r = await post([
  ["token", namedTok],
  ["action", "manage"],
  ["loaded", loadedNamed],
  ["items[]", "weeks-midnight-blue"],
  ["items[]", "original-a6-en"],
  ["mode", "instant"],
  ["cf-turnstile-response", "tok"],
]);
assert.equal(r.status, 200);
assert.ok(createdMirrorNames().includes("item:original-a6-en"));
t = await r.text();
assert.match(t, /id="confirmed-watch-items"/);
assertCurrentPrefsScript(t);
assert.deepEqual(JSON.parse(t.match(/data-items="([^"]+)"/)[1].replaceAll("&quot;", '"')).sort(),
  ["original-a6-en", "weeks-midnight-blue"]);
assert.ok(!t.includes(namedTok) && !t.includes("a@b.co"));

reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
const rejectTok = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(rejectTok));
const loadedReject = loadedFrom(await r.text());
r = await post([
  ["token", rejectTok],
  ["action", "manage"],
  ["loaded", loadedReject],
  ["items[]", "nt-tsuki-160"],
  ["mode", "instant"],
  ["cf-turnstile-response", "tok"],
]);
t = await r.text();
assert.equal(r.status, 400);
assert.match(t, /isn(?:'|&#39;)t one we currently monitor/);
assert.doesNotMatch(t, /confirmed-watch-items/);
assert.equal(kitCalls().filter((c) => c.init.method === "POST" || c.init.method === "DELETE").length, 0);

// SDW-09: more than 10 held items are all shown and are not deleted on a refused save.
reset();
const manyItems = [
  "weeks-midnight-blue", "original-a6-en", "cousin-a5-en", "planner-a6-en", "weeks-starlight",
  "weeks-sea-glass", "ao-majestic-skies", "fn-original-kraft", "lt-hardcover-a5", "rhodia-goalbook",
  "stalogy-365-a5",
];
subscriberTags = manyItems.map((id, i) => ({ id: 93000 + i, name: `item:${id}` }));
subscriberTags.push({ id: 27596425, name: "instant-alerts" });
const manyTok = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(manyTok));
t = await r.text();
assert.equal(r.status, 200);
for (const id of manyItems) assert.match(t, new RegExp(`name="items\\[\\]" value="${id}" checked`));
assert.match(t, /currently watches 11 individual items/);
assert.match(t, /none are dropped silently/);
const loadedMany = loadedFrom(t);
r = await post([
  ["token", manyTok],
  ["action", "manage"],
  ["loaded", loadedMany],
  ...manyItems.map((id) => ["items[]", id]),
  ["mode", "instant"],
  ["cf-turnstile-response", "tok"],
]);
t = await r.text();
assert.equal(r.status, 400);
assert.match(t, /up to 10 items/);
assert.deepEqual(deletedTagIds(), []);
assert.equal(subscriberTags.filter((tag) => String(tag.name).startsWith("item:")).length, 11);

// A3: valid empty Kit collections still load a blank management form.
reset();
lookup = { subscribers: [] };
subscriberTags = [];
const emptyTok = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(emptyTok));
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, />Save</);
assert.match(t, /No currently monitored individual items are selected/);
assert.doesNotMatch(t, /couldn(?:'|&#39;)t load your current alert choices/);

reset();
subscriberTags = [];
tagsPayload = { tags: [], pagination: { has_next_page: false } };
const emptyTagsTok = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(emptyTagsTok));
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, />Save</);

async function assertManageReadFails(setup) {
  reset();
  setup();
  const tok = await mint({ email: "a@b.co", purpose: "manage" });
  const res = await get("?token=" + encodeURIComponent(tok));
  const html = await res.text();
  assert.equal(res.status, 503);
  assert.match(html, /couldn(?:'|&#39;)t load your current alert choices/);
  assert.match(html, /Try again/);
  assert.doesNotMatch(html, />Save</);
  assert.doesNotMatch(html, /name="tags\[\]"/);
  assert.doesNotMatch(html, /name="loaded"/);
  return tok;
}

await assertManageReadFails(() => { lookupRaw = "{not-json"; });
await assertManageReadFails(() => { lookup = { pagination: { has_next_page: false } }; });
await assertManageReadFails(() => { lookup = { subscribers: { id: 7 } }; });
await assertManageReadFails(() => { lookup = { subscribers: [{ state: "active", email_address: "a@b.co" }] }; });
await assertManageReadFails(() => {
  lookup = { subscribers: [{ id: 7, state: "active", email_address: "a@b.co" }], pagination: { has_next_page: true } };
});
await assertManageReadFails(() => { tagsRaw = "not-json"; });
await assertManageReadFails(() => { tagsPayload = { pagination: { has_next_page: false } }; });
await assertManageReadFails(() => { tagsPayload = { tags: { id: 1 }, pagination: { has_next_page: false } }; });
await assertManageReadFails(() => {
  tagsPayload = { tags: [{ id: 26280763, name: "hobonichi" }], pagination: { has_next_page: true } };
});

// Public email-request stays neutral when Kit reads are malformed.
async function requestReply(setup, email = "a@b.co") {
  reset();
  setup();
  const res = await post([["action", "request"], ["email", email], ["cf-turnstile-response", "tok"]]);
  return { status: res.status, text: await res.text(), sent: cfCalls().length > 0 };
}
const unknownReply = await requestReply(() => { lookup = { subscribers: [] }; }, "nobody@example.com");
assert.equal(unknownReply.status, 200);
assert.match(unknownReply.text, /If that address is subscribed, a management link is on its way/);
assert.equal(unknownReply.sent, false);

for (const setup of [
  () => { lookupRaw = "{bad"; },
  () => { lookup = { pagination: { has_next_page: false } }; },
  () => { lookup = { subscribers: { id: 7 } }; },
  () => { lookup = { subscribers: [{ state: "active", email_address: "a@b.co" }] }; },
  () => { lookup = { subscribers: [{ id: 7, state: "active", email_address: "a@b.co" }], pagination: { has_next_page: true } }; },
  () => { lookupStatus = 500; },
]) {
  const reply = await requestReply(setup);
  assert.equal(reply.status, unknownReply.status);
  assert.equal(reply.text, unknownReply.text);
  assert.equal(reply.sent, false);
  assert.doesNotMatch(reply.text, /a@b.co/);
  assert.doesNotMatch(reply.text, /couldn(?:'|&#39;)t update that preference/);
  assert.ok(logs.some((line) => /manage_email_send_failed/.test(line) && /lookup_failed/.test(line)));
}

// POST save shows success only after the Kit update is confirmed.
reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
const confirmTok = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(confirmTok));
t = await r.text();
const loadedConfirm = loadedFrom(t);
tagsFailAfter = 2;
r = await post([
  ["token", confirmTok],
  ["action", "manage"],
  ["loaded", loadedConfirm],
  ["tags[]", "26280763"],
  ["mode", "instant"],
  ["cf-turnstile-response", "tok"],
]);
t = await r.text();
assert.equal(r.status, 502);
assert.match(t, /Request a new management link/);
assert.doesNotMatch(t, /Preference saved/);

// Kit write acknowledgements without applying tags must not look like a successful save.
reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
kitWritesNoop = true;
const noopSaveTok = await mint({ email: "a@b.co", purpose: "manage" });
r = await get("?token=" + encodeURIComponent(noopSaveTok));
t = await r.text();
const loadedNoop = loadedFrom(t);
r = await post([
  ["token", noopSaveTok],
  ["action", "manage"],
  ["loaded", loadedNoop],
  ["tags[]", "26280765"],
  ["mode", "daily"],
  ["cf-turnstile-response", "tok"],
]);
t = await r.text();
assert.equal(r.status, 502);
assert.match(t, /Request a new management link/);
assert.doesNotMatch(t, /Preference saved/);
assert.ok(subscriberTags.some((tag) => tag.id === 26280763));
assert.ok(!subscriberTags.some((tag) => tag.id === 26280765));

reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
  { id: 91001, name: "instant:hobonichi" },
];
kitWritesNoop = true;
const noopCadenceTok = await mint({ email: "a@b.co" });
r = await managePost(noopCadenceTok, [["tags[]", "26280763"], ["mode", "daily"]]);
t = await r.text();
assert.equal(r.status, 502);
assert.match(t, /Request a new management link/);
assert.doesNotMatch(t, /Preference saved/);
assert.ok(subscriberTags.some((tag) => tag.id === 27596425));
assert.ok(!subscriberTags.some((tag) => tag.id === 27596334));

reset();
{
  const isolateTok = await mint({ email: "a@b.co" });
  const verified = await tokens.verifyPrefsToken(env, isolateTok);
  const isolateLoaded = loadedFrom(await (await get("?token=" + encodeURIComponent(isolateTok))).text());
  await prefsKv.put("nonce:" + verified.nonce, "1", { expirationTtl: 90 });
  r = await post([["token", isolateTok], ["action", "manage"], ["loaded", isolateLoaded], ["tags[]", "26280763"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
  t = await r.text();
  assert.equal(r.status, 400);
  assert.match(t, /expired or was already used/);
  assert.equal(kitCalls().filter((c) => c.init.method === "POST" || c.init.method === "DELETE").length, 0);
}

reset();
{
  const failGetTok = await mint({ email: "a@b.co" });
  prefsKv.failGetPrefix = "nonce:";
  r = await get("?token=" + encodeURIComponent(failGetTok));
  assert.equal(r.status, 503);
  assert.equal(kitCalls().length, 0);
  prefsKv.failGetPrefix = "";
}

reset();
{
  const failPutTok = await mint({ email: "a@b.co" });
  const loadedFailPut = loadedFrom(await (await get("?token=" + encodeURIComponent(failPutTok))).text());
  const broken = {
    idFromName: (key) => key,
    get: () => ({ fetch: async () => { throw new Error("storage failed"); } }),
  };
  r = await post([["token", failPutTok], ["action", "manage"], ["loaded", loadedFailPut], ["tags[]", "26280763"], ["mode", "instant"], ["cf-turnstile-response", "tok"]], {}, {
    ...env,
    MANAGE_LINK_LIMITER: broken,
  });
  t = await r.text();
  assert.equal(r.status, 503);
  assert.match(t, /unavailable just now/);
  assert.equal(kitCalls().filter((c) => c.init.method === "POST" || c.init.method === "DELETE").length, 0);
  assert.equal(prefsKv.rows.has("prefs:" + failPutTok), true);
  assert.match(failRecords().at(-1).value, /consume_unavailable/);
}

// Origin header from a same-origin form POST is accepted for request and manage.
reset();
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]], {
  origin: "https://stationerydropwatch.com",
});
assert.equal(r.status, 200);
assert.match(await r.text(), /Check your email/);

reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
{
  const tok = await mint({ email: "a@b.co", purpose: "manage" });
  r = await get("?token=" + encodeURIComponent(tok));
  t = await r.text();
  const loaded = loadedFrom(t);
  r = await post([
    ["token", tok],
    ["action", "manage"],
    ["loaded", loaded],
    ["tags[]", "26280763"],
    ["mode", "instant"],
    ["cf-turnstile-response", "tok"],
  ], { origin: "https://stationerydropwatch.com" });
  assert.equal(r.status, 200);
}

reset();
r = await get("?token=not-a-valid-token");
assert.equal(r.status, 400);
assertStrictOrigin(r);

reset();
cfSendPayload = {
  success: true,
  result: { delivered: [], queued: ["a@b.co"], permanent_bounces: [], suppressed_recipients: [] },
};
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.equal(cfCalls().length, 1);

reset();
cfSendPayload = {
  success: true,
  result: { delivered: [], queued: [], permanent_bounces: ["a@b.co"], suppressed_recipients: [] },
};
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
t = await r.text();
assert.equal(r.status, 200);
assert.match(t, /If that address is subscribed, a management link is on its way/);
assert.ok(logs.some((line) => /cf_email_bounced/.test(line)));
assert.ok(failRecords().some((row) => /cf_email_bounced/.test(row.value) && row.expirationTtl === 30 * 24 * 3600));

reset();
cfSendPayload = {
  success: true,
  result: { delivered: [], queued: [], permanent_bounces: [], suppressed_recipients: ["a@b.co"] },
};
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.ok(logs.some((line) => /cf_email_suppressed/.test(line)));

reset();
cfSendPayload = {
  success: true,
  result: { delivered: [], queued: [], permanent_bounces: [], suppressed_recipients: [] },
};
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.ok(logs.some((line) => /cf_email_unconfirmed/.test(line)));

reset();
cfSendThrow = true;
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.ok(logs.some((line) => /cf_email_unavailable/.test(line)));
assert.ok(logs.every((line) => !/a@b\.co/i.test(line)));

for (const phase of ["headers", "body"]) {
  reset();
  cfSendHang = phase;
  const before = failRecords().length;
  const started = Date.now();
  r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
  const elapsed = Date.now() - started;
  t = await r.text();
  assert.equal(r.status, 200);
  assert.match(t, /If that address is subscribed, a management link is on its way/);
  assert.ok(elapsed >= 7500, `timeout elapsed ${elapsed}`);
  assert.ok(elapsed < 15000, `timeout elapsed ${elapsed}`);
  assert.ok(logs.some((line) => /cf_email_unavailable/.test(line)));
  assert.equal(failRecords().length, before + 1);
  const failure = JSON.parse(failRecords().at(-1).value);
  assert.equal(failure.reason, "cf_email_unavailable");
  assert.equal(failure.status, phase === "body" ? 200 : null);
  assert.equal(cfCalls()[0].init.signal.aborted, true);
}

reset();
lookupStatus = 500;
{
  const before = failRecords().length;
  r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
  assert.equal(r.status, 200);
  assert.equal(failRecords().length, before + 1);
  assert.match(failRecords().at(-1).value, /lookup_failed/);
}

reset();
{
  const before = failRecords().length;
  prefsKv.failPutPrefix = "prefs:";
  r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
  t = await r.text();
  assert.equal(r.status, 200);
  assert.match(t, /If that address is subscribed, a management link is on its way/);
  prefsKv.failPutPrefix = "";
  assert.equal(failRecords().length, before + 1);
  assert.match(failRecords().at(-1).value, /token_store_failed/);
}

reset();
{
  const before = failRecords().length;
  prefsKv.failPutPrefix = "manage-fail:";
  cfSendStatus = 500;
  cfSendPayload = { success: false, result: null };
  r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
  assert.equal(r.status, 200);
  prefsKv.failPutPrefix = "";
  assert.equal(failRecords().length, before);
  assert.ok(logs.some((line) => /manage_email_fail_record_failed/.test(line)));
}

reset();
{
  const requestLink = (email, useEnv = env) => post([
    ["action", "request"], ["email", email], ["cf-turnstile-response", "tok"],
  ], {}, useEnv);
  const replies = await Promise.all(["a@b.co", "A@B.co", "a@b.co", "a@b.co"].map(email => requestLink(email)));
  for (const reply of replies) assert.equal(reply.status, 200);
  const messages = await Promise.all(replies.map(reply => reply.text()));
  assert.ok(messages.every(message => message.includes(SENT)));
  assert.equal(new Set(messages).size, 1);
  assert.equal(cfCalls().length, 3);
  assert.equal(kitCalls().length, 3);
  const objects = env.MANAGE_LINK_LIMITER.objects;
  assert.equal(objects.size, 1);
  assert.match([...objects.keys()][0], /^[0-9a-f]{64}$/);
  await requestLink("other@example.com");
  assert.equal(objects.size, 2);
  assert.equal(kitCalls().length, 4);

  reset();
  for (const override of [{ TURNSTILE_SECRET: undefined }, { TURNSTILE_SECRET: "  " }, { MANAGE_LINK_LIMITER: undefined }]) {
    const config = { ...env, ...override };
    const before = failRecords().length;
    const form = await get("", config);
    assert.equal(form.status, 503);
    assert.doesNotMatch(await form.text(), /<form/);
    const head = await fn.onRequest({ env: config, request: new Request("https://stationerydropwatch.com/api/email-prefs", { method: "HEAD" }) });
    assert.equal(head.status, 503);
    assert.equal(head.body, null);
    assert.equal((await requestLink("a@b.co", config)).status, 503);
    if (!config.MANAGE_LINK_LIMITER) {
      const failures = failRecords().slice(before);
      assert.equal(failures.length, 3); // GET, HEAD, POST
      for (const row of failures) {
        assert.equal(JSON.parse(row.value).reason, "limiter_unavailable");
        assert.equal(row.expirationTtl, 30 * 86400);
        assert.doesNotMatch(row.value, /a@b\.co/i);
      }
    }
  }
  for (const fetch of [async () => { throw new Error("storage failed"); }, async () => new Response(null, { status: 500 })]) {
    const broken = { idFromName: key => key, get: () => ({ fetch }) };
    const before = failRecords().length;
    assert.equal((await requestLink("a@b.co", { ...env, MANAGE_LINK_LIMITER: broken })).status, 503);
    assert.equal(failRecords().length, before + 1);
    assert.match(failRecords().at(-1).value, /limiter_unavailable/);
  }
  assert.equal(kitCalls().length, 0);
  assert.equal(cfCalls().length, 0);
  assert.ok(logs.every(line => !/a@b\.co/i.test(line)));
}

// Opening or saving a management link needs the same Durable Object binding.
reset();
{
  const token = await mint({ email: "a@b.co" });
  const config = { ...env, MANAGE_LINK_LIMITER: undefined, CF_EMAIL_API_TOKEN: undefined };
  const before = failRecords().length;
  assert.equal((await get("?token=" + token, config)).status, 503);
  assert.equal((await post([["action", "manage"], ["token", token], ["cf-turnstile-response", "tok"]], {}, config)).status, 503);
  const failures = failRecords().slice(before);
  assert.equal(failures.length, 2);
  for (const row of failures) {
    assert.equal(JSON.parse(row.value).reason, "consume_unavailable");
    assert.equal(row.value.includes(token), false);
  }
  assert.equal(kitCalls().length, 0);
  assert.equal((await get("?token=" + token, { ...env, CF_EMAIL_API_TOKEN: undefined })).status, 200);
  assert.equal((await get("?token=" + token, { ...config, TURNSTILE_SECRET: "" })).status, 503);
}

// Older Workers may acknowledge any POST as a reservation. A bare 204 or the
// wrong operation must never authorize a save, delete a token, or send a link.
reset();
{
  const token = await mint({ email: "a@b.co" });
  const loaded = loadedFrom(await (await get("?token=" + token)).text());
  const save = [["action", "manage"], ["token", token], ["loaded", loaded],
    ["tags[]", "26280763"], ["cf-turnstile-response", "tok"]];
  for (const result of [null, "reserved"]) {
    const operations = [];
    let acceptLease = false;
    const limiter = {
      idFromName: key => key,
      get: () => ({ fetch: async (url, init) => {
        operations.push([new URL(url).pathname, init.method]);
        if (acceptLease && new URL(url).pathname === "/save") {
          return new Response(null, {status: 204, headers: {"X-SDW-Link-Result": init.method === "PUT" ? "locked" : "released"}});
        }
        return new Response(null, {
          status: 204, headers: result ? { "X-SDW-Link-Result": result } : {},
        });
      } }),
    };
    const config = { ...env, MANAGE_LINK_LIMITER: limiter };
    if (!result) {
      const request = [["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]];
      assert.equal((await post(request, {}, config)).status, 503);
      assert.equal(cfCalls().length, 0);
    }
    assert.equal((await get("?token=" + token, config)).status, 503);
    const before = failRecords().length;
    assert.equal((await post(save, {}, config)).status, 503);
    assert.deepEqual(operations.at(-1), ["/save", "PUT"]);
    assert.equal(prefsKv.rows.has("prefs:" + token), true);
    assert.equal(failRecords().length, before + 1);
    acceptLease = true;
    assert.equal((await post(save, {}, config)).status, 503);
    assert.deepEqual(operations.slice(-3), [["/save", "PUT"], ["/consume", "PUT"], ["/save", "DELETE"]]);
    assert.equal(failRecords().length, before + 2);
    assert.equal(JSON.parse(failRecords().at(-1).value).reason, "consume_unavailable");
    assert.equal(prefsKv.rows.has("prefs:" + token), true);
  }
  assert.ok(kitCalls().every(c => c.init.method === "GET"));
}

// Expire the token between Pages verification and the Durable Object claim.
reset();
{
  const token = await mint({ email: "a@b.co" });
  const loaded = loadedFrom(await (await get("?token=" + token)).text());
  const limiter = memoryManageLimiter();
  const advanceOnClaim = {
    idFromName: limiter.idFromName,
    get: id => ({ fetch: async (url, init) => {
      const originalNow = Date.now;
      try {
        const exp = Number(new URL(url).searchParams.get("exp"));
        Date.now = () => exp * 1000;
        return await limiter.get(id).fetch(url, init);
      } finally {
        Date.now = originalNow;
      }
    } }),
  };
  const before = failRecords().length;
  const response = await post([["action", "manage"], ["token", token], ["loaded", loaded],
    ["tags[]", "26280763"], ["cf-turnstile-response", "tok"]], {}, { ...env, MANAGE_LINK_LIMITER: advanceOnClaim });
  assert.equal(response.status, 400);
  assert.match(await response.text(), /expired or was already used/);
  assert.equal(failRecords().length, before);
  assert.ok(kitCalls().every(c => c.init.method === "GET"));
  assert.equal([...limiter.objects.values()][0].storage.kv.get("used"), undefined);
}

// Each accepted request expires independently. Alarms clean up idle objects.
{
  const limiter = memoryManageLimiter();
  const stub = limiter.get("test");
  const object = limiter.objects.get("test");
  const reserve = async () => (await stub.fetch("https://limiter.internal/reserve", { method: "POST" })).status;
  const originalNow = Date.now;
  let now = 0;
  try {
    Date.now = () => now;
    assert.equal(await reserve(), 204);
    now = 1000;
    assert.equal(await reserve(), 204);
    assert.equal(await reserve(), 204);
    now = 3599999;
    assert.equal(await reserve(), 429);
    assert.equal(object.storage.nextAlarm, 3600000);
    now++;
    assert.equal(await reserve(), 204); // Expiry also works before a delayed alarm fires.
    await object.alarm();
    assert.equal(object.storage.nextAlarm, 3601000);
    assert.equal(await reserve(), 429);
    now = 7200000;
    await object.alarm();
    assert.equal(object.storage.kv.get("expires"), undefined);
    assert.equal(object.storage.nextAlarm, null);
  } finally {
    Date.now = originalNow;
  }
}

reset();
cfSendStatus = 400;
cfSendPayload = {
  success: false,
  errors: [{ code: 10205, message: "email.sending.error.email.recipient_suppressed" }],
  messages: [],
  result: null,
};
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]]);
assert.equal(r.status, 200);
assert.ok(logs.some((line) => /cf_email_suppressed/.test(line)));
{
  const recorded = JSON.parse(failRecords().at(-1).value);
  assert.equal(recorded.reason, "cf_email_suppressed");
  assert.equal(recorded.status, 400);
  assert.equal(recorded.code, 10205);
  assert.ok(recorded.at);
  assert.deepEqual(Object.keys(recorded).sort(), ["at", "code", "reason", "status"]);
}

reset();
r = await post([["action", "request"], ["email", "a@b.co"], ["cf-turnstile-response", "tok"]], {}, {
  ...env,
  MANAGE_EMAIL_FROM: "Stationery Drop Watch <admin@stationerydropwatch.com>",
});
assert.equal(r.status, 503);
assert.equal(cfCalls().length, 0);

reset();
r = await fn.onRequest({
  env: { ...env, CF_EMAIL_API_TOKEN: "", MANAGE_EMAIL_FROM: "" },
  request: new Request("https://stationerydropwatch.com/api/email-prefs", { method: "HEAD" }),
});
assert.equal(r.status, 503);
assertStrictOrigin(r);

// Concurrent saves with one token: exactly one reaches Kit. Replay stays blocked
// even if KV later serves a stale copy of the deleted token record.
reset();
subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596425, name: "instant-alerts" },
];
{
  const tok = await mint({ email: "a@b.co" });
  const verified = await tokens.verifyPrefsToken(env, tok);
  const htmlOpen = await (await get("?token=" + encodeURIComponent(tok))).text();
  const loaded = loadedFrom(htmlOpen);
  r = await get("?token=" + encodeURIComponent(tok));
  assert.equal(r.status, 200);
  assert.equal(prefsKv.rows.has("prefs:" + tok), true);
  r = await post([["token", tok], ["action", "manage"], ["loaded", loaded], ["mode", "instant"], ["cf-turnstile-response", "tok"]]);
  assert.equal(r.status, 400);
  assert.equal(prefsKv.rows.has("prefs:" + tok), true);
  const replies = await Promise.all([
    post([["token", tok], ["action", "manage"], ["loaded", loaded], ["tags[]", "26280763"], ["mode", "instant"], ["cf-turnstile-response", "tok"]]),
    post([["token", tok], ["action", "manage"], ["loaded", loaded], ["tags[]", "26280763"], ["mode", "instant"], ["cf-turnstile-response", "tok"]]),
  ]);
  const bodies = await Promise.all(replies.map((reply) => reply.text()));
  const statuses = replies.map((reply) => reply.status).sort();
  assert.deepEqual(statuses, [200, 400]);
  assert.equal(bodies.filter((body) => /Preference saved/.test(body)).length, 1);
  assert.equal(bodies.filter((body) => /expired or was already used/.test(body)).length, 1);
  const kitWrites = kitCalls().filter((c) => c.init.method === "POST" || c.init.method === "DELETE");
  assert.ok(kitWrites.length >= 1);
  const writesAfterWinner = kitWrites.length;
  await prefsKv.put("prefs:" + tok, JSON.stringify({
    v: 1, e: "a@b.co", p: "manage", exp: verified.exp, n: verified.nonce,
  }), { expirationTtl: 3600 });
  r = await get("?token=" + encodeURIComponent(tok));
  t = await r.text();
  assert.equal(r.status, 400);
  assert.match(t, /expired or was already used/);
  r = await post([["token", tok], ["action", "manage"], ["loaded", loaded], ["tags[]", "26280763"], ["mode", "daily"], ["cf-turnstile-response", "tok"]]);
  t = await r.text();
  assert.notEqual(r.status, 200);
  assert.doesNotMatch(t, /Preference saved/);
  assert.equal(kitCalls().filter((c) => c.init.method === "POST" || c.init.method === "DELETE").length, writesAfterWinner);
}

reset();
{
  const tok = await mint({ email: "a@b.co" });
  const loaded = loadedFrom(await (await get("?token=" + encodeURIComponent(tok))).text());
  const hanging = {
    idFromName: (key) => key,
    get: () => ({ fetch: () => new Promise(() => {}) }),
  };
  const before = failRecords().length;
  r = await post([["token", tok], ["action", "manage"], ["loaded", loaded], ["tags[]", "26280763"], ["mode", "instant"], ["cf-turnstile-response", "tok"]], {}, {
    ...env,
    MANAGE_LINK_LIMITER: hanging,
  });
  assert.equal(r.status, 503);
  assert.equal(kitCalls().filter((c) => c.init.method === "POST" || c.init.method === "DELETE").length, 0);
  assert.equal(prefsKv.rows.has("prefs:" + tok), true);
  assert.equal(failRecords().length, before + 1);
  assert.match(failRecords().at(-1).value, /consume_unavailable/);
}

{
  const limiter = memoryManageLimiter();
  const nonce = "ab".repeat(16);
  const stub = limiter.get("used:" + nonce);
  const object = limiter.objects.get("used:" + nonce);
  const exp = Math.floor(Date.now() / 1000) + 120;
  const consume = async (method) => (await stub.fetch("https://limiter.internal/consume?exp=" + exp, { method })).status;
  const used = async () => (await stub.fetch("https://limiter.internal/used", { method: "GET" })).status;
  assert.equal(await used(), 204);
  // Old and new Pages deployments must compete for the same marker.
  const raced = await Promise.all(Array.from({ length: 8 }, (_, i) => consume(i % 2 ? "PUT" : "POST")));
  assert.equal(raced.filter((status) => status === 204).length, 1);
  assert.equal(raced.filter((status) => status === 409).length, 7);
  assert.equal(await used(), 409);
  assert.equal(object.storage.kv.get("expires"), undefined);
  assert.equal(Number(object.storage.kv.get("used")), exp);
  const originalNow = Date.now;
  try {
    Date.now = () => (exp + 1) * 1000;
    await object.alarm();
    assert.equal(object.storage.kv.get("used"), undefined);
    assert.equal(object.storage.nextAlarm, null);
  } finally {
    Date.now = originalNow;
  }
  const reserveStub = limiter.get("cd".repeat(32));
  assert.equal((await reserveStub.fetch("https://limiter.internal/reserve", { method: "POST" })).status, 204);
  assert.equal(limiter.objects.get("cd".repeat(32)).storage.kv.get("used"), undefined);
}

// Two independently authorized links cannot interleave writes. The blocked link
// remains unused and still has to pass its own state check after the first save.
reset();
{
  const [one, two] = await Promise.all([mint({ email: "a@b.co" }), mint({ email: "a@b.co" })]);
  const form = async (token, id) => [["action", "manage"], ["token", token],
    ["loaded", loadedFrom(await (await get("?token=" + token)).text())],
    ["tags[]", id], ["mode", "daily"], ["cf-turnstile-response", "tok"]];
  const first = await form(one, "26280763");
  const next = await form(two, "26280764");
  const original = globalThis.fetch;
  let resume, notify;
  const blocked = new Promise(resolve => { resume = resolve; });
  const entered = new Promise(resolve => { notify = resolve; });
  globalThis.fetch = async (url, init) => {
    if (init.method === "POST" && url.includes("/tags/26280763/")) {
      notify();
      await blocked;
    }
    return original(url, init);
  };
  try {
    const save = post(first);
    await Promise.race([entered, save.then(() => { throw new Error("No write attempted"); })]);
    const other = await post(next);
    assert.equal(other.status, 409);
    assert.match(await other.text(), /Another save is in progress/);
    assert.ok(prefsKv.rows.has("prefs:" + two));
    resume();
    assert.equal((await save).status, 200);
    assert.equal((await post(next)).status, 409);
    assert.ok(!postedTagIds().includes("26280764"));
    assert.ok([...env.MANAGE_LINK_LIMITER.objects.keys()].every(name => !name.includes("@")));
  } finally {
    resume();
    globalThis.fetch = original;
  }
}

// A 5xx can arrive before the upstream write finishes. No other authorized
// link may write in the meantime, and contention must leave that link usable.
for (const method of ["POST", "DELETE"]) {
  reset();
  subscriberTags = [{ id: 27596334, name: "daily-roundup" }, { id: 26280764, name: "dot-grid" }];
  const fields = [["tags[]", "26280763"], ["mode", "daily"]];
  const original = globalThis.fetch;
  const clock = Date.now;
  let attempts = 0;
  try {
    globalThis.fetch = async (url, init) => {
      if (init.method === method && url.includes("/tags/") && ++attempts === 1) {
        return new Response(null, { status: 503 });
      }
      return original(url, init);
    };
    assert.equal((await managePost(await mint({ email: "a@b.co" }), fields)).status, 502);
    const second = await mint({ email: "a@b.co" });
    const other = await managePost(second, fields);
    assert.equal(other.status, 409);
    assert.match(await other.text(), /Another save is in progress/);
    assert.equal(attempts, 1);
    assert.ok(prefsKv.rows.has("prefs:" + second));
    Date.now = () => clock() + 61000;
    assert.equal((await managePost(second, fields)).status, 200);
  } finally {
    globalThis.fetch = original;
    Date.now = clock;
  }
}

// Maximum-size watchlist, replacing one item. Reuse the nine exact named
// memberships and verify the final read-back without ten ensure requests.
reset();
{
  const kept = manyItems.slice(0, 9);
  subscriberTags = kept.map((name, i) => ({ id: 95000 + i, name: "item:" + name }));
  subscriberTags.push({ id: 96000, name: "item:" + manyItems[9] },
    { id: 27596425, name: "instant-alerts" }, { id: 97000, name: "unrelated" });
  const wanted = [...kept, manyItems[10]];
  const response = await managePost(await mint({ email: "a@b.co" }),
    wanted.map(name => ["items[]", name]));
  assert.equal(response.status, 200);
  assert.match(await response.text(), /confirmed-watch-items/);
  assert.deepEqual(createdMirrorNames(), ["item:" + manyItems[10]]);
  assert.deepEqual(deletedTagIds(), ["96000"]);
  assert.equal(postedTagIds().length, 1);
  assert.ok(subscriberTags.some(tag => tag.id === 97000));
  assert.deepEqual(subscriberTags.filter(tag => tag.name.startsWith("item:"))
    .map(tag => tag.name.slice(5)).sort(), wanted.sort());
}

// A tracker save with all six mirrors already present needs no named-tag requests.
reset();
{
  const trackers = ["26280763", "26280764", "26280765", "27283429", "27299974", "27864106"];
  subscriberTags = [...trackers, ...Object.values(MIRROR_IDS), "27596425"]
    .map(id => ({ id: Number(id), name: TAG_NAMES[id] }));
  const response = await managePost(await mint({ email: "a@b.co" }),
    [...trackers.map(id => ["tags[]", id]), ["mode", "instant"]]);
  assert.equal(response.status, 200);
  assert.deepEqual(createdMirrorNames(), []);
  assert.deepEqual(postedTagIds(), []);
  assert.deepEqual(deletedTagIds(), []);
}

// A full tracker-to-item switch may exhaust the shared budget even when
// each provider request is quick. A fresh save resumes only the missing work.
reset();
{
  const trackers = ["26280763", "26280764", "26280765", "27283429", "27299974", "27864106"];
  subscriberTags = [...trackers, ...Object.values(MIRROR_IDS), "27596425"]
    .map(id => ({ id: Number(id), name: TAG_NAMES[id] }));
  const fields = manyItems.slice(0, 10).map(id => ["items[]", id]);
  const original = globalThis.fetch;
  const clock = Date.now;
  let elapsed = 0;
  try {
    Date.now = () => clock() + elapsed;
    globalThis.fetch = async (url, init) => {
      if (url.startsWith("https://api.kit.com/")) elapsed += 750;
      return original(url, init);
    };
    const failed = await managePost(await mint({ email: "a@b.co" }), fields);
    assert.equal(failed.status, 502);
    assert.doesNotMatch(await failed.text(), /confirmed-watch-items|Preference saved/);
    assert.equal(postedTagIds().length, 10);
    assert.ok(deletedTagIds().length > 0 && deletedTagIds().length < 12);
    elapsed += 61000;
    const resumed = await managePost(await mint({ email: "a@b.co" }), fields);
    assert.equal(resumed.status, 200);
    assert.match(await resumed.text(), /confirmed-watch-items/);
    assert.equal(createdMirrorNames().length, 10);
    assert.equal(postedTagIds().length, 10);
    assert.equal(deletedTagIds().length, 12);
    assert.equal(new Set(deletedTagIds()).size, 12);
  } finally {
    globalThis.fetch = original;
    Date.now = clock;
  }
}

// Successful first removal, failed second removal. Reauthorize and apply just
// the remaining differences; never retry the first delete or disclose private tags.
reset();
{
  subscriberTags = [{ id: 26280763, name: "hobonichi" }, { id: 26280764, name: "dot-grid" },
    { id: 77000, name: "private-tag" }, { id: 27596334, name: "daily-roundup" }];
  const fields = [["tags[]", "27299974"], ["mode", "daily"]];
  const original = globalThis.fetch;
  let deletes = 0;
  globalThis.fetch = async (url, init) => {
    if (init.method === "DELETE" && ++deletes === 2) return new Response(null, { status: 503 });
    return original(url, init);
  };
  try {
    const failure = await managePost(await mint({ email: "a@b.co" }), fields);
    const html = await failure.text();
    assert.equal(failure.status, 502);
    assert.match(html, /Current tags[^<]*Dot grid journals, Field Notes/);
    assert.match(html, /Requested[^<]*Field Notes/);
    assert.doesNotMatch(html, /private-tag|a@b\.co|confirmed-watch-items/);
  } finally { globalThis.fetch = original; }
  const next = await mint({ email: "a@b.co" });
  assert.equal((await managePost(next, fields)).status, 409);
  assert.deepEqual(deletedTagIds(), ["26280763"]);
  const clock = Date.now;
  try {
    Date.now = () => clock() + 61000;
    assert.equal((await managePost(next, fields)).status, 200);
  } finally { Date.now = clock; }
  assert.deepEqual(deletedTagIds(), ["26280763", "26280764"]);
  assert.deepEqual(postedTagIds(), ["27299974"]);
  assert.ok(subscriberTags.some(tag => tag.id === 77000));
}

// A previous owner cannot release its replacement. A late alarm must not clear it either.
{
  const ns = memoryManageLimiter(), stub = ns.get("save:test");
  const headers = { "X-SDW-Claim": "f".repeat(64), "X-SDW-Owner": crypto.randomUUID() };
  const action = (method, headers) => stub.fetch("https://limiter.internal/save", { method, headers });
  const now = Date.now;
  try {
    assert.equal((await action("PUT", headers)).status, 204);
    assert.equal((await action("PUT", headers)).status, 409);
    Date.now = () => now() + 61000;
    const next = { ...headers, "X-SDW-Owner": crypto.randomUUID() };
    assert.equal((await action("PUT", next)).status, 204);
    await ns.objects.get("save:test").alarm();
    assert.equal((await action("DELETE", headers)).status, 409);
    assert.equal((await action("PUT", headers)).status, 409);
    assert.equal((await action("DELETE", next)).status, 204);
  } finally { Date.now = now; }
}

console.error = origError;
console.log("email-prefs function: all checks passed");
