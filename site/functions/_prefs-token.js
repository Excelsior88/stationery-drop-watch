import { boundedCall } from "./_deadline.js";

// Opaque, expiring, single-use management tokens for /api/email-prefs.
// Cadence-purpose tokens are no longer minted or accepted.
// The query string carries only a random reference. The subscriber email lives in
// the server-side KV record, never in the URL, the token, or logs.
// Bind PREFS_TOKENS (preferred) or PREFS_NONCES. Callers must fail closed when the
// store or PREFS_TOKEN_SECRET is unset, and when a store read/write fails.
// Used-link markers live in the MANAGE_LINK_LIMITER Durable Object, keyed by the
// random nonce. Never fall back to Cache API, isolate memory, or a KV read-then-write
// for single-use enforcement.
// Never log a token, a payload, an email address, a nonce, or the secret.

const TOKEN_TTL_SEC = { manage: 24 * 3600 };
const TOKEN_RE = /^[0-9a-f]{64}$/;
const KEY_PREFIX = "prefs:";
const NONCE_PREFIX = "nonce:";
const USED_PREFIX = "used:";
const READ_RETRY_DELAYS_MS = [40, 80, 120];
const DO_TIMEOUT_MS = 3000;

function randomToken() {
  const bytes = new Uint8Array(32);
  crypto.getRandomValues(bytes);
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function randomNonce() {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function prefsSecret(env) {
  const secret = env && env.PREFS_TOKEN_SECRET;
  return typeof secret === "string" && secret.trim() ? secret : "";
}

export function prefsStore(env) {
  if (env && env.PREFS_TOKENS && typeof env.PREFS_TOKENS.get === "function" && typeof env.PREFS_TOKENS.put === "function") {
    return env.PREFS_TOKENS;
  }
  if (env && env.PREFS_NONCES && typeof env.PREFS_NONCES.get === "function" && typeof env.PREFS_NONCES.put === "function") {
    return env.PREFS_NONCES;
  }
  return null;
}

export function manageLimiter(env) {
  const limiter = env && env.MANAGE_LINK_LIMITER;
  if (!limiter || typeof limiter.idFromName !== "function" || typeof limiter.get !== "function") return null;
  return limiter;
}

export function limiterAcknowledged(response, result) {
  return response.status === 204 && response.headers.get("X-SDW-Link-Result") === result;
}

function storeKey(token) {
  return KEY_PREFIX + token;
}

function nonceKey(nonce) {
  return NONCE_PREFIX + nonce;
}

function usedObjectName(nonce) {
  return USED_PREFIX + nonce;
}

function kvTtl(ttlSec) {
  const ttl = Number(ttlSec);
  if (!Number.isFinite(ttl)) return 60;
  return Math.max(60, Math.floor(ttl));
}

async function readWithRetry(env, store, key) {
  let stored = await boundedCall(env, () => store.get(key));
  if (stored) return stored;
  for (const delay of READ_RETRY_DELAYS_MS) {
    await boundedCall(env, () => sleep(delay));
    stored = await boundedCall(env, () => store.get(key));
    if (stored) return stored;
  }
  return stored;
}

async function limiterFetch(env, name, path, init) {
  const limiter = manageLimiter(env);
  if (!limiter) {
    const err = new Error("unconfigured");
    err.reason = "unconfigured";
    throw err;
  }
  const stub = limiter.get(limiter.idFromName(name));
  return boundedCall(env, () => stub.fetch("https://limiter.internal" + path, init), DO_TIMEOUT_MS);
}

export async function mintPrefsToken(env, { email, purpose = "manage", ttlSec } = {}) {
  const secret = prefsSecret(env);
  if (!secret) return "";
  const store = prefsStore(env);
  if (!store) {
    throw new Error("PREFS token store is not configured");
  }
  if (purpose && purpose !== "manage") {
    throw new Error("PREFS token mint only supports manage links");
  }
  const ttl = Number.isFinite(ttlSec) ? Math.min(ttlSec, TOKEN_TTL_SEC.manage) : TOKEN_TTL_SEC.manage;
  const normalized = String(email || "").trim().toLowerCase();
  if (!normalized) {
    throw new Error("PREFS token mint requires an email address");
  }
  const token = randomToken();
  const record = {
    v: 1,
    e: normalized,
    p: "manage",
    exp: Math.floor(Date.now() / 1000) + ttl,
    n: randomNonce(),
  };
  const payload = JSON.stringify(record);
  try {
    await boundedCall(env, () => store.put(storeKey(token), payload, { expirationTtl: kvTtl(ttl) }));
    const readBack = await readWithRetry(env, store, storeKey(token));
    if (readBack !== payload) {
      throw new Error("PREFS token store read-back failed");
    }
  } catch (err) {
    if (err && /read-back failed/.test(String(err.message || err))) throw err;
    throw new Error("PREFS token store write failed");
  }
  return token;
}

export async function verifyPrefsToken(env, token) {
  const secret = prefsSecret(env);
  if (!secret) return { ok: false, reason: "unconfigured" };
  const store = prefsStore(env);
  if (!store) return { ok: false, reason: "unconfigured" };
  const raw = String(token || "").trim().toLowerCase();
  if (!TOKEN_RE.test(raw)) return { ok: false, reason: "invalid" };
  let stored;
  try {
    stored = await readWithRetry(env, store, storeKey(raw));
  } catch (_) {
    return { ok: false, reason: "unavailable" };
  }
  if (!stored) return { ok: false, reason: "invalid" };
  let payload;
  try {
    payload = JSON.parse(stored);
  } catch (_) {
    return { ok: false, reason: "invalid" };
  }
  if (!payload || payload.v !== 1 || typeof payload.e !== "string" || typeof payload.n !== "string") {
    return { ok: false, reason: "invalid" };
  }
  if (payload.p !== "manage") return { ok: false, reason: "invalid" };
  const exp = Number(payload.exp);
  if (!Number.isFinite(exp) || exp <= Math.floor(Date.now() / 1000)) return { ok: false, reason: "expired" };
  return {
    ok: true,
    email: payload.e,
    purpose: "manage",
    nonce: payload.n,
    exp,
  };
}

async function legacyNonceSeen(env, nonce) {
  const store = prefsStore(env);
  if (!store) return { seen: false, reason: "unconfigured" };
  try {
    if (await boundedCall(env, () => store.get(nonceKey(nonce)))) return { seen: true };
  } catch (_) {
    return { seen: false, reason: "unavailable" };
  }
  return { seen: false };
}

// GET must not call this. Consume only on a confirmed POST, before any Kit mutation.
export async function consumeNonce(env, nonce, exp, token) {
  const id = String(nonce || "");
  if (!id) return { ok: false, reason: "invalid" };
  const store = prefsStore(env);
  if (!store) return { ok: false, reason: "unconfigured" };
  if (!manageLimiter(env)) return { ok: false, reason: "unconfigured" };
  const legacy = await legacyNonceSeen(env, id);
  if (legacy.reason === "unavailable") return { ok: false, reason: "unavailable" };
  if (legacy.seen) return { ok: false, reason: "used" };
  try {
    const response = await limiterFetch(
      env,
      usedObjectName(id),
      "/consume?exp=" + encodeURIComponent(String(exp)),
      // Pre-acknowledgement Workers reject PUT before writing a marker.
      { method: "PUT" },
    );
    if (response.status === 409) return { ok: false, reason: "used" };
    if (response.status === 410) return { ok: false, reason: "expired" };
    if (!limiterAcknowledged(response, "consumed")) return { ok: false, reason: "unavailable" };
  } catch (err) {
    if (err && err.reason === "unconfigured") return { ok: false, reason: "unconfigured" };
    // An interrupted /consume may still have committed the one-use marker.
    return { ok: false, reason: "unavailable", uncertain: true };
  }
  const raw = String(token || "").trim().toLowerCase();
  if (TOKEN_RE.test(raw) && typeof store.delete === "function") {
    try {
      await boundedCall(env, () => store.delete(storeKey(raw)));
    } catch (err) {
      // A timeout cannot cancel KV. Do not continue into Kit after a stalled
      // delete. The committed marker still prevents replay of the link.
      if (err?.name === "TimeoutError") return { ok: false, reason: "unavailable", uncertain: true };
      // An ordinary cleanup error is safe because the marker is authoritative.
    }
  }
  return { ok: true };
}

export async function nonceConsumed(env, nonce) {
  const id = String(nonce || "");
  if (!id) return { consumed: true, reason: "invalid" };
  if (!prefsStore(env) || !manageLimiter(env)) return { consumed: true, reason: "unconfigured" };
  const legacy = await legacyNonceSeen(env, id);
  if (legacy.reason === "unavailable") return { consumed: true, reason: "unavailable" };
  if (legacy.seen) return { consumed: true };
  try {
    const response = await limiterFetch(env, usedObjectName(id), "/used", { method: "GET" });
    if (response.status === 409) return { consumed: true };
    if (!limiterAcknowledged(response, "unused")) return { consumed: true, reason: "unavailable" };
  } catch (err) {
    if (err && err.reason === "unconfigured") return { consumed: true, reason: "unconfigured" };
    return { consumed: true, reason: "unavailable" };
  }
  return { consumed: false };
}

export function manageUrl(token) {
  return `https://stationerydropwatch.com/api/email-prefs?token=${encodeURIComponent(token)}`;
}

export const PREFS_TOKEN = {
  TOKEN_TTL_SEC, KEY_PREFIX, NONCE_PREFIX, USED_PREFIX, TOKEN_RE, READ_RETRY_DELAYS_MS, DO_TIMEOUT_MS,
};
