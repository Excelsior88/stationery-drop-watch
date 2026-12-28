// Opaque, expiring, single-use management tokens for /api/email-prefs.
// The query string carries only a random reference. The subscriber email lives in
// the server-side KV record, never in the URL, the token, or logs.
// Bind PREFS_TOKENS (preferred) or PREFS_NONCES. Callers must fail closed when the
// store or PREFS_TOKEN_SECRET is unset, and when a store read/write fails.
// Never log a token, a payload, an email address, or the secret.

const TOKEN_TTL_SEC = { manage: 24 * 3600, cadence: 7 * 24 * 3600 };
const TOKEN_RE = /^[0-9a-f]{64}$/;
const KEY_PREFIX = "prefs:";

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

function storeKey(token) {
  return KEY_PREFIX + token;
}

function kvTtl(ttlSec) {
  const ttl = Number(ttlSec);
  if (!Number.isFinite(ttl)) return 60;
  return Math.max(60, Math.floor(ttl));
}

export async function mintPrefsToken(env, { email, purpose = "manage", mode = "", ttlSec } = {}) {
  const secret = prefsSecret(env);
  if (!secret) return "";
  const store = prefsStore(env);
  if (!store) {
    throw new Error("PREFS token store is not configured");
  }
  const kind = purpose === "cadence" ? "cadence" : "manage";
  const ttl = Number.isFinite(ttlSec) ? ttlSec : TOKEN_TTL_SEC[kind];
  const normalized = String(email || "").trim().toLowerCase();
  if (!normalized) {
    throw new Error("PREFS token mint requires an email address");
  }
  if (kind === "cadence" && mode !== "daily" && mode !== "instant") {
    throw new Error("cadence tokens need mode daily or instant");
  }
  const token = randomToken();
  const record = {
    v: 1,
    e: normalized,
    p: kind,
    exp: Math.floor(Date.now() / 1000) + ttl,
    n: randomNonce(),
  };
  if (kind === "cadence") record.m = mode;
  try {
    await store.put(storeKey(token), JSON.stringify(record), { expirationTtl: kvTtl(ttl) });
  } catch (_) {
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
    stored = await store.get(storeKey(raw));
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
  if (payload.p !== "manage" && payload.p !== "cadence") return { ok: false, reason: "invalid" };
  if (payload.p === "cadence" && payload.m !== "daily" && payload.m !== "instant") return { ok: false, reason: "invalid" };
  const exp = Number(payload.exp);
  if (!Number.isFinite(exp) || exp <= Math.floor(Date.now() / 1000)) return { ok: false, reason: "expired" };
  return {
    ok: true,
    email: payload.e,
    purpose: payload.p,
    mode: payload.m || "",
    nonce: payload.n,
    exp,
  };
}

const memoryNonces = new Map();
const MAX_MEMORY_NONCES = 2048;

function evictMemoryNonces(now) {
  for (const [key, exp] of memoryNonces) {
    if (exp <= now) memoryNonces.delete(key);
  }
  while (memoryNonces.size > MAX_MEMORY_NONCES) {
    const first = memoryNonces.keys().next().value;
    memoryNonces.delete(first);
  }
}

function nonceTtl(exp) {
  return Math.max(60, exp - Math.floor(Date.now() / 1000) + 60);
}

// GET must not call this. Consume only on a confirmed POST, before any Kit mutation.
export async function consumeNonce(env, nonce, exp) {
  const id = String(nonce || "");
  if (!id) return false;
  const now = Math.floor(Date.now() / 1000);
  const ttl = nonceTtl(exp);
  if (env && env.PREFS_NONCES && typeof env.PREFS_NONCES.get === "function") {
    try {
      const seen = await env.PREFS_NONCES.get(id);
      if (seen) return false;
      await env.PREFS_NONCES.put(id, "1", { expirationTtl: ttl });
      return true;
    } catch (_) { /* fall through to Cache / memory */ }
  }
  try {
    if (typeof caches !== "undefined" && caches.default) {
      const cacheKey = new Request(`https://stationerydropwatch.com/.well-known/prefs-nonce/${encodeURIComponent(id)}`);
      const hit = await caches.default.match(cacheKey);
      if (hit) return false;
      await caches.default.put(cacheKey, new Response("1", { headers: { "Cache-Control": `max-age=${ttl}` } }));
      return true;
    }
  } catch (_) { /* isolate map */ }
  evictMemoryNonces(now);
  if (memoryNonces.has(id) && memoryNonces.get(id) > now) return false;
  memoryNonces.set(id, now + ttl);
  evictMemoryNonces(now);
  return true;
}

export async function nonceConsumed(env, nonce) {
  const id = String(nonce || "");
  if (!id) return true;
  const now = Math.floor(Date.now() / 1000);
  if (env && env.PREFS_NONCES && typeof env.PREFS_NONCES.get === "function") {
    try {
      if (await env.PREFS_NONCES.get(id)) return true;
    } catch (_) { /* fall through */ }
  }
  try {
    if (typeof caches !== "undefined" && caches.default) {
      const cacheKey = new Request(`https://stationerydropwatch.com/.well-known/prefs-nonce/${encodeURIComponent(id)}`);
      if (await caches.default.match(cacheKey)) return true;
    }
  } catch (_) { /* isolate map */ }
  evictMemoryNonces(now);
  return memoryNonces.has(id) && memoryNonces.get(id) > now;
}

export function manageUrl(token) {
  return `https://stationerydropwatch.com/api/email-prefs?token=${encodeURIComponent(token)}`;
}

export const PREFS_TOKEN = { TOKEN_TTL_SEC, MAX_MEMORY_NONCES, KEY_PREFIX, TOKEN_RE };
