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
    if (path === "/rate") {
      if (request.method !== "POST") return new Response(null, { status: 405 });
      const allowed = await this.update(true, 8, 600000);
      return allowed ? acknowledge("counted") : new Response(null, { status: 429 });
    }
    if (path === "/save") return this.save(request);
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

  // Separate objects keyed by a blinded subscriber identity. The owner is unique
  // per attempt, even when two forms submit the same one-use link together.
  async save(request) {
    const owner = request.headers.get("X-SDW-Owner") || "";
    const claim = request.headers.get("X-SDW-Claim") || "";
    if (!/^[0-9a-f-]{36}$/.test(owner) || !/^[0-9a-f]{64}$/.test(claim)) {
      return new Response(null, { status: 400 });
    }
    const store = this.storage.kv;
    const current = store.get("save");
    const now = Date.now();
    if (request.method === "DELETE") {
      if (current?.owner !== owner) return new Response(null, { status: 409 });
      await this.storage.deleteAll();
      return acknowledge("released");
    }
    if (request.method !== "PUT") return new Response(null, { status: 405 });
    if (current && current.until > now) {
      const result = current.claim === claim ? "duplicate" : "busy";
      return new Response(null, { status: 409, headers: { "X-SDW-Link-Result": result } });
    }
    // The Pages tag budget expires well before this lease, even if Pages exits.
    const until = now + 60000;
    store.put("save", { owner, claim, until });
    try {
      await this.storage.setAlarm(until);
    } catch (error) {
      // Do not leave a lock without a cleanup alarm. A late failure must
      // never withdraw a different attempt's replacement.
      if (store.get("save")?.owner === owner) await this.storage.deleteAll();
      throw error;
    }
    return acknowledge("locked");
  }

  async alarm() {
    const save = this.storage.kv.get("save");
    if (save) {
      if (save.until > Date.now()) await this.storage.setAlarm(save.until);
      else await this.storage.deleteAll();
      return;
    }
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

  async update(reserve, limit = LIMIT, period = WINDOW_MS) {
    // SQLite-backed storage.kv is synchronous. No request or alarm can interleave
    // between reading the window and reserving a slot on this object.
    const now = Date.now();
    const expires = (this.storage.kv.get("expires") || []).filter((at) => at > now);
    if (reserve) {
      if (expires.length >= limit) return false;
      expires.push(now + period);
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
