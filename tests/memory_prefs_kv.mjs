// In-memory KV stand-in for preference-token tests. Production code never uses this.
export function memoryPrefsKv() {
  const rows = new Map();
  const writes = [];
  return {
    rows,
    writes,
    failGet: false,
    failPut: false,
    failGetPrefix: "",
    failPutPrefix: "",
    missOnce: new Set(),
    async get(key) {
      const id = String(key);
      if (this.failGet || (this.failGetPrefix && id.startsWith(this.failGetPrefix))) {
        throw new Error("kv get failed");
      }
      if (this.missOnce.has(id)) {
        this.missOnce.delete(id);
        return null;
      }
      return rows.has(id) ? rows.get(id) : null;
    },
    async put(key, value, opts = {}) {
      const id = String(key);
      if (this.failPut || (this.failPutPrefix && id.startsWith(this.failPutPrefix))) {
        throw new Error("kv put failed");
      }
      writes.push({ key: id, value: String(value), expirationTtl: opts && opts.expirationTtl });
      rows.set(id, String(value));
    },
    async delete(key) {
      rows.delete(String(key));
    },
  };
}

export function emailUrlNeedles(email) {
  const raw = String(email || "");
  const lower = raw.toLowerCase();
  const variants = new Set([raw, lower, raw.toUpperCase()]);
  const needles = [];
  for (const value of variants) {
    if (!value) continue;
    needles.push(value);
    needles.push(encodeURIComponent(value));
    needles.push(encodeURIComponent(value).replace(/%40/gi, "@"));
    const b64 = Buffer.from(value, "utf8").toString("base64");
    const b64url = b64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
    needles.push(b64, b64.replace(/=+$/g, ""), b64url);
    const lowerB64 = Buffer.from(value.toLowerCase(), "utf8").toString("base64");
    needles.push(lowerB64, lowerB64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, ""));
  }
  return [...new Set(needles.filter(Boolean))];
}

export function assertNoEmailInUrl(assert, url, email) {
  const text = String(url || "");
  for (const needle of emailUrlNeedles(email)) {
    assert.equal(text.includes(needle), false, `URL leaked email encoding: ${needle}`);
  }
  assert.doesNotMatch(text, /[?&]email=/i);
}
