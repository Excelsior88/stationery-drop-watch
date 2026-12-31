import { requestBindings, boundedCall, boundedFetch, timeLeft } from "../_deadline.js";
// GET/POST /api/email-prefs: verified management for a confirmed Kit subscriber.
// GET never mutates Kit tags (email security scanners pre-fetch links). It only renders a confirmation or request form.
// Legacy unsigned ?email= / ?mode= links redirect to the request form and drop the query. Management
// tokens (?token=) stay opaque: the subscriber record lives in KV. POST requires that token (or a Turnstile-backed
// request for a new management email), checks same-origin, and consumes the token nonce before any Kit change.
// Unknown, unconfirmed and unsubscribed addresses get the same public reply, so the page never says who is on the list.
// Secrets: KIT_API_KEY, TURNSTILE_SECRET, PREFS_TOKEN_SECRET, CF_EMAIL_API_TOKEN.
// Required store: PREFS_TOKENS (or PREFS_NONCES) KV. Required vars: MANAGE_EMAIL_FROM, CF_ACCOUNT_ID.
// Requesting a new link and using a management link both require the MANAGE_LINK_LIMITER Durable Object binding.
// Never log a token, email address, management link, query string, or secret.
import { tooManyRequests, RATE_LIMIT } from "../_rate-limit.js";
import { parseLimitedBody, MAX_BODY_BYTES } from "../_read-body.js";
import { mintPrefsToken, verifyPrefsToken, consumeNonce, nonceConsumed, prefsSecret, prefsStore, manageUrl, manageLimiter, limiterAcknowledged, PREFS_TOKEN } from "../_prefs-token.js";
import { CANONICAL_ITEMS, CANONICAL_ITEM_LABELS } from "./_canonical-items.js";
import {
  TRACKER_TAGS, MAX_WATCH_ITEMS,
  kitRequest, listSubscriberTags, findSubscriberByEmail, reconcileManagedTags, reconcileSucceeded,
  selectionFromTags, isManagedTag, managedTagsMatch, CADENCE_TAGS,
} from "./_sdw-tags.js";

const SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify";
const TURNSTILE_SITEKEY = "0x4AAAAAAGM1G3F90gZdAcnK";
const EMAIL_RE = /^[^\s@<>()[\]\\,;:"]+@[^\s@<>()[\]\\,;:"]+\.[^\s@<>()[\]\\,;:"]{2,}$/;
const HOME = "https://stationerydropwatch.com/";
// First 12 hex digits of the client file's SHA-256. The function test checks both pages.
const PREFS_SCRIPT = '<script src="/assets/email-prefs.js?v=1a4d7899dfad" defer></script>';
const ITEM_RE = /^[A-Za-z][A-Za-z0-9_-]{0,63}$/;
const ADD_MATCH_LIMIT = 25;
const CF_EMAIL_SEND_TIMEOUT_MS = 8000;
const MANAGE_FAIL_TTL_SEC = 30 * 24 * 3600;
const MANAGE_FROM_NAME = "Stationery Drop Watch";
const CONTACT_EMAIL = "admin@stationerydropwatch.com";
const MANAGE_FAIL_REASONS = new Set([
  "lookup_failed",
  "token_store_failed",
  "token_unconfigured",
  "request_exception",
  "cf_email_unavailable",
  "cf_email_rejected",
  "cf_email_bounced",
  "cf_email_suppressed",
  "cf_email_unconfirmed",
  "missing_delivery_config",
  "limiter_unavailable",
  "consume_unavailable",
]);

const MSG = {
  missing: "This preference link is incomplete or invalid. Request a new management link, or open the link from a Stationery Drop Watch email.",
  expired: "This preference link has expired or was already used. Request a new management link from the site.",
  origin: "That request didn't come from our site.",
  method: "Open the preference link from a Stationery Drop Watch email, or request a management link.",
  check: "The anti-spam check didn't pass. Please reload the page and try again. It needs JavaScript and a browser that can run Cloudflare Turnstile.",
  upstream: "We couldn't update that preference just now. Please try again in a few minutes.",
  saved: "Thanks. If this address is on our restock list, the email preference is updated.",
  sent: "If that address is subscribed, a management link is on its way. If it does not arrive, check spam, wait a few minutes, and request another link from this page. If it still doesn't arrive, email admin@stationerydropwatch.com.",
  rate: "Too many preference changes from this network. Please wait a few minutes and try again.",
  body: "That request could not be read. Please reload the page and try again.",
  large: "That request is too large. Please reload the page and try again.",
  unconfigured: "Email preference changes are unavailable just now. Please try again later. You can email admin@stationerydropwatch.com if you need help.",
  load: "We couldn't load your current alert choices just now. Please try again in a few minutes. Nothing was changed.",
  stale: "Your saved alerts changed or could not be confirmed, so nothing was changed.",
  item: "That item isn't one we currently monitor for individual alerts. Search the eligible list and pick a tracked product.",
  itemLimit: "You can watch up to 10 items at once. Uncheck extras, then save.",
  saveFailed: "We couldn't finish updating those preferences. Some changes may already have been applied.",
};

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const SECURITY = {
  "Content-Security-Policy": "default-src 'none'; script-src 'self' https://challenges.cloudflare.com; style-src 'unsafe-inline' https://challenges.cloudflare.com; img-src https://challenges.cloudflare.com data:; font-src 'self'; connect-src https://challenges.cloudflare.com; frame-src https://challenges.cloudflare.com; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
  "Strict-Transport-Security": "max-age=31536000; includeSubDomains; preload",
  "Referrer-Policy": "strict-origin",
};

function page(status, title, body) {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>${esc(title)} | Stationery Drop Watch</title>
<style>@font-face{font-family:"Newsreader";src:url(/assets/fonts/newsreader-var.woff2) format("woff2");font-weight:500 700;font-style:normal;font-display:swap}@font-face{font-family:"Liberation Sans";src:url(/assets/fonts/liberation-sans-regular.woff2) format("woff2");font-weight:400;font-style:normal;font-display:swap}@font-face{font-family:"Liberation Sans";src:url(/assets/fonts/liberation-sans-bold.woff2) format("woff2");font-weight:600 700;font-style:normal;font-display:swap}*,*::before,*::after{box-sizing:border-box}body{margin:0;background:#fbf6ec;color:#2d2a32;font:17px/1.55 "Liberation Sans",system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}main{max-width:640px;margin:8vh auto;padding:0 20px 3rem}h1{font-family:"Newsreader","Iowan Old Style","Palatino Linotype",Palatino,"Book Antiqua",Georgia,serif;font-weight:600;font-size:1.7rem;margin:0 0 .4em}a{color:#a8452e}.brand{font-size:1rem;margin-bottom:1.5rem}.btn{display:inline-block;margin-top:.8rem;padding:.55em 1.1em;background:#a8452e;color:#fff;border:0;border-radius:8px;text-decoration:none;font:600 1rem "Liberation Sans",system-ui,sans-serif;cursor:pointer}.btn-secondary{display:inline-block;margin-top:.8rem;padding:.5em 1em;background:#fff;color:#a8452e;border:1px solid #a8452e;border-radius:8px;text-decoration:none;font:600 1rem "Liberation Sans",system-ui,sans-serif;cursor:pointer}.back-link{display:inline-block;margin-top:1rem;padding:0;background:none;border:0;color:#a8452e;text-decoration:underline;text-underline-offset:2px;font:600 1rem "Liberation Sans",system-ui,sans-serif}form{margin:1rem 0 0}label{display:block;margin:.45rem 0}input[type=email],input[type=search]{width:100%;max-width:100%;padding:.45em .55em;font:inherit}fieldset{border:0;padding:0;margin:.8rem 0;min-width:0}fieldset[disabled]{opacity:.72}.cf-turnstile{margin:.8rem 0 0;width:100%;max-width:100%;min-width:min(100%,300px);overflow:visible}.cf-turnstile iframe{display:block;max-width:100%;border:0}.note{background:#fff;border:1px solid #e4d8c4;border-radius:8px;padding:.7rem .85rem;margin:.8rem 0}.muted{color:#5c5660}.add-list,.selected-list{max-height:16rem;overflow:auto;border:1px solid #e4d8c4;border-radius:8px;padding:.4rem .7rem;background:#fff}.search-actions{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}.search-actions .btn,.search-actions .btn-secondary{margin-top:.4rem}.prefs-summary{margin:1rem 0 .2rem;font-weight:600}.item-mode-note[hidden],.item-limit-note[hidden]{display:none}</style></head>
<body><main><p class="brand"><a href="/">Stationery Drop Watch</a></p>${body}<p><a class="back-link" href="${HOME}">Back to the site</a></p></main></body></html>`;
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

function itemLabel(id) {
  const label = CANONICAL_ITEM_LABELS && CANONICAL_ITEM_LABELS[id];
  return label ? String(label) : String(id);
}

function parseItems(values) {
  const seen = new Set();
  const items = [];
  for (const value of values) {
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

function bodyFromParsed(parsed) {
  if (parsed.kind === "json") {
    const j = parsed.json;
    const tags = Array.isArray(j.tags) ? j.tags : Array.isArray(j["tags[]"]) ? j["tags[]"] : [];
    const items = Array.isArray(j.items) ? j.items : Array.isArray(j["items[]"]) ? j["items[]"] : (j.items != null && j.items !== "" ? [j.items] : []);
    return {
      email: j.email || j.email_address,
      mode: j.mode || j.cadence,
      token: j.token || j.prefs_token,
      turnstile: j["cf-turnstile-response"],
      action: j.action,
      tags,
      items,
      loaded: j.loaded,
    };
  }
  const f = parsed.form;
  return {
    email: f.get("email") || f.get("email_address"),
    mode: f.get("mode") || f.get("cadence"),
    token: f.get("token") || f.get("prefs_token"),
    turnstile: f.get("cf-turnstile-response"),
    action: f.get("action"),
    tags: f.getAll("tags[]").concat(f.getAll("tags")),
    items: f.getAll("items[]").concat(f.getAll("items")).concat(f.get("item") ? [f.get("item")] : []),
    loaded: f.get("loaded"),
  };
}

async function verifyTurnstile(request, env, token) {
  if (!token) return { ok: false, status: 400 };
  const vf = new URLSearchParams({ secret: env.TURNSTILE_SECRET, response: String(token) });
  const ip = request.headers.get("cf-connecting-ip");
  if (ip) vf.set("remoteip", ip);
  let verdict;
  try { verdict = await boundedFetch(env, SITEVERIFY, { method: "POST", body: vf }, r => r.json()); } catch (_) { return { ok: false, status: 502 }; }
  if (!verdict || verdict.success !== true || verdict.hostname !== "stationerydropwatch.com") return { ok: false, status: 400 };
  return { ok: true };
}

function turnstileWidget() {
  return `<div class="cf-turnstile" data-sitekey="${TURNSTILE_SITEKEY}" data-appearance="interaction-only" data-theme="light" data-size="flexible"></div>
<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>`;
}

function requestForm() {
  return `<h1>Manage existing alerts</h1>
<p>Enter the email you used for restock alerts. If that address is subscribed, we will send a management link. Opening a link does not change anything until you confirm. If the message does not arrive, check spam and request another link. If it still doesn't arrive, email ${CONTACT_EMAIL}.</p>
<form method="POST" action="/api/email-prefs">
  <input type="hidden" name="action" value="request">
  <label>Email <input type="email" name="email" required autocomplete="email"></label>
  ${turnstileWidget()}
  <button class="btn" type="submit">Email me a management link</button>
</form>`;
}

function retryLoadPage(token) {
  return `<h1>Manage existing alerts</h1>
<p>${esc(MSG.load)}</p>
<p><a class="btn" href="/api/email-prefs?token=${esc(token)}">Try again</a></p>`;
}

function freshLinkPage(message) {
  return `<h1>Request a new management link</h1>
<p>${esc(message)}</p>
<p>This management link has already been used, so it cannot be retried. Request a new link, then review the current choices and save again.</p>
<p><a class="btn" href="/api/email-prefs">Request a new management link</a></p>`;
}

function managedTagFingerprint(tags) {
  return (Array.isArray(tags) ? tags : [])
    .filter((tag) => isManagedTag(tag))
    .map((tag) => String(tag.id || "") + ":" + String(tag.name || ""))
    .sort()
    .join("|");
}

async function loadedStateMac(secret, nonce, tags, supplied) {
  const data = new TextEncoder().encode(String(nonce || "") + "\n" + managedTagFingerprint(tags));
  const verify = supplied !== undefined;
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, [verify ? "verify" : "sign"]);
  if (verify) {
    if (!/^[A-Za-z0-9_-]{43}$/.test(supplied)) return false;
    const encoded = supplied.replace(/-/g, "+").replace(/_/g, "/") + "=";
    const binary = atob(encoded);
    if (btoa(binary) !== encoded) return false; // Reject noncanonical padding bits.
    return crypto.subtle.verify("HMAC", key, Uint8Array.from(binary, c => c.charCodeAt(0)), data);
  }
  const bytes = new Uint8Array(await crypto.subtle.sign("HMAC", key, data));
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function eligibleCatalog() {
  return [...CANONICAL_ITEMS].map((id) => ({ id, label: itemLabel(id) }))
    .sort((a, b) => a.label.localeCompare(b.label) || a.id.localeCompare(b.id));
}

function searchTokens(value) {
  return String(value || "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
}

function itemSearchHaystack(row) {
  return searchTokens(String(row.label || "") + " " + String(row.id || "")).join(" ");
}

function matchingEligible(query, held) {
  const q = String(query || "").trim().toLowerCase();
  const tokens = searchTokens(q);
  const heldSet = new Set(held);
  const rows = eligibleCatalog().filter((row) => !heldSet.has(row.id));
  const matched = !q
    ? rows
    : tokens.length
      ? rows.filter((row) => {
        const hay = itemSearchHaystack(row);
        return tokens.every((tok) => hay.includes(tok));
      })
      : [];
  return { q, total: matched.length, rows: matched.slice(0, ADD_MATCH_LIMIT) };
}

function catalogMarkup() {
  return `<ul id="eligible-catalog" hidden>${eligibleCatalog().map((row) =>
    `<li data-id="${esc(row.id)}" data-label="${esc(row.label)}"></li>`
  ).join("")}</ul>`;
}

function effectiveSummary(selection) {
  if (selection.items.length) {
    const names = selection.items.map((id) => itemLabel(id));
    return `${names.join(", ")} · Instant alerts`;
  }
  const names = selection.trackers.map((tid) => TRACKER_TAGS[tid]).filter(Boolean);
  const cadence = selection.cadence === "daily" ? "Daily roundup" : "Instant alerts";
  return `${names.length ? names.join(", ") : "No trackers picked"} · ${cadence}`;
}

function manageForm(token, selection, loaded, query) {
  const itemMode = selection.items.length > 0;
  const boxes = Object.entries(TRACKER_TAGS).map(([tid, name]) => {
    const checked = selection.trackers.includes(tid) && !itemMode ? " checked" : "";
    const disabled = itemMode ? " disabled" : "";
    return `<label><input type="checkbox" name="tags[]" value="${esc(tid)}"${checked}${disabled}> ${esc(name)}</label>`;
  }).join("");
  const heldEligible = [];
  const heldIneligible = [];
  for (const id of selection.items) {
    if (CANONICAL_ITEMS.has(id)) heldEligible.push(id);
    else heldIneligible.push(id);
  }
  const itemBoxes = heldEligible.map((id) =>
    `<label data-held-item="${esc(id)}"><input type="checkbox" name="items[]" value="${esc(id)}" checked> ${esc(itemLabel(id))}</label>`
  ).join("");
  const retired = heldIneligible.map((id) =>
    `<li><strong>${esc(itemLabel(id))}</strong> is no longer monitored for individual alerts. Saving this page removes that watch. You can add a currently tracked item below if you want a replacement.</li>`
  ).join("");
  const overLimit = selection.items.length > MAX_WATCH_ITEMS
    ? `<p class="note" role="status">This address currently watches ${esc(String(selection.items.length))} individual items. All of them are listed here so none are dropped silently. Uncheck items until 10 or fewer remain, then save.</p>`
    : "";
  const add = matchingEligible(query, heldEligible);
  const addBoxes = add.rows.map((row) =>
    `<label data-add-item="${esc(row.id)}" data-add-label="${esc(row.label)}"><input type="checkbox" name="items[]" value="${esc(row.id)}"> ${esc(row.label)}</label>`
  ).join("");
  const addNote = add.q
    ? (add.total ? `Showing ${add.rows.length} of ${add.total} matching eligible items.` : "No eligible items match that search.")
    : `Search by product name to add an eligible item. Showing ${add.rows.length} of ${add.total} items you can still add.`;
  const instantChecked = selection.cadence !== "daily" || itemMode ? " checked" : "";
  const dailyChecked = selection.cadence === "daily" && !itemMode ? " checked" : "";
  const dailyDisabled = itemMode ? " disabled" : "";
  const trackerNoteHidden = itemMode ? "" : " hidden";
  return `<h1>Manage existing alerts</h1>
<p>Review the trackers, watched items, and cadence for this confirmed address. Nothing changes until you press Save. Individual item watches use instant alerts. You can watch up to 10 items.</p>
${overLimit}
<form method="GET" action="/api/email-prefs" class="item-search" id="item-search">
  <input type="hidden" name="token" value="${esc(token)}">
  <label>Find an eligible item to add <input type="search" name="q" id="item-search-q" value="${esc(add.q)}" maxlength="80" autocomplete="off"></label>
  <div class="search-actions">
    <button class="btn-secondary" type="submit">Search items</button>
    <button class="btn-secondary" type="button" id="item-search-clear">Clear search</button>
  </div>
</form>
<form method="POST" action="/api/email-prefs" id="prefs-manage" data-max-items="${MAX_WATCH_ITEMS}">
  <input type="hidden" name="token" value="${esc(token)}">
  <input type="hidden" name="action" value="manage">
  <input type="hidden" name="loaded" value="${esc(loaded || "")}">
  <fieldset id="tracker-fieldset"${itemMode ? " disabled" : ""}><legend>Trackers</legend>${boxes}</fieldset>
  <p class="note item-mode-note" id="tracker-scope-note"${trackerNoteHidden}>While any watched item is selected, tracker checkboxes are paused. Saving watches only the selected items, with Instant alerts. Uncheck or remove every watched item to restore your previous tracker and cadence choices.</p>
  <fieldset><legend>Selected items</legend>
    <div class="selected-list" id="selected-item-list">${itemBoxes || `<p class="muted" id="selected-empty">No currently monitored individual items are selected.</p>`}</div>
    ${retired ? `<div class="note"><p>Some previously watched items are no longer monitored for individual alerts:</p><ul>${retired}</ul></div>` : ""}
    <p class="note item-limit-note" id="item-limit-note" hidden>You can watch up to 10 items at once. Uncheck extras, then save.</p>
  </fieldset>
  <fieldset><legend>Add eligible items</legend>
    <p class="muted" id="add-item-note">${esc(addNote)} Only currently monitored products can be added.</p>
    <div class="add-list" id="add-item-list">${addBoxes || `<p class="muted">No eligible items to show.</p>`}</div>
    ${catalogMarkup()}
    <div class="note" id="draft-import" hidden>
      <p>This browser has a saved draft watchlist. Review the items below, then add the ones you want. Nothing is saved until you press Save.</p>
      <div id="draft-import-list"></div>
    </div>
  </fieldset>
  <fieldset><legend>How often</legend>
    <label><input type="radio" name="mode" value="instant"${instantChecked}> Instant alerts</label>
    <label><input type="radio" name="mode" value="daily" id="prefs-cadence-daily"${dailyChecked}${dailyDisabled}> Daily roundup</label>
    <p class="note item-mode-note" id="item-cadence-note"${trackerNoteHidden}>Item alerts need Instant delivery, so they go out right away when those items restock. Your previous Daily or Instant choice returns when no watched items remain.</p>
  </fieldset>
  ${turnstileWidget()}
  <p class="prefs-summary" id="prefs-summary" aria-live="polite">${esc(effectiveSummary(selection))}</p>
  <button class="btn" type="submit">Save</button>
</form>
${PREFS_SCRIPT}`;
}

function logManageSend(reason, status) {
  const detail = { event: "manage_email_send_failed", reason: String(reason || "unavailable") };
  if (status != null && status !== "") detail.status = status;
  console.error(JSON.stringify(detail));
}

function cfEmailToken(env) {
  const token = env && env.CF_EMAIL_API_TOKEN;
  return typeof token === "string" && token.trim() ? token.trim() : "";
}

function cfAccountId(env) {
  const id = env && (env.CF_ACCOUNT_ID || env.CLOUDFLARE_ACCOUNT_ID);
  return typeof id === "string" && id.trim() ? id.trim() : "";
}

function manageEmailFrom(env) {
  const address = String((env && env.MANAGE_EMAIL_FROM) || "").trim().toLowerCase();
  if (!address || !EMAIL_RE.test(address)) return null;
  return { address, name: MANAGE_FROM_NAME };
}

function deliveryReady(env) {
  return !!(cfEmailToken(env) && cfAccountId(env) && manageEmailFrom(env));
}

function turnstileReady(env) {
  return typeof env.TURNSTILE_SECRET === "string" && !!env.TURNSTILE_SECRET.trim();
}

function requestFormReady(env) {
  return !!(deliveryReady(env) && prefsSecret(env) && prefsStore(env) && env.KIT_API_KEY
    && turnstileReady(env) && manageLimiter(env));
}

function listedRecipient(list, email) {
  const needle = String(email || "").trim().toLowerCase();
  return (Array.isArray(list) ? list : []).some((value) => String(value || "").trim().toLowerCase() === needle);
}

function manageEmailBodies(url) {
  const text = [
    "Hello,",
    "",
    "Here is your Stationery Drop Watch management link:",
    url,
    "",
    "This link expires in 1 day and works once. Opening it does not change anything until you confirm.",
    "",
    "If you didn't ask for this, you can ignore this email.",
    "",
    "Stationery Drop Watch",
    "https://stationerydropwatch.com/",
  ].join("\n");
  const html = `<p>Hello,</p>
<p>Here is your Stationery Drop Watch management link:</p>
<p><a href="${esc(url)}">${esc(url)}</a></p>
<p>This link expires in 1 day and works once. Opening it does not change anything until you confirm.</p>
<p>If you didn't ask for this, you can ignore this email.</p>
<p>Stationery Drop Watch<br><a href="https://stationerydropwatch.com/">https://stationerydropwatch.com/</a></p>`;
  return { text, html };
}

function randomFailSuffix() {
  const bytes = new Uint8Array(3);
  crypto.getRandomValues(bytes);
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function failReason(reason) {
  const value = String(reason || "");
  return MANAGE_FAIL_REASONS.has(value) ? value : "cf_email_unavailable";
}

async function recordManageFail(env, reason, status, code) {
  const store = prefsStore(env);
  if (!store) return;
  const at = new Date().toISOString();
  const key = `manage-fail:${at}:${randomFailSuffix()}`;
  const record = {
    reason: failReason(reason),
    status: status == null || status === "" ? null : status,
    at,
  };
  if (Number.isFinite(code)) record.code = code;
  try {
    await boundedCall(env, () => store.put(key, JSON.stringify(record), { expirationTtl: MANAGE_FAIL_TTL_SEC }));
  } catch (_) {
    console.error(JSON.stringify({ event: "manage_email_fail_record_failed" }));
  }
}

async function hmacEmail(secret, email) {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const bytes = new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(email)));
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function reserveManageRequest(env, email) {
  const limiter = manageLimiter(env);
  if (!limiter) throw new Error("Management link limiter unavailable");
  const key = await hmacEmail(prefsSecret(env), email);
  const stub = limiter.get(limiter.idFromName(key));
  const response = await boundedCall(env,
    () => stub.fetch("https://limiter.internal/reserve", { method: "POST" }),
    PREFS_TOKEN.DO_TIMEOUT_MS,
  );
  if (response.status === 429) return false;
  if (!limiterAcknowledged(response, "reserved")) throw new Error("Management link limiter unavailable");
  return true;
}

async function sendManageEmail(env, sub, url) {
  const token = cfEmailToken(env);
  const accountId = cfAccountId(env);
  const from = manageEmailFrom(env);
  if (!token || !accountId || !from) {
    logManageSend("missing_delivery_config");
    return { ok: false, reason: "missing_delivery_config", status: null };
  }
  const recipient = String(sub && sub.email_address || "").trim().toLowerCase();
  const bodies = manageEmailBodies(url);
  let response;
  let payload;
  try {
    payload = await boundedFetch(env,
      `https://api.cloudflare.com/client/v4/accounts/${encodeURIComponent(accountId)}/email/sending/send`,
      {
        method: "POST",
        headers: {
          authorization: `Bearer ${token}`,
          "content-type": "application/json",
        },
        body: JSON.stringify({
          to: recipient,
          from,
          subject: "Your Stationery Drop Watch management link",
          text: bodies.text,
          html: bodies.html,
        }),
      },
      r => { response = r; return r.json(); },
      CF_EMAIL_SEND_TIMEOUT_MS,
    );
  } catch (err) {
    const reason = response && err?.name !== "TimeoutError" ? "cf_email_rejected" : "cf_email_unavailable";
    const status = response ? response.status : null;
    logManageSend(reason, status);
    return { ok: false, reason, status };
  }
  const result = payload && payload.result && typeof payload.result === "object" ? payload.result : {};
  const errorCode = payload && Array.isArray(payload.errors) && payload.errors[0] && Number.isFinite(payload.errors[0].code)
    ? payload.errors[0].code
    : null;
  if (listedRecipient(result.permanent_bounces, recipient)) {
    logManageSend("cf_email_bounced", response.status);
    return { ok: false, reason: "cf_email_bounced", status: response.status, code: errorCode };
  }
  if (listedRecipient(result.suppressed_recipients, recipient) || errorCode === 10205) {
    logManageSend("cf_email_suppressed", response.status);
    return { ok: false, reason: "cf_email_suppressed", status: response.status, code: errorCode == null ? 10205 : errorCode };
  }
  const accepted = response.ok && payload && payload.success === true
    && (listedRecipient(result.delivered, recipient) || listedRecipient(result.queued, recipient));
  if (accepted) return { ok: true, reason: "", status: response.status, code: null };
  if (response.ok && payload && payload.success === true) {
    logManageSend("cf_email_unconfirmed", response.status);
    return { ok: false, reason: "cf_email_unconfirmed", status: response.status, code: errorCode };
  }
  logManageSend("cf_email_rejected", response.status);
  return { ok: false, reason: "cf_email_rejected", status: response.status, code: errorCode };
}

function legacyPrefsRedirect() {
  return new Response(null, {
    status: 303,
    headers: {
      location: "/api/email-prefs",
      "cache-control": "no-store",
      ...SECURITY,
    },
  });
}

function unavailablePage() {
  return page(503, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.unconfigured)}</p>`);
}

function manageConfirmed(tags, intent) {
  return managedTagsMatch(tags, intent);
}

// Show only public labels and explicit cadence tags to this verified user.
// A partial update can leave both cadences, or neither, so never infer one.
function choiceSummary(trackers, items, cadence) {
  const labels = trackers.map(id => TRACKER_TAGS[id]).filter(Boolean);
  for (const id of items) labels.push(CANONICAL_ITEMS.has(id) ? itemLabel(id) : "Previously tracked item");
  return esc([labels.join(", ") || "No tracker or item", cadence].join(" · "));
}

function saveFailedResponse(current, intent) {
  let details = "<p>We couldn't confirm which settings are active. Please check them with a fresh link.</p>";
  if (Array.isArray(current) && intent) {
    const actual = selectionFromTags(current);
    const modes = Object.entries(CADENCE_TAGS)
      .filter(([, id]) => current.some(tag => String(tag.id) === id)).map(([mode]) => mode);
    details = `<h2>Last settings we could verify</h2>
<p>Current tags — ${choiceSummary(actual.trackers, actual.items, modes.join(" and ") || "No cadence")}</p>
<p>Requested — ${choiceSummary(intent.items.length ? [] : intent.tags, intent.items, intent.cadence)}</p>
<p>Delivery may be incomplete. Use a fresh link to review your choices and finish saving.</p>`;
  }
  return page(502, "Preference not saved", freshLinkPage(MSG.saveFailed) + details);
}

async function saveLease(env, verified) {
  const limiter = manageLimiter(env);
  const key = await hmacEmail(prefsSecret(env), "save:" + verified.email.trim().toLowerCase());
  const stub = limiter.get(limiter.idFromName("save:" + key));
  const headers = {
    "X-SDW-Owner": crypto.randomUUID(),
    "X-SDW-Claim": await hmacEmail(prefsSecret(env), "claim:" + verified.nonce),
  };
  const call = method => boundedCall(env, () => stub.fetch("https://limiter.internal/save", { method, headers }), 2000);
  const response = await call("PUT");
  if (response.status === 409) {
    return { busy: true, duplicate: response.headers.get("X-SDW-Link-Result") === "duplicate" };
  }
  if (!limiterAcknowledged(response, "locked")) throw new Error("Save unavailable");
  return { release: () => call("DELETE") };
}

export async function onRequest(context) {
  const { request } = context;
  const env = requestBindings(context.env);
  if (request.method === "GET" || request.method === "HEAD") {
    const url = new URL(request.url);
    const token = url.searchParams.get("token") || "";
    if ((url.searchParams.get("email") || url.searchParams.get("mode")) && !token) {
      return legacyPrefsRedirect();
    }
    if (url.searchParams.get("email") || url.searchParams.get("mode")) {
      return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.missing)}</p>`);
    }
    if (token ? (!turnstileReady(env) || !manageLimiter(env)) : !requestFormReady(env)) {
      if (!manageLimiter(env)) {
        await recordManageFail(env, token ? "consume_unavailable" : "limiter_unavailable", null);
      }
      const res = unavailablePage();
      if (request.method === "HEAD") return new Response(null, { status: res.status, headers: res.headers });
      return res;
    }
    if (!token) {
      const res = page(200, "Manage existing alerts", requestForm());
      if (request.method === "HEAD") return new Response(null, { status: res.status, headers: res.headers });
      return res;
    }
    if (!prefsSecret(env) || !prefsStore(env)) return page(503, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.unconfigured)}</p>`);
    const verified = await verifyPrefsToken(env, token);
    if (!verified.ok) {
      if (verified.reason === "unconfigured" || verified.reason === "unavailable") {
        return page(503, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.unconfigured)}</p>`);
      }
      const msg = verified.reason === "expired" ? MSG.expired : MSG.missing;
      return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(msg)}</p>`);
    }
    const nonceState = await nonceConsumed(env, verified.nonce);
    if (nonceState.reason === "unconfigured" || nonceState.reason === "unavailable") {
      await recordManageFail(env, "consume_unavailable", null);
      return page(503, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.unconfigured)}</p>`);
    }
    if (nonceState.consumed) {
      return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.expired)}</p>`);
    }
    if (!env.KIT_API_KEY) {
      return page(503, "Manage existing alerts", retryLoadPage(token));
    }
    let selection = { trackers: [], items: [], cadence: "instant" };
    let loaded = "";
    try {
      const found = await findSubscriberByEmail(env, verified.email);
      if (found.error) {
        return page(503, "Manage existing alerts", retryLoadPage(token));
      }
      if (found.sub && found.sub.state === "active" && found.sub.id) {
        const tags = await listSubscriberTags(env, found.sub.id);
        if (!tags) {
          return page(503, "Manage existing alerts", retryLoadPage(token));
        }
        selection = selectionFromTags(tags);
        loaded = await loadedStateMac(prefsSecret(env), verified.nonce, tags);
      } else {
        loaded = await loadedStateMac(prefsSecret(env), verified.nonce, []);
      }
    } catch (_) {
      return page(503, "Manage existing alerts", retryLoadPage(token));
    }
    const body = manageForm(token, selection, loaded, url.searchParams.get("q") || "");
    const res = page(200, "Manage existing alerts", body);
    if (request.method === "HEAD") return new Response(null, { status: res.status, headers: res.headers });
    return res;
  }
  if (request.method !== "POST") return page(405, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.method)}</p>`);

  if (!sameOrigin(request)) return page(403, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.origin)}</p>`);

  const limit = await tooManyRequests(request, "email-prefs", env);
  if (limit === null) return unavailablePage();
  if (limit) {
    const limited = page(429, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.rate)}</p>`);
    const headers = new Headers(limited.headers);
    headers.set("retry-after", String(RATE_LIMIT.WINDOW_SEC));
    return new Response(limited.body, { status: 429, headers });
  }

  const parsed = await parseLimitedBody(request, MAX_BODY_BYTES);
  if (parsed.error === 413) return page(413, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.large)}</p>`);
  if (parsed.error) return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.body)}</p>`);
  const body = bodyFromParsed(parsed);

  if (!prefsSecret(env) || !prefsStore(env)) return page(503, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.unconfigured)}</p>`);
  if (!turnstileReady(env)) return unavailablePage();
  if (!env.KIT_API_KEY) return page(503, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.upstream)}</p>`);

  const checked = await verifyTurnstile(request, env, body.turnstile);
  if (!checked.ok) {
    const msg = checked.status === 502 ? MSG.upstream : MSG.check;
    return page(checked.status, "Email preference", `<h1>Email preference</h1><p>${esc(msg)}</p>`);
  }

  const action = String(body.action || "").trim().toLowerCase();
  if (action === "request") {
    const email = parseEmail(body.email);
    if (!email) return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.missing)}</p>`);
    if (!requestFormReady(env)) {
      console.error(JSON.stringify({ event: "manage_email_unconfigured" }));
      await recordManageFail(env, manageLimiter(env) ? "missing_delivery_config" : "limiter_unavailable", null);
      return unavailablePage();
    }
    try {
      if (!await reserveManageRequest(env, email)) {
        return page(200, "Check your email", `<h1>Check your email</h1><p>${esc(MSG.sent)}</p>`);
      }
    } catch (_) {
      console.error(JSON.stringify({ event: "manage_limiter_unavailable" }));
      await recordManageFail(env, "limiter_unavailable", null);
      return unavailablePage();
    }
    try {
      const found = await findSubscriberByEmail(env, email);
      if (found.error) {
        logManageSend("lookup_failed");
        await recordManageFail(env, "lookup_failed", null);
        return page(200, "Check your email", `<h1>Check your email</h1><p>${esc(MSG.sent)}</p>`);
      }
      const sub = found.sub;
      if (sub && sub.state === "active" && sub.id) {
        let minted = "";
        let storeFailed = false;
        try {
          minted = await mintPrefsToken(env, { email, purpose: "manage" });
        } catch (_) {
          storeFailed = true;
          logManageSend("token_store_failed");
          await recordManageFail(env, "token_store_failed", null);
        }
        if (minted) {
          const sent = await sendManageEmail(env, sub, manageUrl(minted));
          if (!sent.ok) await recordManageFail(env, sent.reason, sent.status, sent.code);
        } else if (!storeFailed) {
          logManageSend("token_unconfigured");
          await recordManageFail(env, "token_unconfigured", null);
        }
      }
    } catch (_) {
      logManageSend("request_exception");
      await recordManageFail(env, "request_exception", null);
      return page(200, "Check your email", `<h1>Check your email</h1><p>${esc(MSG.sent)}</p>`);
    }
    return page(200, "Check your email", `<h1>Check your email</h1><p>${esc(MSG.sent)}</p>`);
  }

  if (action === "manage" && !manageLimiter(env)) {
    await recordManageFail(env, "consume_unavailable", null);
    return unavailablePage();
  }
  const verified = await verifyPrefsToken(env, body.token);
  if (!verified.ok) {
    if (verified.reason === "unconfigured" || verified.reason === "unavailable") {
      return page(503, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.unconfigured)}</p>`);
    }
    const msg = verified.reason === "expired" ? MSG.expired : MSG.missing;
    return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(msg)}</p>`);
  }

  if (action !== "manage" || verified.purpose !== "manage") {
    return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.missing)}</p>`);
  }
  const parsedItems = parseItems(body.items || []);
  if (parsedItems.error === "invalid") return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.item)}</p>`);
  if (parsedItems.error === "limit") return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.itemLimit)}</p>`);
  const tags = [...new Set((body.tags || []).map(String).filter((t) => Object.hasOwn(TRACKER_TAGS, t)))];
  const items = parsedItems.items;
  if (!items.length && !tags.length) return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.missing)}</p>`);
  const cadence = items.length ? "instant" : (parseMode(body.mode) || "instant");
  if (!String(body.loaded || "").trim()) {
    return page(409, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.stale)}</p>`);
  }
  try {
    const preview = await findSubscriberByEmail(env, verified.email);
    if (preview.error) return page(502, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.upstream)}</p>`);
    if (preview.sub && preview.sub.state === "active" && preview.sub.id) {
      const current = await listSubscriberTags(env, preview.sub.id);
      if (!current) return page(502, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.upstream)}</p>`);
      if (!await loadedStateMac(prefsSecret(env), verified.nonce, current, String(body.loaded || ""))) {
        return page(409, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.stale)}</p>`);
      }
    }
  } catch (_) {
    return page(502, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.upstream)}</p>`);
  }

  let lease;
  try {
    lease = await saveLease(env, verified);
  } catch {
    await recordManageFail(env, "consume_unavailable", null);
    return unavailablePage();
  }
  if (lease.duplicate) {
    // A lost lock response can leave the link untouched. Only the one-use
    // marker can distinguish that case from a completed claim.
    const state = await nonceConsumed(env, verified.nonce);
    if (state.reason) return unavailablePage();
    if (state.consumed) return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.expired)}</p>`);
  }
  if (lease.busy) return page(409, "Save in progress",
    "<h1>Another save is in progress</h1><p>Wait a minute, then reopen your link and review the latest choices. This request changed nothing.</p>");
  let uncertain = false;
  try {
    return await saveChoices();
  } finally {
    // A timed-out write may still finish remotely. Let the lease expire in that case.
    if (!uncertain) {
      try { await lease.release(); } catch { console.warn("Preference lock release delayed"); }
    }
  }

  async function saveChoices() {
    if (timeLeft(env) <= 0) return unavailablePage();
    const consumed = await consumeNonce(env, verified.nonce, verified.exp, body.token);
    if (!consumed.ok) {
      uncertain = consumed.uncertain === true;
      if (consumed.reason === "unconfigured" || consumed.reason === "unavailable") {
        await recordManageFail(env, "consume_unavailable", null);
        if (uncertain) return page(503, "Preference not saved", freshLinkPage(MSG.saveFailed));
        return page(503, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.unconfigured)}</p>`);
      }
      return page(400, "Email preference", `<h1>Email preference</h1><p>${esc(MSG.expired)}</p>`);
    }

    let receipt = "";
    let subscriber;
    const intent = { tags, items, cadence };
    async function recover() {
      // Never blindly repeat or undo a write. A fresh authorized submission
      // re-reads the new state and applies only the remaining differences.
      let current = null;
      if (subscriber) {
        try { current = await listSubscriberTags(env, subscriber); } catch { /* unknown */ }
      }
      return saveFailedResponse(current, intent);
    }
    try {
      const found = await findSubscriberByEmail(env, verified.email);
      if (found.error) return saveFailedResponse();
      const sub = found.sub;
      if (sub && sub.state === "active" && sub.id) {
        const current = await listSubscriberTags(env, sub.id);
        if (!current) return saveFailedResponse();
        if (!await loadedStateMac(prefsSecret(env), verified.nonce, current, String(body.loaded || ""))) {
          return page(409, "Preference not saved", freshLinkPage(MSG.stale));
        }
        subscriber = sub.id;
        const reconciled = await reconcileManagedTags(env, sub.id, intent);
        if (!reconcileSucceeded(reconciled)) {
          console.error(JSON.stringify({
            event: "prefs_save_failed",
            reason: (reconciled && reconciled.reason) || "kit",
            partial: !!(reconciled && reconciled.partial),
          }));
          return recover();
        }
        const confirmed = await listSubscriberTags(env, sub.id);
        if (!manageConfirmed(confirmed, { tags, items, cadence })) {
          console.error(JSON.stringify({ event: "prefs_save_failed", reason: "unconfirmed" }));
          return saveFailedResponse(confirmed, intent);
        }
        // Only a verified save with a matching read-back can retire local draft items.
        if (items.length) {
          receipt = `<p id="confirmed-watch-items" data-items="${esc(JSON.stringify(items))}" hidden></p>
  ${PREFS_SCRIPT}`;
        }
      }
    } catch (_) {
      uncertain = !!subscriber;
      console.error(JSON.stringify({ event: "prefs_save_failed", reason: "exception" }));
      return recover();
    }
    return page(200, "Preference saved", `<h1>Preference saved</h1><p>${esc(MSG.saved)}</p>${receipt}`);
  }
}
