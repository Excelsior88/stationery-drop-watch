// Opaque, expiring, single-use management tokens for /api/email-prefs.
// Cadence-purpose tokens are no longer minted or accepted.
// The query string carries only a random reference. The subscriber email lives in
// the server-side KV record, never in the URL, the token, or logs.
// Bind PREFS_TOKENS (preferred) or PREFS_NONCES. Callers must fail closed when the
// store or PREFS_TOKEN_SECRET is unset, and when a store read/write fails.
// Nonces are stored in the same KV binding under nonce:<id>. Never fall back to
// Cache API or isolate memory for nonce enforcement.
// Never log a token, a payload, an email address, or the secret.

const TOKEN_TTL_SEC = { manage: 24 * 3600 };
const TOKEN_RE = /^[0-9a-f]{64}$/;
const KEY_PREFIX = "prefs:";
const NONCE_PREFIX = "nonce:";
const READ_RETRY_DELAYS_MS = [40, 80, 120];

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

function storeKey(token) {
  return KEY_PREFIX + token;
}

function nonceKey(nonce) {
  return NONCE_PREFIX + nonce;
}

function kvTtl(ttlSec) {
  const ttl = Number(ttlSec);
  if (!Number.isFinite(ttl)) return 60;
  return Math.max(60, Math.floor(ttl));
}

function nonceTtl(exp) {
  return Math.max(60, exp - Math.floor(Date.now() / 1000) + 60);
}

async function readWithRetry(store, key) {
  let stored = await store.get(key);
  if (stored) return stored;
  for (const delay of READ_RETRY_DELAYS_MS) {
    await sleep(delay);
    stored = await store.get(key);
    if (stored) return stored;
  }
  return stored;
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
  const ttl = Number.isFinite(ttlSec) ? ttlSec : TOKEN_TTL_SEC.manage;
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
    await store.put(storeKey(token), payload, { expirationTtl: kvTtl(ttl) });
    const readBack = await readWithRetry(store, storeKey(token));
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
    stored = await readWithRetry(store, storeKey(raw));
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

// GET must not call this. Consume only on a confirmed POST, before any Kit mutation.
export async function consumeNonce(env, nonce, exp, token) {
  const id = String(nonce || "");
  if (!id) return { ok: false, reason: "invalid" };
  const store = prefsStore(env);
  if (!store) return { ok: false, reason: "unconfigured" };
  const ttl = nonceTtl(exp);
  try {
    const seen = await store.get(nonceKey(id));
    if (seen) return { ok: false, reason: "used" };
    await store.put(nonceKey(id), "1", { expirationTtl: ttl });
  } catch (_) {
    return { ok: false, reason: "unavailable" };
  }
  const raw = String(token || "").trim().toLowerCase();
  if (TOKEN_RE.test(raw) && typeof store.delete === "function") {
    try {
      await store.delete(storeKey(raw));
    } catch (_) { /* nonce marker still blocks reuse */ }
  }
  return { ok: true };
}

export async function nonceConsumed(env, nonce) {
  const id = String(nonce || "");
  if (!id) return { consumed: true, reason: "invalid" };
  const store = prefsStore(env);
  if (!store) return { consumed: true, reason: "unconfigured" };
  try {
    if (await store.get(nonceKey(id))) return { consumed: true };
  } catch (_) {
    return { consumed: true, reason: "unavailable" };
  }
  return { consumed: false };
}

export function manageUrl(token) {
  return `https://stationerydropwatch.com/api/email-prefs?token=${encodeURIComponent(token)}`;
}

export const PREFS_TOKEN = { TOKEN_TTL_SEC, KEY_PREFIX, NONCE_PREFIX, TOKEN_RE, READ_RETRY_DELAYS_MS };
