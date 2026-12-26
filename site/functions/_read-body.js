// Shared request-body ceiling for /api/subscribe and /api/email-prefs.
// 16 KB is enough for a Turnstile token, up to 10 watched items, and the form fields.
// Check Content-Length when present, then cap the stream. Never echo submitted bytes.

export const MAX_BODY_BYTES = 16 * 1024;

const ALLOWED_TYPES = new Set([
  "application/json",
  "application/x-www-form-urlencoded",
  "multipart/form-data",
]);

export function contentTypeBase(request) {
  return String(request.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
}

export function allowedContentType(request) {
  return ALLOWED_TYPES.has(contentTypeBase(request));
}

export async function readLimitedBytes(request, maxBytes = MAX_BODY_BYTES) {
  const rawLen = request.headers.get("content-length");
  if (rawLen !== null && rawLen !== "") {
    if (!/^\d+$/.test(rawLen.trim())) return { error: 400 };
    const n = Number(rawLen);
    if (!Number.isFinite(n) || n < 0) return { error: 400 };
    if (n > maxBytes) return { error: 413 };
  }
  if (!request.body) return { ok: true, bytes: new Uint8Array(0) };
  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      const chunk = value instanceof Uint8Array ? value : new Uint8Array(value);
      total += chunk.byteLength;
      if (total > maxBytes) {
        try { await reader.cancel(); } catch (_) { /* already closed */ }
        return { error: 413 };
      }
      chunks.push(chunk);
    }
  } catch (_) {
    return { error: 400 };
  }
  const bytes = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { ok: true, bytes };
}

export async function parseLimitedBody(request, maxBytes = MAX_BODY_BYTES) {
  if (!allowedContentType(request)) return { error: 400 };
  const read = await readLimitedBytes(request, maxBytes);
  if (read.error) return read;
  const type = contentTypeBase(request);
  const headers = new Headers(request.headers);
  const replay = new Request(request.url, { method: "POST", headers, body: read.bytes });
  try {
    if (type === "application/json") {
      const text = new TextDecoder().decode(read.bytes);
      if (!text.trim()) return { error: 400 };
      const json = JSON.parse(text);
      if (!json || typeof json !== "object" || Array.isArray(json)) return { error: 400 };
      return { ok: true, kind: "json", json, bytes: read.bytes };
    }
    const form = await replay.formData();
    return { ok: true, kind: "form", form, bytes: read.bytes };
  } catch (_) {
    return { error: 400 };
  }
}
