/** Phone layout for the stacked product and after-Christmas tables.
 * Serves fixed fixture pages, not live stock. Covers 320px, 360px, 390px,
 * a long shop name, empty country/tracking-since cells, the empty restock case,
 * and the ordinary desktop table at 1440px.
 */
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { existsSync, mkdtempSync, readFileSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const SITE = path.join(ROOT, "site");
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".webp": "image/webp",
  ".woff2": "font/woff2",
  ".ico": "image/x-icon",
};

const WHERE = `<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/assets/style.css">
</head><body class="trk-hobonichi"><main class="wrap"><div class="product-page">
<section class="card" id="where"><h2>Where we track it</h2>
<div class="table-wrap"><table class="stock where-tracked">
<thead><tr><th>Shop</th><th>Country</th><th>Tracking since</th><th>Status</th></tr></thead>
<tbody>
<tr><td>Buchan's Kerrisdale Stationery Fixture Shop With A Very Long Name</td><td data-label="Country">Canada</td><td data-label="Tracking since"><time class="time-instant" datetime="2026-11-10T01:26:51+00:00">Nov 9, 8:26 PM ET</time></td><td data-label="Status">Sold out at every check since <time class="time-instant" datetime="2026-12-01T21:17:44+00:00">Dec 1, 4:17 PM ET</time></td></tr>
<tr><td>Unlisted Region Shop</td><td></td><td></td><td data-label="Status">Sold out</td></tr>
</tbody></table></div></section></div></main></body></html>`;

const RECENT = `<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/assets/style.css">
</head><body><main class="wrap"><article class="prose guide">
<h3>Recently restocked Hobonichi</h3>
<div class="table-wrap"><table class="stock restock-recent">
<thead><tr><th>Hobonichi item</th><th>Shop</th><th>Back in stock</th></tr></thead>
<tbody>
<tr><td>Weeks · Fixture Bloom With A Long Item Name</td><td data-label="Shop">Hobonichi Online Store (official)</td><td data-label="Back in stock"><time class="time-instant" datetime="2026-12-28T21:51:08+00:00">Dec 28, 4:51 PM ET</time></td></tr>
</tbody></table></div>
</article></main></body></html>`;

const EMPTY = `<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/assets/style.css">
</head><body><main class="wrap"><article class="prose guide">
<h3>Recently restocked Hobonichi</h3>
<p>No Hobonichi restock from the last 7 days is still in stock right now.</p>
</article></main></body></html>`;

const FIXTURES = {
  "/where.html": WHERE,
  "/recent.html": RECENT,
  "/empty.html": EMPTY,
};

function resolve(urlPath) {
  const clean = decodeURIComponent((urlPath || "/").split("?")[0]);
  const p = path.join(SITE, clean);
  if (!p.startsWith(SITE)) return null;
  for (const candidate of [p, p + ".html", path.join(p, "index.html")]) {
    if (existsSync(candidate) && statSync(candidate).isFile()) return candidate;
  }
  return null;
}

const server = createServer((req, res) => {
  const clean = decodeURIComponent((req.url || "/").split("?")[0]);
  if (FIXTURES[clean]) {
    res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
    res.end(FIXTURES[clean]);
    return;
  }
  const file = resolve(req.url) || path.join(SITE, "404.html");
  res.writeHead(existsSync(file) ? 200 : 404, {
    "content-type": TYPES[path.extname(file)] || "application/octet-stream",
  });
  res.end(readFileSync(file));
});
await new Promise((resolveListen) => server.listen(0, "127.0.0.1", resolveListen));
const origin = `http://127.0.0.1:${server.address().port}`;

function chromeBinary() {
  const found = [
    process.env.CHROME_PATH,
    "/usr/bin/google-chrome-stable",
    "/usr/bin/google-chrome",
    "/usr/local/bin/google-chrome",
    "/usr/bin/chromium-browser",
    "/usr/bin/chromium",
  ].filter(Boolean).find((candidate) => existsSync(candidate));
  if (!found) throw new Error("Chrome is required for mobile table browser tests");
  return found;
}

async function freePort() {
  const probe = createServer();
  await new Promise((resolveListen) => probe.listen(0, "127.0.0.1", resolveListen));
  const chosen = probe.address().port;
  await new Promise((resolveClose) => probe.close(resolveClose));
  return chosen;
}

const chromePath = chromeBinary();
let debugPort = await freePort();
let profileDir = mkdtempSync(path.join(tmpdir(), "sdw-table-chrome-"));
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

async function waitFor(fn, timeout = 10000) {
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

const failures = [];
function check(name, ok, detail) {
  if (!ok) failures.push(name + (detail ? ": " + detail : ""));
  console.log((ok ? "ok  " : "FAIL ") + name + (detail ? " — " + detail : ""));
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
    profileDir = mkdtempSync(path.join(tmpdir(), "sdw-table-chrome-"));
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

  async function evaluate(expression) {
    const result = await send("Runtime.evaluate", {
      expression: String(expression),
      returnByValue: true,
      awaitPromise: true,
    }, sessionId);
    if (result.exceptionDetails) {
      const detail = result.exceptionDetails.exception && result.exceptionDetails.exception.description;
      throw new Error(detail || result.exceptionDetails.text || "evaluate failed");
    }
    return result.result.value;
  }

  async function goto(url) {
    await send("Page.navigate", { url }, sessionId);
    await waitFor(async () => {
      const ready = await evaluate("document.readyState");
      if (ready !== "complete" && ready !== "interactive") throw new Error("loading");
      return ready;
    }, 15000);
    await evaluate("new Promise((r) => setTimeout(r, 250))");
  }

  async function setViewport(width, height) {
    await send("Emulation.setDeviceMetricsOverride", {
      width, height, deviceScaleFactor: 1, mobile: width < 800,
    }, sessionId);
  }

  const MEASURE = `(() => {
    const table = document.querySelector("table.where-tracked, table.restock-recent");
    if (!table) return { table: null, emptyNote: document.body.textContent.includes("No Hobonichi restock from the last 7 days") };
    const wrap = table.closest(".table-wrap");
    const wr = wrap.getBoundingClientRect();
    const rows = [...table.querySelectorAll("tbody tr")];
    const times = [...table.querySelectorAll("time")];
    const overflowingTimes = times.filter((t) => {
      const r = t.getBoundingClientRect();
      const cell = t.closest("td,th");
      if (r.width < 1) return false;
      if (r.right > wr.right + 1) return true;
      if (cell && r.right > cell.getBoundingClientRect().right + 1) return true;
      return false;
    }).length;
    const overflowingCells = [...table.querySelectorAll("tbody td")].filter((el) => {
      const r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) return false;
      return el.scrollWidth > el.clientWidth + 1 || r.right > wr.right + 1;
    }).length;
    const stacked = getComputedStyle(rows[0] || table).display === "block";
    const headerHidden = getComputedStyle(table.querySelector("thead")).position === "absolute";
    const firstRowCells = rows[0] ? [...rows[0].children].map((td) => td.getBoundingClientRect()) : [];
    const sideBySide = firstRowCells.length >= 2 && Math.abs(firstRowCells[0].top - firstRowCells[1].top) < 4;
    const emptyLabeled = [...table.querySelectorAll("tbody td[data-label]")].filter((td) => !td.textContent.trim()).length;
    const emptyVisible = [...table.querySelectorAll("tbody td")].filter((td) => !td.textContent.trim() && getComputedStyle(td).display !== "none").length;
    const orphanLabels = [...table.querySelectorAll("tbody td")].filter((td) => {
      if (td.textContent.trim()) return false;
      const before = getComputedStyle(td, "::before").content;
      return before && before !== "none" && before !== '""';
    }).length;
    return {
      className: table.className,
      wrapClient: wrap.clientWidth,
      wrapScroll: wrap.scrollWidth,
      overflowingTimes,
      overflowingCells,
      stacked,
      headerHidden,
      sideBySide,
      emptyLabeled,
      emptyVisible,
      orphanLabels,
      longShop: [...table.querySelectorAll("td")].some((td) => /Very Long Name/.test(td.textContent)),
    };
  })()`;

  const pages = [
    { path: "/where.html", longShop: true },
    { path: "/recent.html", longShop: false },
  ];

  for (const width of [320, 360, 390]) {
    await setViewport(width, 800);
    for (const page of pages) {
      await goto(origin + page.path);
      const table = await evaluate(MEASURE);
      const label = `${page.path} @ ${width}px`;
      check(label + " table present", !!table.className, JSON.stringify(table));
      if (!table.className) continue;
      check(label + " stacked", table.stacked && table.headerHidden, JSON.stringify(table));
      check(label + " no wrap overflow", table.wrapScroll <= table.wrapClient + 1, JSON.stringify(table));
      check(label + " no clipped times", table.overflowingTimes === 0, JSON.stringify(table));
      check(label + " no overflowing cells", table.overflowingCells === 0, JSON.stringify(table));
      check(label + " no empty labeled cells", table.emptyLabeled === 0 && table.orphanLabels === 0, JSON.stringify(table));
      check(label + " empty cells hidden", table.emptyVisible === 0, JSON.stringify(table));
      if (page.longShop) check(label + " long shop names present", table.longShop, JSON.stringify(table));
    }
    await goto(origin + "/empty.html");
    const empty = await evaluate(MEASURE);
    check(`/empty.html @ ${width}px stays a sentence`, empty.table === null && empty.emptyNote, JSON.stringify(empty));
  }

  await setViewport(1440, 900);
  for (const page of pages) {
    await goto(origin + page.path);
    const table = await evaluate(MEASURE);
    const label = `${page.path} @ 1440px`;
    check(label + " table present", !!table.className, JSON.stringify(table));
    if (!table.className) continue;
    check(label + " stays a row table", table.sideBySide && !table.stacked, JSON.stringify(table));
    check(label + " no clipped times", table.overflowingTimes === 0, JSON.stringify(table));
  }
} finally {
  try { ws && ws.close(); } catch (_) {}
  try { chrome.kill("SIGKILL"); } catch (_) {}
  server.close();
}

if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
