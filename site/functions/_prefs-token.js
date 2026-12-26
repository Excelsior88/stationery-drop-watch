// HMAC-signed, expiring, single-use management tokens for /api/email-prefs.
// The query string carries only the opaque token. Email addresses stay out of URLs.
// Secret: PREFS_TOKEN_SECRET (Pages env). Callers must fail closed when it is unset.
// Never log a token, a payload, or the secret.

const TOKEN_TTL_SEC = { manage: 24 * 3600, cadence: 7 * 24 * 3600 };
const te = new TextEncoder();

function b64url(bytes) {
  let bin = "";
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  for (let i = 0; i < arr.length; i++) bin += String.fromCharCode(arr[i]);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function b64urlToBytes(text) {
  const pad = text.length % 4 === 0 ? "" : "=".repeat(4 - (text.length % 4));
  const b64 = String(text || "").replace(/-/g, "+").replace(/_/g, "/") + pad;
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function timingSafeEqual(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

async function hmacBytes(secret, message) {
  const key = await crypto.subtle.importKey("raw", te.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, te.encode(message)));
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

export async function mintPrefsToken(env, { email, purpose = "manage", mode = "", ttlSec } = {}) {
  const secret = prefsSecret(env);
  if (!secret) return "";
  const kind = purpose === "cadence" ? "cadence" : "manage";
  const ttl = Number.isFinite(ttlSec) ? ttlSec : TOKEN_TTL_SEC[kind];
  const payload = {
    v: 1,
    e: String(email || "").trim().toLowerCase(),
    p: kind,
    exp: Math.floor(Date.now() / 1000) + ttl,
    n: randomNonce(),
  };
  if (kind === "cadence" && (mode === "daily" || mode === "instant")) payload.m = mode;
  const body = b64url(te.encode(JSON.stringify(payload)));
  const sig = b64url(await hmacBytes(secret, body));
  return `${body}.${sig}`;
}

export async function verifyPrefsToken(env, token) {
  const secret = prefsSecret(env);
  if (!secret) return { ok: false, reason: "unconfigured" };
  const raw = String(token || "").trim();
  const dot = raw.lastIndexOf(".");
  if (dot < 8 || dot === raw.length - 1) return { ok: false, reason: "invalid" };
  const body = raw.slice(0, dot);
  const sig = raw.slice(dot + 1);
  let expected;
  let given;
  try {
    expected = await hmacBytes(secret, body);
    given = b64urlToBytes(sig);
  } catch (_) {
    return { ok: false, reason: "invalid" };
  }
  if (!timingSafeEqual(expected, given)) return { ok: false, reason: "invalid" };
  let payload;
  try {
    payload = JSON.parse(new TextDecoder().decode(b64urlToBytes(body)));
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

export const PREFS_TOKEN = { TOKEN_TTL_SEC, MAX_MEMORY_NONCES };
