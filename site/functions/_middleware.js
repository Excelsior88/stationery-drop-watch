// Cloudflare Pages serves 404.html with HTTP 404 for unknown paths, and also
// serves that same file at /404 (and redirects /404.html there) with HTTP 200.
// Pages _redirects cannot set a 404 or 410 status. This middleware makes those URLs a real 404,
// and answers the retired Traveler's Company and MIDORI pages with 410 Gone.
const NOT_FOUND = new Set(["/404", "/404/", "/404.html"]);
// Keep in sync with GONE_PATHS in scripts/build_site.py (tests/test_gone_pages.py checks this list).
const GONE = [
  "travelers-company-limited-edition/regular-black",
  "travelers-company-limited-edition/regular-blue",
  "travelers-company-limited-edition/regular-brown",
  "travelers-company-limited-edition/regular-camel",
  "travelers-company-limited-edition/regular-olive",
  "travelers-company-limited-edition/road-trip-brown",
  "travelers-company-limited-edition/card-size-20th-anniversary-black",
  "midori-md-limited-edition/md-diary-2027-a5",
  "midori-md-limited-edition/md-diary-1-day-1-page-2027-a5",
  "travelers-notebook-regular-size",
  "travelers-notebook-regular-vs-passport-vs-card-size",
];
const GONE_PATHS = new Set(GONE.flatMap(p => ["/" + p, "/" + p + "/", "/" + p + "/index.html"]));

// NIP-05 (Nostr handle stationerydropwatch@stationerydropwatch.com; owner t2320u, Nov 30, 2026).
// Served here, not as a static file: the Pages artifact drops dot-folders, and the "/*" rule in cloudflare/_headers
// detaches Access-Control-Allow-Origin, which Nostr clients need to read this file from the browser.
// Functions never receive _headers, so this response sets CORS and the site security headers itself.
// The key is the account's public key (hex form of npub1mwksj2uvfrt5rgc9z9cl9rpwu4azzvvy07es2jnsrwg0lcpask3q9x8ahv).
const NOSTR_PATH = "/.well-known/nostr.json";
const SECURITY_TXT = "/.well-known/security.txt";
const NOSTR_NAMES = { stationerydropwatch: "dbad092b8c48d741a3051171f28c2ee57a2131847fb3054a701b90ffe03d85a2" };

// Same security headers as the /* block in cloudflare/_headers. Functions never receive _headers.
// security.txt is also wrapped here so a response that comes through this middleware still carries them.
// nostr.json keeps Access-Control-Allow-Origin: * (NIP-05 clients read it from the browser).
const SECURITY_HEADERS = {
  "strict-transport-security": "max-age=31536000; includeSubDomains; preload",
  "x-frame-options": "SAMEORIGIN",
  "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=()",
  "content-security-policy": "default-src 'self'; script-src 'self' https://challenges.cloudflare.com https://static.cloudflareinsights.com 'unsafe-hashes' 'sha256-GZIcz60Uwd6wT3vaYke/atSr53TehbYAPepOa3d03Vw='; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self'; font-src 'self'; connect-src 'self'; frame-src https://challenges.cloudflare.com; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'",
};

function withSecurityHeaders(response, extra) {
  const headers = new Headers(response.headers);
  for (const [key, value] of Object.entries(SECURITY_HEADERS)) headers.set(key, value);
  if (extra) for (const [key, value] of Object.entries(extra)) headers.set(key, value);
  return new Response(response.body, { status: response.status, statusText: response.statusText, headers });
}

function nostrJson(request) {
  const headers = {
    "content-type": "application/json; charset=utf-8",
    "access-control-allow-origin": "*",
    "cache-control": "public, max-age=3600",
    ...SECURITY_HEADERS,
  };
  if (request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: { ...headers, "access-control-allow-methods": "GET, HEAD, OPTIONS" } });
  }
  const body = request.method === "HEAD" ? null : JSON.stringify({ names: NOSTR_NAMES });
  return new Response(body, { status: 200, headers });
}

// Keep the six tracker links available even if the Pages error document is unavailable.
const TRACKERS = [
  ["/hobonichi-restock-tracker/", "Hobonichi"],
  ["/dot-grid-journal-restock-tracker/", "Dot grid journals"],
  ["/everyday-notebooks/", "Everyday notebooks"],
  ["/field-notes-restock-tracker/", "Field Notes"],
  ["/tomoe-river-planners/", "Tomoe River planners"],
  ["/limited-edition-fountain-pen-ink/", "Limited inks"],
];
const FALLBACK = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Page unavailable · Stationery Drop Watch</title></head>
<body><main><h1>This page is unavailable</h1><p>Choose a restock tracker or <a href="/">go home</a>.</p>
<ul>${TRACKERS.map(([url, name]) => `<li><a href="${url}">${name}</a></li>`).join("")}</ul></main></body></html>`;

async function errorDocument(context) {
  const assetUrl = new URL(context.request.url);
  assetUrl.pathname = "/404.html";
  assetUrl.search = "";
  assetUrl.hash = "";
  const load = () => context.env.ASSETS.fetch(new Request(assetUrl, { redirect: "manual" }));
  try {
    let asset = await load();
    // Pages may canonicalize /404.html to /404. Only try this fixed asset once,
    // without forwarding a query, cookies or a Location supplied by the asset.
    if ([301, 302, 303, 307, 308].includes(asset.status)) {
      assetUrl.pathname = "/404";
      asset = await load();
    }
    if (![200, 404].includes(asset.status) || !/^text\/html(?:;|$)/i.test(asset.headers.get("content-type"))) {
      return FALLBACK;
    }
    // An edge-generated 404 can also be HTML but omit all useful navigation.
    const html = await asset.text();
    return TRACKERS.every(([url]) => html.includes(`href="${url}"`)) ? html : FALLBACK;
  } catch {
    return FALLBACK;
  }
}

const ERROR_HEADERS = {
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
  "cache-control": "no-store",
  "x-robots-tag": "noindex",
};

async function notFoundPage(context, status) {
  const headers = {
    ...SECURITY_HEADERS,
    ...ERROR_HEADERS,
    "content-type": "text/html; charset=utf-8",
  };
  const body = context.request.method === "HEAD" ? null : await errorDocument(context);
  return new Response(body, { status, headers });
}

export async function onRequest(context) {
  const url = new URL(context.request.url);
  if (url.pathname === NOSTR_PATH) return nostrJson(context.request);
  if (url.pathname === SECURITY_TXT) return withSecurityHeaders(await context.next());
  if (NOT_FOUND.has(url.pathname)) return notFoundPage(context, 404);
  if (GONE_PATHS.has(url.pathname)) return notFoundPage(context, 410);
  const response = await context.next();
  // Pages can serve its own 404 at an arbitrary address. Keep its body and
  // status, and leave API responses, redirects and non-HTML assets alone.
  if (response.status !== 404 || !["GET", "HEAD"].includes(context.request.method)
      || /^\/api(?:\/|$)/.test(url.pathname)
      || !/^text\/html\s*(?:;|$)/i.test(response.headers.get("content-type") || "")) {
    return response;
  }
  return withSecurityHeaders(response, ERROR_HEADERS);
}
