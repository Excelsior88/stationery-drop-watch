// In-memory KV stand-in for preference-token tests. Production code never uses this.
export function memoryPrefsKv() {
  const rows = new Map();
  return {
    rows,
    failGet: false,
    failPut: false,
    async get(key) {
      if (this.failGet) throw new Error("kv get failed");
      return rows.has(key) ? rows.get(key) : null;
    },
    async put(key, value) {
      if (this.failPut) throw new Error("kv put failed");
      rows.set(String(key), String(value));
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
