// GET/POST /api/email-prefs: switch restock-email cadence for a confirmed Kit subscriber.
// GET never mutates Kit tags (email security scanners pre-fetch links). It only renders a confirmation form.
// Kit instant-alert emails link here with Liquid (?email=...&mode=daily); those GET links stay unsigned.
// POST checks same-origin, verifies Cloudflare Turnstile, looks the address up in Kit v4, and swaps cadence tags
// only when the subscriber is active. After that swap it also syncs hidden instant:<tracker> mirror tags so a later
// Kit filter on those mirrors follows the chosen cadence. Unknown, unconfirmed and unsubscribed addresses get the
// same confirmation page, so the reply never says who is on the list.
// Secrets: KIT_API_KEY (same Pages env var as subscribe.js), TURNSTILE_SECRET. Never log or return either key.
import { tooManyRequests, RATE_LIMIT } from "../_rate-limit.js";

const KIT_API = "https://api.kit.com/v4";
const INSTANT_TAG = "27596425";
const DAILY_TAG = "27596334";
// Same public tracker tag id -> slug map as subscribe.js. Used only to keep hidden instant:<slug> mirrors in sync.
const TAG_SLUGS = { "26280763": "hobonichi", "26280764": "dot-grid", "26280765": "inks", "27283429": "everyday-notebooks", "27299974": "field-notes", "27864106": "tomoe-river-planners" };
const MIRROR_NAMES = new Set(Object.values(TAG_SLUGS).map((slug) => `instant:${slug}`));
const SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify";
const TURNSTILE_SITEKEY = "0x4AAAAAAGM1G3F90gZdAcnK";
const EMAIL_RE = /^[^\s@<>()[\]\\,;:"]+@[^\s@<>()[\]\\,;:"]+\.[^\s@<>()[\]\\,;:"]{2,}$/;
const HOME = "https://stationerydropwatch.com/";

const MSG = {
  missing: "This preference link is incomplete or invalid. Open the switch link from a Stationery Drop Watch email, or go back to the site.",
  origin: "That request didn't come from our site.",
  method: "Open the preference link from a Stationery Drop Watch email.",
  check: "The anti-spam check didn't pass. Please reload the page and try again. It needs JavaScript and a browser that can run Cloudflare Turnstile.",
  upstream: "We couldn't update that preference just now. Please try again in a few minutes.",
  saved: "Thanks. If this address is on our restock list, the email preference is updated.",
  rate: "Too many preference changes from this network. Please wait a few minutes and try again.",
};

const ACTION = {
  daily: "Switch to once-a-day evening roundup (8:30 PM ET)",
  instant: "Switch back to instant restock alerts",
};

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Pages does not copy cloudflare/_headers onto Functions. Inline CSS is allowed here; the confirm form posts back to this path.
// Turnstile needs its script, challenge frame, and siteverify connection.
const SECURITY = {
  "Content-Security-Policy": "default-src 'none'; script-src https://challenges.cloudflare.com; style-src 'unsafe-inline' https://challenges.cloudflare.com; img-src https://challenges.cloudflare.com data:; font-src 'self'; connect-src https://challenges.cloudflare.com; frame-src https://challenges.cloudflare.com; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
  "Strict-Transport-Security": "max-age=31536000; includeSubDomains; preload",
  "Referrer-Policy": "no-referrer",
};

function page(status, title, body) {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>${esc(title)} | Stationery Drop Watch</title>
<style>@font-face{font-family:"Newsreader";src:url(/assets/fonts/newsreader-var.woff2) format("woff2");font-weight:500 700;font-style:normal;font-display:swap}@font-face{font-family:"Liberation Sans";src:url(/assets/fonts/liberation-sans-regular.woff2) format("woff2");font-weight:400;font-style:normal;font-display:swap}@font-face{font-family:"Liberation Sans";src:url(/assets/fonts/liberation-sans-bold.woff2) format("woff2");font-weight:600 700;font-style:normal;font-display:swap}body{margin:0;background:#fbf6ec;color:#2d2a32;font:17px/1.55 "Liberation Sans",system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}main{max-width:560px;margin:12vh auto;padding:0 20px}h1{font-family:"Newsreader","Iowan Old Style","Palatino Linotype",Palatino,"Book Antiqua",Georgia,serif;font-weight:600;font-size:1.7rem;margin:0 0 .4em}a{color:#a8452e}.brand{font-size:1rem;margin-bottom:1.5rem}.btn{display:inline-block;margin-top:.8rem;padding:.55em 1.1em;background:#a8452e;color:#fff;border:0;border-radius:8px;text-decoration:none;font:600 1rem "Liberation Sans",system-ui,sans-serif;cursor:pointer}form{margin:1rem 0 0}.cf-turnstile{margin:.8rem 0 0}</style></head>
<body><main><p class="brand"><a href="/">Stationery Drop Watch</a></p>${body}<p><a class="btn" href="${HOME}">Back to the site</a></p></main></body></html>`;
  return new Response(html, {
    status,
    headers: { "cache-control": "no-store", "x-robots-tag": "noindex", "content-type": "text/html; charset=utf-8", ...SECURITY },
  });
}

function parseEmail(value) {
  const email = String(value || "").trim().toLowerCase();
  if (!email || email.length > 254 || !EMAIL_RE.test(email)) return "";
  return email;
}

function parseMode(value) {
  const mode = String(value || "").trim().toLowerCase();
  return mode === "daily" || mode === "instant" ? mode : "";
}

function hostAllowed(host, requestHost) {
  return !!host && (host === requestHost || host === "stationerydropwatch.com");
}

function sameOrigin(request) {
  const requestHost = new URL(request.url).host;
  const origin = request.headers.get("origin");
  if (origin !== null) {
    try { return hostAllowed(new URL(origin).host, requestHost); } catch (_) { return false; }
  }
  const referer = request.headers.get("referer");
  if (referer) {
    try { return hostAllowed(new URL(referer).host, requestHost); } catch (_) { return false; }
  }
  return false;
}

async function readPost(request) {
  const ct = request.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    const j = await request.json();
    return { email: j.email || j.email_address, mode: j.mode, token: j["cf-turnstile-response"] || j.token };
  }
  const f = await request.formData();
  return { email: f.get("email"), mode: f.get("mode"), token: f.get("cf-turnstile-response") };
}

async function kit(env, method, path, body) {
  const headers = { "X-Kit-Api-Key": env.KIT_API_KEY, Accept: "application/json" };
  const init = { method, headers };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const r = await fetch(`${KIT_API}${path}`, init);
  let data = null;
  try { data = await r.json(); } catch (_) { /* empty body, including 204 */ }
  return { status: r.status, data };
}

async function listSubscriberTags(env, subId) {
  const tags = [];
  let after = "";
  for (let pageNum = 0; pageNum < 20; pageNum++) {
    const qs = after ? `?per_page=1000&after=${encodeURIComponent(after)}` : "?per_page=1000";
    const listed = await kit(env, "GET", `/subscribers/${subId}/tags${qs}`);
    if (listed.status !== 200) return null;
    const pageTags = Array.isArray(listed.data && listed.data.tags) ? listed.data.tags : [];
    tags.push(...pageTags);
    const pag = listed.data && listed.data.pagination;
    if (!pag || !pag.has_next_page || !pag.end_cursor) return tags;
    after = String(pag.end_cursor);
  }
  return null;
}

// Keep hidden instant:<tracker> mirrors aligned with cadence. Tracker tags themselves are never added or removed here.
async function syncInstantMirrors(env, subId, mode) {
  const tags = await listSubscriberTags(env, subId);
  if (!tags) return false;
  if (mode === "daily") {
    for (const tag of tags) {
      if (!MIRROR_NAMES.has(String(tag.name || ""))) continue;
      const removed = await kit(env, "DELETE", `/tags/${tag.id}/subscribers/${subId}`);
      // 404: the mirror was already absent. The subscriber still ends without instant:<tracker> tags.
      if (removed.status !== 204 && removed.status !== 200 && removed.status !== 404) return false;
    }
    return true;
  }
  const held = new Set(tags.map((t) => String(t.id)));
  for (const [tid, slug] of Object.entries(TAG_SLUGS)) {
    if (!held.has(tid)) continue;
    // POST /v4/tags is idempotent on name (200 if the tag already exists, 201 if Kit created it).
    const ensured = await kit(env, "POST", "/tags", { name: `instant:${slug}` });
    if (ensured.status !== 200 && ensured.status !== 201) return false;
    const mirrorId = ensured.data && ensured.data.tag && ensured.data.tag.id;
    if (!mirrorId) return false;
    const mirrored = await kit(env, "POST", `/tags/${mirrorId}/subscribers/${subId}`, {});
    if (mirrored.status !== 200 && mirrored.status !== 201) return false;
  }
  return true;
}

async function verifyTurnstile(request, env, token) {
  if (!token) return { ok: false, status: 400 };
  const vf = new URLSearchParams({ secret: env.TURNSTILE_SECRET, response: String(token) });
  const ip = request.headers.get("cf-connecting-ip");
  if (ip) vf.set("remoteip", ip);
  let verdict;
  try { verdict = await (await fetch(SITEVERIFY, { method: "POST", body: vf })).json(); } catch (_) { return { ok: false, status: 502 }; }
  // siteverify success is not enough: the token must have been issued for this host.
  if (!verdict || verdict.success !== true || verdict.hostname !== "stationerydropwatch.com") return { ok: false, status: 400 };
  return { ok: true };
}

function confirmForm(email, mode) {
  return `<h1>${esc(ACTION[mode])}</h1>
<p>Confirm this change for <strong>${esc(email)}</strong>. Nothing changes until you press the button.</p>
<form method="POST" action="/api/email-prefs">
  <input type="hidden" name="email" value="${esc(email)}">
  <input type="hidden" name="mode" value="${esc(mode)}">
  <div class="cf-turnstile" data-sitekey="${TURNSTILE_SITEKEY}" data-appearance="interaction-only" data-theme="light" data-size="compact"></div>
  <button class="btn" type="submit">Confirm</button>
</form>
<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>`;
}

export async function onRequest(context) {
  const { request, env } = context;
  if (request.method === "GET" || request.method === "HEAD") {
    const url = new URL(request.url);
    const email = parseEmail(url.searchParams.get("email"));
    const mode = parseMode(url.searchParams.get("mode"));
    if (!email || !mode) return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.missing)}</p>`);
    const res = page(200, "Confirm email preference", confirmForm(email, mode));
    if (request.method === "HEAD") return new Response(null, { status: res.status, headers: res.headers });
    return res;
  }
  if (request.method !== "POST") return page(405, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.method)}</p>`);

  if (!sameOrigin(request)) return page(403, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.origin)}</p>`);

  if (await tooManyRequests(request, "email-prefs")) {
    const limited = page(429, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.rate)}</p>`);
    const headers = new Headers(limited.headers);
    headers.set("retry-after", String(RATE_LIMIT.WINDOW_SEC));
    return new Response(limited.body, { status: 429, headers });
  }

  let body;
  try { body = await readPost(request); } catch (_) { return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.missing)}</p>`); }
  const email = parseEmail(body.email);
  const mode = parseMode(body.mode);
  if (!email || !mode) return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.missing)}</p>`);

  if (!env.KIT_API_KEY || !env.TURNSTILE_SECRET) return page(503, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.upstream)}</p>`);

  const checked = await verifyTurnstile(request, env, body.token);
  if (!checked.ok) {
    const msg = checked.status === 502 ? MSG.upstream : MSG.check;
    return page(checked.status, "Email preference", `<h1>Email preference</h1><p>${esc(msg)}</p>`);
  }

  try {
    const listed = await kit(env, "GET", `/subscribers?email_address=${encodeURIComponent(email)}&status=all`);
    if (listed.status !== 200) return page(502, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.upstream)}</p>`);
    const subs = Array.isArray(listed.data && listed.data.subscribers) ? listed.data.subscribers : [];
    const sub = subs.find((s) => String(s.email_address || "").trim().toLowerCase() === email);
    // Only a confirmed (active) subscriber is updated. Anyone else gets the same saved page.
    if (sub && sub.state === "active" && sub.id) {
      const add = mode === "daily" ? DAILY_TAG : INSTANT_TAG;
      const remove = mode === "daily" ? INSTANT_TAG : DAILY_TAG;
      const tagged = await kit(env, "POST", `/tags/${add}/subscribers/${sub.id}`, {});
      if (tagged.status !== 200 && tagged.status !== 201) return page(502, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.upstream)}</p>`);
      const untagged = await kit(env, "DELETE", `/tags/${remove}/subscribers/${sub.id}`);
      // 404: the other cadence tag was already absent. The subscriber still ends on the requested cadence.
      if (untagged.status !== 204 && untagged.status !== 200 && untagged.status !== 404) {
        return page(502, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.upstream)}</p>`);
      }
      if (!(await syncInstantMirrors(env, sub.id, mode))) {
        return page(502, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.upstream)}</p>`);
      }
    }
  } catch (_) {
    return page(502, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.upstream)}</p>`);
  }
  return page(200, "Preference saved", `<h1>Preference saved</h1><p>${esc(MSG.saved)}</p>`);
}
