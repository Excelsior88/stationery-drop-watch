// POST /api/subscribe: restock-alert signup.
// Flow: honeypot -> same-origin check -> email + tag/item validation -> Cloudflare Turnstile siteverify -> Kit API v4.
// Kit: create the subscriber as "inactive", add it to the double opt-in form (this is the call that makes Kit send its
// confirmation email), then apply the chosen tracker tag ids and the matching cadence tag. Instant signups also get a
// hidden instant:<tracker> mirror tag per chosen tracker, so a later Kit `any` filter can mix tracker-wide instant
// alerts with item tags. Valid `items[]` (or a single `item`, for older clients) are canonical ids from the build
// allowlist, deduped, and capped at 10. Each applies item:<canonical_id>, plus instant-alerts only: any cadence
// field is ignored, and there is no tracker tag and no instant:<tracker> mirror, so the address stays out of
// whole-tracker blasts.
// Tags can be applied before confirmation (checked Nov 22, 2026).
// Secrets (Pages environment secrets, never committed): KIT_API_KEY, TURNSTILE_SECRET.
import { tooManyRequests, RATE_LIMIT } from "../_rate-limit.js";
import { CANONICAL_ITEMS } from "./_canonical-items.js";

const KIT_API = "https://api.kit.com/v4";
const KIT_FORM_ID = "10225471";
const TAGS = { "26280763": "Hobonichi", "26280764": "Dot grid journals", "26280765": "Limited-edition inks", "27283429": "Everyday notebooks", "27299974": "Field Notes", "27864106": "Tomoe River planners" };
// Public tracker tag id -> slug. Used only to name the hidden instant:<slug> mirror tags; the form still posts the ids above.
const TAG_SLUGS = { "26280763": "hobonichi", "26280764": "dot-grid", "26280765": "inks", "27283429": "everyday-notebooks", "27299974": "field-notes", "27864106": "tomoe-river-planners" };
// Cadence tags: instant-alerts 27596425, daily-roundup 27596334. Applied only for new / unconfirmed (inactive) subscribers.
const CADENCE_TAGS = { instant: "27596425", daily: "27596334" };
const SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify";
const EMAIL_RE = /^[^\s@<>()[\]\\,;:"]+@[^\s@<>()[\]\\,;:"]+\.[^\s@<>()[\]\\,;:"]{2,}$/;
const KIT_HOSTED_FORM = "https://stationery-drop-watch.kit.com/ada05fa216";

const MSG = {
  // One reply for new, already-subscribed and previously unsubscribed addresses, so the form never tells anyone
  // whether an address is (or was) on the list. Only a new address gets Kit's confirmation email, hence "New here?".
  // The rejoin link is not in this text: the page script adds "Unsubscribed before? Rejoin here." as a real link to
  // its own copy of the Kit signup URL when the reply has rejoin: true (the no-JS page adds the same link).
  ok: "Almost done! New here? Check your inbox for a confirmation email and click the link in it (check spam if it doesn't show up).",
  email: "That email address doesn't look right. Please check it and try again.",
  tags: "Pick at least one tracker so we know what to email you about.",
  item: "That item isn't one we track. Please pick an item from the tracker.",
  itemLimit: "You can watch up to 10 items at once. Remove one to add another.",
  check: "The anti-spam check didn't pass. Please reload the page and try again. It needs JavaScript and a browser that can run Cloudflare Turnstile.",
  origin: "That request didn't come from our site.",
  upstream: "We couldn't add you just now. Please try again in a few minutes.",
  method: "Use the signup form on the site.",
  rate: "Too many signup attempts from this network. Please wait a few minutes and try again.",
};

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Pages does not copy cloudflare/_headers onto Functions. That site policy blocks this page's inline <style>.
// These headers are only for this response: no scripts, inline CSS allowed, HSTS at the site max-age.
const SECURITY = {
  "Content-Security-Policy": "default-src 'none'; script-src 'none'; style-src 'unsafe-inline'; img-src 'none'; font-src 'self'; connect-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
  "Strict-Transport-Security": "max-age=31536000; includeSubDomains; preload",
};

function wantsJson(request) {
  const a = request.headers.get("accept") || "";
  return a.includes("application/json") || new URL(request.url).searchParams.get("json") === "1";
}

function reply(request, status, ok, message, extra = {}) {
  const headers = { "cache-control": "no-store", "x-robots-tag": "noindex", ...SECURITY };
  if (wantsJson(request)) {
    return new Response(JSON.stringify({ ok, message, ...(ok ? { rejoin: true } : {}), ...extra }), { status, headers: { ...headers, "content-type": "application/json; charset=utf-8" } });
  }
  const fallback = ok ? `<p>Unsubscribed before? <a href="${KIT_HOSTED_FORM}" target="_blank" rel="noopener">Rejoin here</a>.</p>` : `<p>If this keeps happening you can also sign up on <a href="${KIT_HOSTED_FORM}">our Kit signup page</a>, or email us at <!--email_off--><a href="mailto:admin@stationerydropwatch.com">admin@stationerydropwatch.com</a><!--/email_off-->.</p>`;
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>${ok ? "Check your email" : "Signup problem"} | Stationery Drop Watch</title>
<style>@font-face{font-family:"Newsreader";src:url(/assets/fonts/newsreader-var.woff2) format("woff2");font-weight:500 700;font-style:normal;font-display:swap}@font-face{font-family:"Liberation Sans";src:url(/assets/fonts/liberation-sans-regular.woff2) format("woff2");font-weight:400;font-style:normal;font-display:swap}@font-face{font-family:"Liberation Sans";src:url(/assets/fonts/liberation-sans-bold.woff2) format("woff2");font-weight:600 700;font-style:normal;font-display:swap}body{margin:0;background:#fbf6ec;color:#2d2a32;font:17px/1.55 "Liberation Sans",system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}main{max-width:560px;margin:12vh auto;padding:0 20px}h1{font-family:"Newsreader","Iowan Old Style","Palatino Linotype",Palatino,"Book Antiqua",Georgia,serif;font-weight:600;font-size:1.7rem;margin:0 0 .4em}a{color:#a8452e}.brand{font-size:1rem;margin-bottom:1.5rem}.btn{display:inline-block;margin-top:.8rem;padding:.55em 1.1em;background:#a8452e;color:#fff;border-radius:8px;text-decoration:none}</style></head>
<body><main><p class="brand"><a href="/">Stationery Drop Watch</a></p><h1>${ok ? "Check your email" : "We couldn't sign you up"}</h1><p>${esc(message)}</p>${fallback}<a class="btn" href="/">Back to the site</a></main></body></html>`;
  return new Response(html, { status, headers: { ...headers, "content-type": "text/html; charset=utf-8" } });
}

async function readBody(request) {
  const ct = request.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    const j = await request.json();
    const tags = Array.isArray(j.tags) ? j.tags : Array.isArray(j["tags[]"]) ? j["tags[]"] : [];
    const items = Array.isArray(j.items) ? j.items : Array.isArray(j["items[]"]) ? j["items[]"] : (j.items != null && j.items !== "" ? [j.items] : []);
    return { email: j.email_address || j.email, tags, token: j["cf-turnstile-response"] || j.token, trap: j.website, cadence: j.cadence, item: j.item, items };
  }
  const f = await request.formData();
  return { email: f.get("email_address"), tags: f.getAll("tags[]").concat(f.getAll("tags")), token: f.get("cf-turnstile-response"), trap: f.get("website"), cadence: f.get("cadence"), item: f.get("item"), items: f.getAll("items[]").concat(f.getAll("items")) };
}

const ITEM_RE = /^[A-Za-z][A-Za-z0-9_-]{0,63}$/;
const MAX_WATCH_ITEMS = 10;
function rawItemValues(body) {
  const out = [];
  if (Array.isArray(body.items)) out.push(...body.items);
  else if (body.items != null && body.items !== "") out.push(body.items);
  if (body.item != null && body.item !== "") out.push(body.item);
  return out;
}
// Empty / missing items means a tracker-wide signup. Every provided value must be a known canonical id.
// Duplicate ids collapse to one. More than 10 unique ids is rejected.
function parseItems(body) {
  const seen = new Set();
  const items = [];
  for (const value of rawItemValues(body)) {
    const item = String(value || "").trim();
    if (!item) continue;
    if (!ITEM_RE.test(item) || !CANONICAL_ITEMS.has(item)) return { error: "invalid", items: [] };
    if (seen.has(item)) continue;
    seen.add(item);
    items.push(item);
    if (items.length > MAX_WATCH_ITEMS) return { error: "limit", items };
  }
  return { items };
}

function cadenceOf(value) {
  return String(value || "").trim().toLowerCase() === "daily" ? "daily" : "instant";
}

async function kit(env, path, body) {
  const r = await fetch(`${KIT_API}${path}`, {
    method: "POST",
    headers: { "X-Kit-Api-Key": env.KIT_API_KEY, "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(body),
  });
  let data = null;
  try { data = await r.json(); } catch (_) { /* empty body */ }
  return { status: r.status, data };
}

export async function onRequest(context) {
  const { request, env } = context;
  if (request.method !== "POST") {
    if (request.method === "GET" || request.method === "HEAD") {
      return new Response(null, { status: 303, headers: { ...SECURITY, location: new URL("/#alerts", request.url).toString() } });
    }
    return reply(request, 405, false, MSG.method);
  }
  // Same-origin check. A missing Origin header passes (no-JS form posts from older browsers). Anything else must parse as
  // this site's origin: "null" (sandboxed frames, some privacy browsers), a blank value or junk gets the friendly 403,
  // not an uncaught URL error (that was a 500, audit Nov 29, 2026).
  const origin = request.headers.get("origin");
  if (origin !== null) {
    let host = "";
    try { host = new URL(origin).host; } catch (_) { host = ""; }
    if (!host || host !== new URL(request.url).host) return reply(request, 403, false, MSG.origin);
  }

  if (await tooManyRequests(request, "subscribe")) {
    const limited = reply(request, 429, false, MSG.rate);
    const headers = new Headers(limited.headers);
    headers.set("retry-after", String(RATE_LIMIT.WINDOW_SEC));
    return new Response(limited.body, { status: 429, headers });
  }

  let body;
  try { body = await readBody(request); } catch (_) { return reply(request, 400, false, MSG.email); }

  // Honeypot: bots fill the hidden "website" field. Pretend it worked, do nothing.
  if (body.trap) return reply(request, 200, true, MSG.ok);

  const email = String(body.email || "").trim().toLowerCase();
  if (email.length > 254 || !EMAIL_RE.test(email)) return reply(request, 400, false, MSG.email);
  const parsedItems = parseItems(body);
  if (parsedItems.error === "invalid") return reply(request, 400, false, MSG.item);
  if (parsedItems.error === "limit") return reply(request, 400, false, MSG.itemLimit);
  const items = parsedItems.items;
  const tags = [...new Set(body.tags.map(String).filter((t) => Object.hasOwn(TAGS, t)))];
  // Item-watch signups do not need a tracker checkbox. Tracker-wide signups still do.
  if (!items.length && !tags.length) return reply(request, 400, false, MSG.tags);

  if (!env.KIT_API_KEY || !env.TURNSTILE_SECRET) return reply(request, 503, false, MSG.upstream);
  if (!body.token) return reply(request, 400, false, MSG.check);
  const vf = new URLSearchParams({ secret: env.TURNSTILE_SECRET, response: String(body.token) });
  const ip = request.headers.get("cf-connecting-ip");
  if (ip) vf.set("remoteip", ip);
  let verdict;
  try { verdict = await (await fetch(SITEVERIFY, { method: "POST", body: vf })).json(); } catch (_) { return reply(request, 502, false, MSG.upstream); }
  // siteverify success is not enough: the token must have been issued for this host.
  // A token minted on any other hostname (including a pages.dev preview) is rejected the same way as a failed check.
  if (!verdict || verdict.success !== true || verdict.hostname !== "stationerydropwatch.com") return reply(request, 400, false, MSG.check);

  try {
    const created = await kit(env, "/subscribers", { email_address: email, state: "inactive" });
    if (created.status !== 200 && created.status !== 201) {
      return created.status === 422 ? reply(request, 400, false, MSG.email) : reply(request, 502, false, MSG.upstream);
    }
    const sub = created.data.subscriber;
    // Already confirmed, unsubscribed ("cancelled"), bounced or complained: leave their tags and state alone (anyone could
    // type this address) and give the same reply as a new signup. MSG.ok carries the rejoin path for unsubscribed readers.
    if (sub.state !== "inactive") return reply(request, 200, true, MSG.ok);
    const added = await kit(env, `/forms/${KIT_FORM_ID}/subscribers/${sub.id}`, { referrer: "https://stationerydropwatch.com/" });
    if (added.status !== 200 && added.status !== 201) return reply(request, 502, false, MSG.upstream);
    // Item watchers always get instant-alerts, even if the request asked for daily-roundup.
    const cadence = items.length ? "instant" : cadenceOf(body.cadence);
    const cadenceTag = CADENCE_TAGS[cadence];
    if (items.length) {
      // Allowlisted ids only: never pass raw request text into POST /v4/tags.
      for (const item of items) {
        const ensured = await kit(env, "/tags", { name: `item:${item}` });
        if (ensured.status !== 200 && ensured.status !== 201) return reply(request, 502, false, MSG.upstream);
        const itemTagId = ensured.data && ensured.data.tag && ensured.data.tag.id;
        if (!itemTagId) return reply(request, 502, false, MSG.upstream);
        const itemTagged = await kit(env, `/tags/${itemTagId}/subscribers/${sub.id}`, {});
        if (itemTagged.status !== 200 && itemTagged.status !== 201) return reply(request, 502, false, MSG.upstream);
      }
      const cadenceTagged = await kit(env, `/tags/${cadenceTag}/subscribers/${sub.id}`, {});
      if (cadenceTagged.status !== 200 && cadenceTagged.status !== 201) return reply(request, 502, false, MSG.upstream);
    } else {
      for (const t of tags) {
        const tagged = await kit(env, `/tags/${t}/subscribers/${sub.id}`, {});
        if (tagged.status !== 200 && tagged.status !== 201) return reply(request, 502, false, MSG.upstream);
      }
      const cadenceTagged = await kit(env, `/tags/${cadenceTag}/subscribers/${sub.id}`, {});
      if (cadenceTagged.status !== 200 && cadenceTagged.status !== 201) return reply(request, 502, false, MSG.upstream);
      // Hidden mirrors: only when this signup is instant-alerts plus one or more tracker tags.
      // POST /v4/tags is idempotent on name (200 if the tag already exists, 201 if Kit created it), so a missing
      // instant:<tracker> tag is created on first use and later signups reuse the same id. Daily-roundup skips this.
      if (cadence === "instant") {
        for (const t of tags) {
          const slug = TAG_SLUGS[t];
          if (!slug) continue;
          const ensured = await kit(env, "/tags", { name: `instant:${slug}` });
          if (ensured.status !== 200 && ensured.status !== 201) return reply(request, 502, false, MSG.upstream);
          const mirrorId = ensured.data && ensured.data.tag && ensured.data.tag.id;
          if (!mirrorId) return reply(request, 502, false, MSG.upstream);
          const mirrored = await kit(env, `/tags/${mirrorId}/subscribers/${sub.id}`, {});
          if (mirrored.status !== 200 && mirrored.status !== 201) return reply(request, 502, false, MSG.upstream);
        }
      }
    }
  } catch (_) {
    return reply(request, 502, false, MSG.upstream);
  }
  return reply(request, 200, true, MSG.ok);
}
