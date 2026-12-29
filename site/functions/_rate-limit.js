// Per-IP POST throttle for Pages Functions. Complements Turnstile, the honeypot and the same-origin check.
// Cache keys and the isolate map store a salted, windowed SHA-256 digest of the IP, never the raw address.
// Cloudflare's Cache API is per-colo, so this is a practical guard, not a global WAF rule.
// When a native RATE_LIMITER binding is configured, that limiter runs first and this helper falls back cleanly.
const WINDOW_SEC = 600;
const LIMIT = 8;
const RECIPIENT_WINDOW_SEC = 3600;
const RECIPIENT_LIMIT = 3;
const MAX_MEMORY = 2048;
const memory = new Map();
const te = new TextEncoder();

function clientIp(request) {
  return (request.headers.get("cf-connecting-ip") || "").trim();
}

function rateSalt(env) {
  const dedicated = env && env.RATE_LIMIT_SALT;
  if (typeof dedicated === "string" && dedicated.trim()) return dedicated;
  const prefs = env && env.PREFS_TOKEN_SECRET;
  if (typeof prefs === "string" && prefs.trim()) return prefs;
  return "sdw-rate-limit";
}

function toHex(buffer) {
  return [...new Uint8Array(buffer)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function hashClientKey(ip, bucket, windowId, env) {
  const material = `${rateSalt(env)}|${bucket}|${windowId}|${ip}`;
  const digest = await crypto.subtle.digest("SHA-256", te.encode(material));
  return toHex(digest);
}

function evictMemory(now) {
  for (const [key, row] of memory) {
    const windowSec = row && row.windowSec ? row.windowSec : WINDOW_SEC;
    if (!row || now - row.start >= windowSec * 1000) memory.delete(key);
  }
  while (memory.size > MAX_MEMORY) {
    const first = memory.keys().next().value;
    memory.delete(first);
  }
}

function memoryHit(key, windowSec = WINDOW_SEC, limit = LIMIT) {
  const now = Date.now();
  evictMemory(now);
  const row = memory.get(key);
  if (!row || now - row.start >= windowSec * 1000) {
    memory.set(key, { start: now, count: 1, windowSec });
    evictMemory(now);
    return false;
  }
  row.count += 1;
  return row.count > limit;
}

async function nativeLimited(env, key) {
  const limiter = env && (env.RATE_LIMITER || env.SUBSCRIBE_RATE_LIMITER);
  if (!limiter || typeof limiter.limit !== "function") return null;
  try {
    const result = await limiter.limit({ key });
    if (result && result.success === false) return true;
    if (result && result.success === true) return false;
  } catch (_) { /* fall through to Cache / memory */ }
  return null;
}

export async function tooManyRequests(request, bucket, env) {
  const ip = clientIp(request);
  // Tests and some local runs omit CF-Connecting-IP. Do not lump those callers into one bucket.
  if (!ip) return false;
  const windowId = Math.floor(Date.now() / (WINDOW_SEC * 1000));
  const key = await hashClientKey(ip, bucket, windowId, env);
  const native = await nativeLimited(env, key);
  if (native === true) return true;
  if (native === false) return false;
  try {
    if (typeof caches !== "undefined" && caches.default) {
      const cacheKey = new Request(`https://stationerydropwatch.com/.well-known/rate-limit/${key}`);
      const hit = await caches.default.match(cacheKey);
      const count = hit ? parseInt(await hit.text(), 10) || 0 : 0;
      if (count >= LIMIT) return true;
      await caches.default.put(cacheKey, new Response(String(count + 1), {
        headers: { "Cache-Control": `max-age=${WINDOW_SEC}` },
      }));
      return false;
    }
  } catch (_) { /* Cache API unavailable: fall through to the isolate map */ }
  return memoryHit(key);
}

// Per-recipient management-email throttle. Reuses the same salted Cache API / isolate
// map as the IP limiter. The raw address is hashed and never stored.
export async function tooManyRecipientRequests(email, bucket, env) {
  const normalized = String(email || "").trim().toLowerCase();
  if (!normalized) return false;
  const windowId = Math.floor(Date.now() / (RECIPIENT_WINDOW_SEC * 1000));
  const key = await hashClientKey(normalized, bucket, windowId, env);
  try {
    if (typeof caches !== "undefined" && caches.default) {
      const cacheKey = new Request(`https://stationerydropwatch.com/.well-known/rate-limit/${key}`);
      const hit = await caches.default.match(cacheKey);
      const count = hit ? parseInt(await hit.text(), 10) || 0 : 0;
      if (count >= RECIPIENT_LIMIT) return true;
      await caches.default.put(cacheKey, new Response(String(count + 1), {
        headers: { "Cache-Control": `max-age=${RECIPIENT_WINDOW_SEC}` },
      }));
      return false;
    }
  } catch (_) { /* Cache API unavailable: fall through to the isolate map */ }
  return memoryHit(key, RECIPIENT_WINDOW_SEC, RECIPIENT_LIMIT);
}

export function resetRateLimitMemory() {
  memory.clear();
}

export function rateLimitMemoryKeys() {
  evictMemory(Date.now());
  return [...memory.keys()];
}

export function rateLimitMemorySize() {
  evictMemory(Date.now());
  return memory.size;
}

export const RATE_LIMIT = { WINDOW_SEC, LIMIT, MAX_MEMORY };
export const RECIPIENT_RATE_LIMIT = { WINDOW_SEC: RECIPIENT_WINDOW_SEC, LIMIT: RECIPIENT_LIMIT };
