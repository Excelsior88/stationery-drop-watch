// Browser checks for /api/email-prefs client search, cadence sync, and draft import.
import assert from "node:assert/strict";
import { memoryManageLimiter } from "./memory_manage_limiter.mjs";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { existsSync } from "node:fs";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { pathToFileURL } from "node:url";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const fn = await import(pathToFileURL(path.join(ROOT, "site/functions/api/email-prefs.js")).href);
const tokens = await import(pathToFileURL(path.join(ROOT, "site/functions/_prefs-token.js")).href);
const { memoryPrefsKv, assertNoEmailInUrl } = await import(pathToFileURL(path.join(ROOT, "tests/memory_prefs_kv.mjs")).href);
const clientJs = await readFile(path.join(ROOT, "site/assets/email-prefs.js"));

const env = {
  KIT_API_KEY: "k",
  TURNSTILE_SECRET: "s",
  PREFS_TOKEN_SECRET: "prefs-test-secret",
  CF_EMAIL_API_TOKEN: "cf-email-token",
  CF_ACCOUNT_ID: "acct-test",
  MANAGE_EMAIL_FROM: "admin@stationerydropwatch.com",
  MANAGE_LINK_LIMITER: memoryManageLimiter(),
  PREFS_TOKENS: memoryPrefsKv(),
};
let subscriberTags = [
  { id: 26280763, name: "hobonichi" },
  { id: 27596334, name: "daily-roundup" },
];

const realFetch = globalThis.fetch.bind(globalThis);
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });
  if (url.includes("siteverify")) return json({ success: true, hostname: "stationerydropwatch.com" });
  if (url.includes("/email/sending/send")) {
    return json({
      success: true,
      result: { delivered: ["a@b.co"], queued: [], permanent_bounces: [], suppressed_recipients: [] },
    });
  }
  if (url.includes("/v4/subscribers?")) return json({ subscribers: [{ id: 7, state: "active", email_address: "a@b.co" }] });
  if (init.method === "GET" && /\/v4\/subscribers\/7\/tags/.test(url)) {
    return json({ tags: subscriberTags, pagination: { has_next_page: false, per_page: 1000 } });
  }
  try {
    const host = new URL(url).hostname;
    if (host === "api.kit.com" || host === "challenges.cloudflare.com") return json({}, 404);
  } catch (_) {}
  return realFetch(url, init);
};

const token = await tokens.mintPrefsToken(env, { email: "a@b.co", purpose: "manage" });
assertNoEmailInUrl(assert, token, "a@b.co");
assertNoEmailInUrl(assert, tokens.manageUrl(token), "a@b.co");
const manageRes = await fn.onRequest({
  env,
  request: new Request("https://stationerydropwatch.com/api/email-prefs?token=" + encodeURIComponent(token)),
});
assert.equal(manageRes.status, 200);
const manageHtml = await manageRes.text();
const prefsScript = manageHtml.match(/<script src="(\/assets\/email-prefs\.js\?v=[a-f0-9]+)"/)?.[1];
assert.ok(prefsScript, "the management page must load a versioned preferences script");
const publicRes = await fn.onRequest({ env, request: new Request("https://stationerydropwatch.com/api/email-prefs") });
const publicHtml = await publicRes.text();

const server = createServer(async (req, res) => {
  const url = new URL(req.url, "http://127.0.0.1");
  if (url.pathname === "/assets/email-prefs.js") {
    res.writeHead(200, { "content-type": "text/javascript; charset=utf-8" });
    // Simulate the previous cached script which cannot process a confirmed save.
    res.end(req.url === prefsScript ? clientJs : "/* previous client */");
    return;
  }
  if (url.pathname === "/public") {
    res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
    res.end(publicHtml);
    return;
  }
  if (url.pathname === "/saved") {
    res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
    res.end(`<p id="confirmed-watch-items" data-items='["original-a6-en"]' hidden></p>
      <script src="${prefsScript}" defer></script>`);
    return;
  }
  res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
  res.end(manageHtml);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const port = server.address().port;
const origin = `http://127.0.0.1:${port}`;

function chromeBinary() {
  const candidates = [
    process.env.CHROME_PATH,
    "/usr/bin/google-chrome-stable",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium-browser",
    "/usr/bin/chromium",
  ].filter(Boolean);
  const found = candidates.find((candidate) => existsSync(candidate));
  if (!found) throw new Error("Chrome is required for email-prefs client tests");
  return found;
}

async function freePort() {
  const probe = createServer();
  await new Promise((resolve) => probe.listen(0, "127.0.0.1", resolve));
  const chosen = probe.address().port;
  await new Promise((resolve) => probe.close(resolve));
  return chosen;
}

const chromePath = chromeBinary();
let debugPort = await freePort();
let profileDir = await mkdtemp(path.join(tmpdir(), "sdw-prefs-chrome-"));
let chrome = spawn(chromePath, [
  "--headless=new",
  "--disable-gpu",
  "--no-sandbox",
  "--disable-dev-shm-usage",
  "--remote-debugging-address=127.0.0.1",
  `--user-data-dir=${profileDir}`,
  `--remote-debugging-port=${debugPort}`,
  "about:blank",
], { stdio: "ignore" });

async function waitFor(fn, timeout = 8000) {
  const start = Date.now();
  let last;
  while (Date.now() - start < timeout) {
    try { return await fn(); } catch (err) { last = err; }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw last || new Error("timeout");
}

async function chromeVersion() {
  return waitFor(async () => {
    if (chrome.exitCode != null) throw new Error("chrome exited before DevTools was ready");
    const res = await fetch(`http://127.0.0.1:${debugPort}/json/version`);
    if (!res.ok) throw new Error("chrome not ready");
    return res.json();
  }, 20000);
}

let ws;
try {
let version;
try {
  version = await chromeVersion();
} catch (_) {
  try { chrome.kill("SIGKILL"); } catch (_) {}
  await new Promise((r) => setTimeout(r, 300));
  debugPort = await freePort();
  profileDir = await mkdtemp(path.join(tmpdir(), "sdw-prefs-chrome-"));
  chrome = spawn(chromePath, [
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--remote-debugging-address=127.0.0.1",
    `--user-data-dir=${profileDir}`,
    `--remote-debugging-port=${debugPort}`,
    "about:blank",
  ], { stdio: "ignore" });
  version = await chromeVersion();
}

ws = new WebSocket(version.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  ws.addEventListener("open", resolve);
  ws.addEventListener("error", reject);
});

let nextId = 0;
const pending = new Map();
ws.addEventListener("message", (event) => {
  const msg = JSON.parse(event.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    if (msg.error) reject(new Error(msg.error.message));
    else resolve(msg.result);
  }
});

function send(method, params = {}, sessionId) {
  const id = ++nextId;
  ws.send(JSON.stringify({ id, method, params, sessionId }));
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
}

const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
await send("Page.enable", {}, sessionId);
await send("Runtime.enable", {}, sessionId);
await send("Network.enable", {}, sessionId);
await send("Network.setBlockedURLs", { urls: ["https://*"] }, sessionId);

async function goto(url) {
  await send("Page.navigate", { url }, sessionId);
  await waitFor(async () => {
    const ready = await evaluate("document.readyState");
    if (ready !== "complete") throw new Error("loading");
    return true;
  });
}

async function evaluate(expression) {
  const result = await send("Runtime.evaluate", { expression: String(expression), returnByValue: true, awaitPromise: true }, sessionId);
  if (result.exceptionDetails) {
    const detail = result.exceptionDetails.exception && result.exceptionDetails.exception.description;
    throw new Error(detail || result.exceptionDetails.text || "evaluate failed");
  }
  return result.result.value;
}

async function overflowAt(width, height, pathName) {
  await send("Emulation.setDeviceMetricsOverride", {
    width, height, deviceScaleFactor: 1, mobile: width < 800,
  }, sessionId);
  await goto(origin + pathName);
  return evaluate(`({
    overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
    save: !!document.querySelector('button.btn[type="submit"]'),
    back: !!document.querySelector('a.back-link'),
    turnstile: !!document.querySelector('.cf-turnstile[data-size="flexible"]')
  })`);
}

  await send("Emulation.setDeviceMetricsOverride", {
    width: 1280, height: 800, deviceScaleFactor: 1, mobile: false,
  }, sessionId);
  await goto(origin + "/manage");
  await evaluate(`localStorage.setItem("sdw-draft-watchlist", JSON.stringify([
    { id: "original-a6-en", label: "Original A6 book (English)" }
  ]))`);
  await goto(origin + "/manage");

  const initial = await evaluate(`({
    href: location.href,
    daily: document.getElementById("prefs-cadence-daily").checked,
    hobonichi: document.querySelector('input[name="tags[]"][value="26280763"]').checked,
    summary: document.getElementById("prefs-summary").textContent,
    draft: !document.getElementById("draft-import").hidden
  })`);
  assert.equal(initial.daily, true);
  assert.equal(initial.hobonichi, true);
  assert.match(initial.summary, /Hobonichi/);
  assert.match(initial.summary, /Daily roundup/);
  assert.equal(initial.draft, true);
  assert.doesNotMatch(initial.href, /[?&]q=/);
  assert.doesNotMatch(initial.href, /items/);

  await evaluate(`(() => {
    document.getElementById("item-search-q").value = "midnight blue";
    document.getElementById("item-search").dispatchEvent(new Event("submit", { cancelable: true }));
  })()`);
  const firstSearch = await evaluate(`({
    href: location.href,
    ids: [...document.querySelectorAll("#add-item-list [data-add-item]")].map((el) => el.getAttribute("data-add-item")),
    daily: document.getElementById("prefs-cadence-daily").checked
  })`);
  assert.ok(firstSearch.ids.includes("weeks-midnight-blue"));
  assert.equal(firstSearch.daily, true);
  assert.doesNotMatch(firstSearch.href, /midnight/);

  await evaluate(`(() => {
    const box = document.querySelector('#add-item-list input[value="weeks-midnight-blue"]');
    box.checked = true;
    box.dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
  const afterFirst = await evaluate(`({
    selected: [...document.querySelectorAll('#selected-item-list input[name="items[]"]:checked')].map((el) => el.value),
    instant: document.querySelector('input[name="mode"][value="instant"]').checked,
    daily: document.getElementById("prefs-cadence-daily").checked,
    dailyDisabled: document.getElementById("prefs-cadence-daily").disabled,
    trackerDisabled: document.getElementById("tracker-fieldset").disabled,
    note: document.getElementById("tracker-scope-note").hidden,
    cadenceNote: document.getElementById("item-cadence-note").hidden,
    summary: document.getElementById("prefs-summary").textContent,
    href: location.href
  })`);
  assert.deepEqual(afterFirst.selected, ["weeks-midnight-blue"]);
  assert.equal(afterFirst.instant, true);
  assert.equal(afterFirst.daily, false);
  assert.equal(afterFirst.dailyDisabled, true);
  assert.equal(afterFirst.trackerDisabled, true);
  assert.equal(afterFirst.note, false);
  assert.equal(afterFirst.cadenceNote, false);
  assert.match(afterFirst.summary, /Midnight Blue/);
  assert.match(afterFirst.summary, /Instant alerts/);
  assert.doesNotMatch(afterFirst.href, /weeks-midnight-blue/);

  await evaluate(`(() => {
    document.getElementById("item-search-q").value = "original a6";
    document.getElementById("item-search").dispatchEvent(new Event("submit", { cancelable: true }));
  })()`);
  const secondSearch = await evaluate(`({
    selected: [...document.querySelectorAll('#selected-item-list input[name="items[]"]:checked')].map((el) => el.value),
    ids: [...document.querySelectorAll("#add-item-list [data-add-item]")].map((el) => el.getAttribute("data-add-item")),
    instant: document.querySelector('input[name="mode"][value="instant"]').checked,
    dailyDisabled: document.getElementById("prefs-cadence-daily").disabled,
    summary: document.getElementById("prefs-summary").textContent,
    href: location.href
  })`);
  assert.deepEqual(secondSearch.selected, ["weeks-midnight-blue"]);
  assert.ok(secondSearch.ids.includes("original-a6-en"));
  assert.equal(secondSearch.instant, true);
  assert.equal(secondSearch.dailyDisabled, true);
  assert.match(secondSearch.summary, /Midnight Blue/);
  assert.doesNotMatch(secondSearch.href, /original/);

  await evaluate(`(() => {
    const box = document.querySelector('#add-item-list input[value="original-a6-en"]');
    box.checked = true;
    box.dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
  const twoItems = await evaluate(`[...document.querySelectorAll('#selected-item-list input[name="items[]"]:checked')].map((el) => el.value).sort()`);
  assert.deepEqual(twoItems, ["original-a6-en", "weeks-midnight-blue"]);

  await evaluate(`document.getElementById("item-search-clear").click()`);
  const cleared = await evaluate(`({
    q: document.getElementById("item-search-q").value,
    selected: [...document.querySelectorAll('#selected-item-list input[name="items[]"]:checked')].map((el) => el.value).sort(),
    addCount: document.querySelectorAll("#add-item-list [data-add-item]").length
  })`);
  assert.equal(cleared.q, "");
  assert.deepEqual(cleared.selected, ["original-a6-en", "weeks-midnight-blue"]);
  assert.ok(cleared.addCount > 0);
  assert.ok(cleared.addCount <= 25);

  await evaluate(`(() => {
    document.querySelector('#selected-item-list input[value="original-a6-en"]').checked = false;
    document.querySelector('#selected-item-list input[value="original-a6-en"]').dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
  const afterRemove = await evaluate(`[...document.querySelectorAll('#selected-item-list input[name="items[]"]:checked')].map((el) => el.value)`);
  assert.deepEqual(afterRemove, ["weeks-midnight-blue"]);

  await evaluate(`(() => {
    document.querySelector('#selected-item-list input[value="weeks-midnight-blue"]').checked = false;
    document.querySelector('#selected-item-list input[value="weeks-midnight-blue"]').dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
  const restored = await evaluate(`({
    selected: [...document.querySelectorAll('#selected-item-list input[name="items[]"]:checked')].map((el) => el.value),
    daily: document.getElementById("prefs-cadence-daily").checked,
    dailyDisabled: document.getElementById("prefs-cadence-daily").disabled,
    hobonichi: document.querySelector('input[name="tags[]"][value="26280763"]').checked,
    trackerDisabled: document.getElementById("tracker-fieldset").disabled,
    summary: document.getElementById("prefs-summary").textContent
  })`);
  assert.deepEqual(restored.selected, []);
  assert.equal(restored.daily, true);
  assert.equal(restored.dailyDisabled, false);
  assert.equal(restored.hobonichi, true);
  assert.equal(restored.trackerDisabled, false);
  assert.match(restored.summary, /Hobonichi/);
  assert.match(restored.summary, /Daily roundup/);

  await evaluate(`(() => {
    const daily = document.getElementById("prefs-cadence-daily");
    daily.checked = false;
    document.querySelector('input[name="mode"][value="instant"]').checked = true;
    daily.dispatchEvent(new Event("change", { bubbles: true }));
    document.querySelector('input[name="tags[]"][value="26280764"]').checked = true;
    document.querySelector('input[name="tags[]"][value="26280764"]').dispatchEvent(new Event("change", { bubbles: true }));
    document.getElementById("item-search-q").value = "midnight blue";
    document.getElementById("item-search").dispatchEvent(new Event("submit", { cancelable: true }));
  })()`);
  const unsavedCadence = await evaluate(`({
    instant: document.querySelector('input[name="mode"][value="instant"]').checked,
    dotgrid: document.querySelector('input[name="tags[]"][value="26280764"]').checked,
    href: location.href
  })`);
  assert.equal(unsavedCadence.instant, true);
  assert.equal(unsavedCadence.dotgrid, true);
  assert.doesNotMatch(unsavedCadence.href, /midnight/);

  await evaluate(`(() => {
    document.querySelector('#draft-import-list input[data-draft-item="original-a6-en"]').checked = true;
    document.getElementById("draft-import-apply").click();
  })()`);
  const imported = await evaluate(`({
    selected: [...document.querySelectorAll('#selected-item-list input[name="items[]"]:checked')].map((el) => el.value),
    instant: document.querySelector('input[name="mode"][value="instant"]').checked,
    dailyDisabled: document.getElementById("prefs-cadence-daily").disabled,
    summary: document.getElementById("prefs-summary").textContent
  })`);
  assert.deepEqual(imported.selected, ["original-a6-en"]);
  assert.equal(imported.instant, true);
  assert.equal(imported.dailyDisabled, true);
  assert.match(imported.summary, /Original A6|original-a6-en/);
  assert.match(imported.summary, /Instant alerts/);
  assert.equal(await evaluate('JSON.parse(localStorage.getItem("sdw-draft-watchlist"))[0].id'), "original-a6-en",
    "import alone does not retire the draft");

  await evaluate(`(() => {
    document.querySelector('#selected-item-list input[value="original-a6-en"]').checked = false;
    document.querySelector('#selected-item-list input[value="original-a6-en"]').dispatchEvent(new Event("change", { bubbles: true }));
  })()`);

  const capIds = await evaluate(`[...document.querySelectorAll("#eligible-catalog li[data-id]")].map((el) => el.getAttribute("data-id")).slice(0, 11)`);
  assert.equal(capIds.length, 11);
  await evaluate(`(() => {
    const ids = ${JSON.stringify(capIds)};
    ids.forEach((id) => {
      document.getElementById("item-search-q").value = id;
      document.getElementById("item-search").dispatchEvent(new Event("submit", { cancelable: true }));
      const box = document.querySelector('#add-item-list input[value="' + id + '"]');
      if (box && !box.disabled) {
        box.checked = true;
        box.dispatchEvent(new Event("change", { bubbles: true }));
      }
    });
  })()`);
  const capped = await evaluate(`({
    count: document.querySelectorAll('#selected-item-list input[name="items[]"]:checked').length,
    limitHidden: document.getElementById("item-limit-note").hidden
  })`);
  assert.equal(capped.count, 10);
  assert.equal(capped.limitHidden, false);

  const draftState = () => evaluate(`({
    draft: JSON.parse(localStorage.getItem("sdw-draft-watchlist")),
    cadence: localStorage.getItem("sdw-draft-cadence"),
    notice: !document.getElementById("confirmed-watch-items").hidden
  })`);
  await evaluate(`localStorage.setItem("sdw-draft-cadence", "daily");
    localStorage.setItem("sdw-draft-watchlist", JSON.stringify([
      {id:"original-a6-en"}, {id:"weeks-midnight-blue", label:"Added later"}
    ]))`);
  await goto(origin + "/saved");
  assert.deepEqual(await draftState(), {
    draft: [{id:"weeks-midnight-blue", label:"Added later"}], cadence: "daily", notice: true
  });
  await goto(origin + "/saved");
  assert.equal((await draftState()).notice, false, "no matching item means no cleanup notice");
  await evaluate(`localStorage.setItem("sdw-draft-watchlist", JSON.stringify([{id:"original-a6-en"}]))`);
  await goto(origin + "/saved");
  assert.deepEqual(await draftState(), { draft: null, cadence: null, notice: true });

  for (const [w, h] of [[1280, 800], [390, 844], [320, 568]]) {
    const manageView = await overflowAt(w, h, "/manage");
    assert.equal(manageView.overflow, false, `manage overflow ${w}x${h} ${manageView.scrollWidth}>${manageView.clientWidth}`);
    assert.equal(manageView.save, true);
    assert.equal(manageView.back, true);
    assert.equal(manageView.turnstile, true);
    const publicView = await overflowAt(w, h, "/public");
    assert.equal(publicView.overflow, false, `public overflow ${w}x${h} ${publicView.scrollWidth}>${publicView.clientWidth}`);
    assert.equal(publicView.back, true);
    assert.equal(publicView.turnstile, true);
  }

  async function readNodeBody(req) {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    return Buffer.concat(chunks);
  }

  async function handlerRequest(req, base) {
    const headers = new Headers();
    for (const [key, value] of Object.entries(req.headers)) {
      if (value == null) continue;
      headers.set(key, Array.isArray(value) ? value.join(", ") : String(value));
    }
    const init = { method: req.method, headers };
    if (req.method !== "GET" && req.method !== "HEAD") {
      init.body = await readNodeBody(req);
      init.duplex = "half";
    }
    return new Request(base + req.url, init);
  }

  async function writeFetchResponse(res, response) {
    const headers = {};
    response.headers.forEach((value, key) => { headers[key] = value; });
    res.writeHead(response.status, headers);
    res.end(Buffer.from(await response.arrayBuffer()));
  }

  async function submitRenderedForm(referrerPolicy) {
    const seen = [];
    const originServer = createServer(async (req, res) => {
      try {
        const address = originServer.address();
        const base = `http://127.0.0.1:${address.port}`;
        if (req.method === "POST") {
          seen.push({
            origin: req.headers.origin || "",
            referer: req.headers.referer || "",
          });
        }
        const request = await handlerRequest(req, base);
        const response = await fn.onRequest({ env, request });
        if (referrerPolicy && (req.method === "GET" || req.method === "HEAD")) {
          const headers = new Headers(response.headers);
          headers.set("referrer-policy", referrerPolicy);
          await writeFetchResponse(res, new Response(response.body, { status: response.status, headers }));
          return;
        }
        await writeFetchResponse(res, response);
      } catch {
        res.writeHead(500, { "content-type": "text/plain; charset=utf-8" });
        res.end("Test server error");
      }
    });
    await new Promise((resolve) => originServer.listen(0, "127.0.0.1", resolve));
    const base = `http://127.0.0.1:${originServer.address().port}`;
    try {
      await goto(base + "/api/email-prefs");
      const policy = await evaluate("document.querySelector('form') && document.querySelector('form').getAttribute('action')");
      assert.equal(policy, "/api/email-prefs");
      await evaluate(`(() => {
        const form = document.querySelector('form[method="POST"]');
        form.querySelector('input[name="email"]').value = "a@b.co";
        let token = form.querySelector('input[name="cf-turnstile-response"]');
        if (!token) {
          token = document.createElement("input");
          token.type = "hidden";
          token.name = "cf-turnstile-response";
          form.appendChild(token);
        }
        token.value = "tok";
        form.submit();
        return true;
      })()`);
      const posted = await waitFor(async () => {
        if (!seen.length) throw new Error("form POST not received");
        return seen[0];
      }, 10000);
      await waitFor(async () => {
        const ready = await evaluate("document.readyState");
        if (ready !== "complete") throw new Error("loading");
        return true;
      });
      const pageText = await evaluate("document.body && document.body.innerText || ''");
      const status = await evaluate("document.title");
      return { posted, pageText, status, base };
    } finally {
      await new Promise((resolve) => originServer.close(resolve));
    }
  }

  const fixed = await submitRenderedForm("");
  assert.equal(fixed.posted.origin, fixed.base);
  assert.notEqual(fixed.posted.origin, "null");
  assert.doesNotMatch(fixed.pageText, /didn't come from our site/);
  assert.match(fixed.pageText, /Check your email|anti-spam check|unavailable just now/);

  const blocked = await submitRenderedForm("no-referrer");
  assert.equal(blocked.posted.origin, "null");
  assert.match(blocked.pageText, /didn't come from our site/);
  let noReferrerFailed = false;
  try {
    assert.equal(blocked.posted.origin, blocked.base);
    assert.doesNotMatch(blocked.pageText, /didn't come from our site/);
  } catch (_) {
    noReferrerFailed = true;
  }
  assert.equal(noReferrerFailed, true, "the origin success assertions must fail under no-referrer");

  console.log("email-prefs client: all checks passed");
} catch (err) {
  console.error(err);
  process.exitCode = 1;
} finally {
  try { ws && ws.close(); } catch (_) {}
  try { chrome.kill("SIGKILL"); } catch (_) {}
  server.close();
  await new Promise((r) => setTimeout(r, 200));
  try { await rm(profileDir, { recursive: true, force: true }); } catch (_) {}
}
