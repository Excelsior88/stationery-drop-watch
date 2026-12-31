// Per-IP POST throttle for Pages Functions. Complements Turnstile, the honeypot and the same-origin check.
// Cache keys and the isolate map store a salted, windowed SHA-256 digest of the IP, never the raw address.
// Cloudflare's Cache API is per-colo, so this is a practical guard, not a global WAF rule.
// Strict mode uses the shared limiter and refuses a missing binding, key or acknowledgement.
// The compatibility path uses the native binding first, then best-effort local controls.
const WINDOW_SEC = 600;
const LIMIT = 8;
const MAX_MEMORY = 2048;
const memory = new Map();
const te = new TextEncoder();

function clientIp(request) {
  return (request.headers.get("cf-connecting-ip") || "").trim();
}

let isolateSalt;
function rateSalt(env) {
  const dedicated = env && env.RATE_LIMIT_SALT;
  if (typeof dedicated === "string" && dedicated.trim()) return dedicated;
  const prefs = env && env.PREFS_TOKEN_SECRET;
  if (typeof prefs === "string" && prefs.trim()) return prefs;
  return (isolateSalt ??= crypto.randomUUID());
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
    if (!row || now - row.start >= WINDOW_SEC * 1000) memory.delete(key);
  }
  while (memory.size > MAX_MEMORY) {
    const first = memory.keys().next().value;
    memory.delete(first);
  }
}

function memoryHit(key) {
  const now = Date.now();
  evictMemory(now);
  const row = memory.get(key);
  if (!row || now - row.start >= WINDOW_SEC * 1000) {
    memory.set(key, { start: now, count: 1 });
    evictMemory(now);
    return false;
  }
  row.count += 1;
  return row.count > LIMIT;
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

const totals = new Map();
function observe(mode) {
  const count = 1 + (totals.get(mode) || 0);
  totals.set(mode, count);
  if (count === 1 || count % 100 === 0) {
    console.info(JSON.stringify({ event: "request_limit_mode", mode, count }));
  }
}

async function coordinated(env, key) {
  const binding = env.MANAGE_LINK_LIMITER;
  let timer;
  try {
    const stub = binding.get(binding.idFromName("rate:" + key));
    const r = await Promise.race([
      stub.fetch("https://limiter.internal/rate", { method: "POST" }),
      new Promise((_, reject) => { timer = setTimeout(() => reject(new Error("timeout")), 1500); }),
    ]);
    if (r.status === 429) return true;
    if (r.status !== 204 || r.headers.get("X-SDW-Link-Result") !== "counted") throw new Error("Unavailable");
    observe("shared");
    return false;
  } catch {
    observe("shared_unavailable");
    return null;
  } finally {
    clearTimeout(timer);
  }
}

// null means a required enforcement dependency is unavailable. Callers return 503.
export async function tooManyRequests(request, bucket, env) {
  const ip = clientIp(request);
  const mode = String(env?.SDW_RATE_LIMIT_MODE ?? "compat").trim();
  if (mode !== "compat") {
    const salt = env?.RATE_LIMIT_SALT;
    if (mode !== "shared" || !ip || typeof salt !== "string" || salt.trim().length < 32 ||
        salt.trim() === String(env.PREFS_TOKEN_SECRET || "").trim()) {
      observe("misconfigured");
      return null;
    }
    const key = await hashClientKey(ip, bucket, Math.floor(Date.now() / (WINDOW_SEC * 1000)), env);
    return coordinated(env, key);
  }
  // Tests and some local runs omit CF-Connecting-IP. Do not lump those callers into one bucket.
  if (!ip) return false;
  const windowId = Math.floor(Date.now() / (WINDOW_SEC * 1000));
  const key = await hashClientKey(ip, bucket, windowId, env);
  const native = await nativeLimited(env, key);
  if (native === true) return true;
  if (native === false) return false;
  // Count locally even on cache hits. A concurrent cache read cannot reset the isolate counter.
  if (memoryHit(key)) return true;
  try {
    if (typeof caches !== "undefined" && caches.default) {
      observe("cache");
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
  observe("isolate");
  return false;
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
