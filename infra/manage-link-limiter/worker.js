// Pages selects one object per HMAC of a normalized address for request limits.
// Used-link markers live on separate objects named by the random nonce.
const WINDOW_MS = 60 * 60 * 1000;
const LIMIT = 3;

// A bare 204 from the old reservation-only Worker cannot confirm a claim.
function acknowledge(result) {
  return new Response(null, { status: 204, headers: { "X-SDW-Link-Result": result } });
}

export class ManageLinkLimiter {
  constructor(ctx) {
    this.storage = ctx.storage;
  }

  async fetch(request) {
    const url = new URL(request.url);
    const path = url.pathname;
    if (path === "/consume") {
      // Keep POST for older Pages deployments while the Worker rolls out first.
      if (request.method !== "PUT" && request.method !== "POST") return new Response(null, { status: 405 });
      return this.consume(url.searchParams.get("exp"));
    }
    if (path === "/used") {
      if (request.method !== "GET" && request.method !== "POST") {
        return new Response(null, { status: 405 });
      }
      return this.used();
    }
    if (path !== "/reserve") return new Response(null, { status: 404 });
    if (request.method !== "POST") return new Response(null, { status: 405 });
    const allowed = await this.update(true);
    return allowed ? acknowledge("reserved") : new Response(null, { status: 429 });
  }

  async alarm() {
    if (this.storage.kv.get("used") != null) {
      await this.storage.deleteAll();
      return;
    }
    await this.update(false);
  }

  async consume(expRaw) {
    const exp = Number(expRaw);
    const now = Math.floor(Date.now() / 1000);
    if (!expRaw || !Number.isFinite(exp)) return new Response(null, { status: 400 });
    if (exp <= now) return new Response(null, { status: 410 });
    // SQLite-backed storage.kv is synchronous. Claim the marker before any await
    // so a second request on this object cannot also observe it as unused.
    if (this.markerActive(now)) return new Response(null, { status: 409 });
    this.storage.kv.put("used", exp);
    await this.storage.setAlarm(exp * 1000);
    return acknowledge("consumed");
  }

  async used() {
    const now = Math.floor(Date.now() / 1000);
    if (!this.markerActive(now)) {
      if (this.storage.kv.get("used") != null) await this.storage.deleteAll();
      return acknowledge("unused");
    }
    return new Response(null, { status: 409 });
  }

  markerActive(now) {
    const exp = Number(this.storage.kv.get("used"));
    return Number.isFinite(exp) && exp > now;
  }

  async update(reserve) {
    // SQLite-backed storage.kv is synchronous. No request or alarm can interleave
    // between reading the window and reserving a slot on this object.
    const now = Date.now();
    const expires = (this.storage.kv.get("expires") || []).filter((at) => at > now);
    if (reserve) {
      if (expires.length >= LIMIT) return false;
      expires.push(now + WINDOW_MS);
    }
    if (!expires.length) {
      await this.storage.deleteAll();
      return;
    }
    this.storage.kv.put("expires", expires);
    await this.storage.setAlarm(Math.min(...expires));
    return true;
  }
}

// The namespace binding is the only entry point for reservations.
export default { fetch: () => new Response(null, { status: 404 }) };
