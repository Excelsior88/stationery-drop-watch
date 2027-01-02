// Offline only. The asset binding and the normal Pages continuation are fixtures.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { onRequest } from "../site/functions/_middleware.js";

const origin = "https://stationerydropwatch.com";
const page = readFileSync("site/404.html", "utf8");
const headers = readFileSync("cloudflare/_headers", "utf8");
const policy = headers.match(/^  Content-Security-Policy: (.+)$/m)[1];
const trackers = [
  "hobonichi-restock-tracker", "dot-grid-journal-restock-tracker", "everyday-notebooks",
  "field-notes-restock-tracker", "tomoe-river-planners", "limited-edition-fountain-pen-ink",
];
for (const slug of trackers) {
  assert.ok(readFileSync(`site/${slug}/index.html`, "utf8").includes(`rel="canonical" href="${origin}/${slug}/"`));
}

async function check(path, status, method, asset) {
  const calls = [];
  const response = await onRequest({
    request: new Request(origin + path + "?token=fixture", { method, headers: { cookie: "fixture=1" } }),
    env: { ASSETS: { fetch: async request => {
      calls.push([request.url, request.method, request.redirect, request.headers.get("cookie")]);
      return asset(calls.length);
    } } },
    next: () => assert.fail("error route bypassed"),
  });
  assert.equal(response.status, status);
  const h = response.headers;
  assert.equal(h.get("content-type"), "text/html; charset=utf-8");
  assert.equal(h.get("x-robots-tag"), "noindex");
  assert.equal(h.get("content-security-policy"), policy);
  assert.match(h.get("strict-transport-security"), /includeSubDomains; preload/);
  assert.equal(h.get("referrer-policy"), "no-referrer");
  assert.equal(h.get("cache-control"), "no-store");
  for (const key of ["location", "set-cookie", "access-control-allow-origin"]) assert.equal(h.get(key), null);
  if (method === "HEAD") {
    assert.equal(response.body, null);
    assert.deepEqual(calls, []);
    return;
  }
  assert.deepEqual(calls[0], [origin + "/404.html", "GET", "manual", null]);
  assert.ok(calls.length <= 2);
  if (calls[1]) assert.deepEqual(calls[1], [origin + "/404", "GET", "manual", null]);
  const body = await response.text();
  for (const slug of trackers) assert.ok(body.includes(`href="/${slug}/"`), slug);
  assert.ok(!body.includes("fixture"));
  return body;
}

const html = () => new Response(page, { headers: {
  "content-type": "text/html", "access-control-allow-origin": "*", "set-cookie": "fixture=1",
} });
for (const [path, status] of [["/404.html", 404], ["/travelers-notebook-regular-size/index.html", 410]]) {
  await check(path, status, "HEAD", html);
  assert.equal(await check(path, status, "GET", html), page);
  assert.equal(await check(path, status, "GET", n => n === 1 ? Response.redirect(origin + "/404", 308) : html()), page);
  await check(path, status, "GET", () => Response.redirect("https://example.invalid/fixture", 302));
  await check(path, status, "GET", () => new Response("fixture", { status: 503 }));
  await check(path, status, "GET", () => new Response("", { headers: { "content-type": "text/html" } }));
  await check(path, status, "GET", () => new Response("<h1>Not found</h1>", {
    status: 404, headers: { "content-type": "text/html; charset=utf-8" },
  }));
  await check(path, status, "GET", () => new Response("fixture", { headers: { "content-type": "text/plain" } }));
  await check(path, status, "GET", () => { throw new Error("fixture"); });
}

// All other assets, trackers and API routes keep their original Pages response.
for (const path of ["/", "/hobonichi-restock-tracker/", "/api/email-prefs", "/data/stock.json"]) {
  const ordinary = new Response("normal page");
  assert.equal(await onRequest({ request: new Request(origin + path), next: () => ordinary }), ordinary);
}

// The downstream Pages 404 does not pass through the explicit /404 route.
for (const method of ["GET", "HEAD"]) {
  let calls = 0;
  const response = await onRequest({
    request: new Request(origin + "/missing/page/?q=test", { method }),
    next: () => {
      calls++;
      return new Response(method === "HEAD" ? null : page, { status: 404, headers: {
        "content-type": "text/html; charset=utf-8", "cache-control": "public",
        "referrer-policy": "strict-origin-when-cross-origin", "content-language": "en"
      } });
    }
  });
  assert.equal(calls, 1);
  assert.equal(response.status, 404);
  assert.equal(response.headers.get("x-robots-tag"), "noindex");
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(response.headers.get("referrer-policy"), "no-referrer");
  assert.equal(response.headers.get("content-security-policy"), policy);
  assert.equal(response.headers.get("content-language"), "en");
  assert.equal(await response.text(), method === "HEAD" ? "" : page);
}
for (const [path, method, type, status] of [
  ["/api/missing", "GET", "text/html", 404], ["/any", "POST", "text/html", 404],
  ["/missing", "GET", "application/json", 404], ["/asset", "GET", "text/plain", 404],
  ["/old", "GET", "text/html", 301], ["/down", "GET", "text/html", 503],
]) {
  const res = new Response("unchanged", { status, headers: { "content-type": type } });
  assert.equal(await onRequest({ request: new Request(origin + path, { method }), next: () => res }), res);
}
