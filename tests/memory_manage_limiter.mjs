// Run the real Durable Object against a separate synchronous store per object ID.
import { ManageLinkLimiter } from "../infra/manage-link-limiter/worker.js";

export function memoryManageLimiter() {
  const objects = new Map();
  return {
    objects,
    idFromName: (name) => name,
    get(id) {
      if (!objects.has(id)) {
        const rows = new Map();
        const storage = {
          kv: { get: (k) => rows.get(k), put: (k, v) => rows.set(k, v) },
          async setAlarm(at) { this.nextAlarm = at; },
          async deleteAll() { rows.clear(); this.nextAlarm = null; },
        };
        objects.set(id, new ManageLinkLimiter({ storage }));
      }
      const object = objects.get(id);
      return { fetch: (url, init) => object.fetch(new Request(url, init)) };
    },
  };
}
