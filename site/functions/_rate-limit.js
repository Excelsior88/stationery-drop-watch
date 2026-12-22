// Per-IP POST throttle for Pages Functions. Complements Turnstile, the honeypot and the same-origin check.
// Cloudflare's Cache API is per-colo, so this is a practical guard, not a global WAF rule.
// A true edge limit (Security rules > Rate limiting) still has to be set in the Cloudflare dashboard.
const WINDOW_SEC = 600;
const LIMIT = 8;
const memory = new Map();

function clientIp(request) {
  return (request.headers.get("cf-connecting-ip") || "").trim();
}

function memoryHit(key) {
  const now = Date.now();
  const row = memory.get(key);
  if (!row || now - row.start >= WINDOW_SEC * 1000) {
    memory.set(key, { start: now, count: 1 });
    return false;
  }
  row.count += 1;
  return row.count > LIMIT;
}

export async function tooManyRequests(request, bucket) {
  const ip = clientIp(request);
  // Tests and some local runs omit CF-Connecting-IP. Do not lump those callers into one bucket.
  if (!ip) return false;
  const windowId = Math.floor(Date.now() / (WINDOW_SEC * 1000));
  const key = `${bucket}:${ip}:${windowId}`;
  try {
    if (typeof caches !== "undefined" && caches.default) {
      const cacheKey = new Request(`https://stationerydropwatch.com/.well-known/rate-limit/${encodeURIComponent(key)}`);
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

export const RATE_LIMIT = { WINDOW_SEC, LIMIT };
