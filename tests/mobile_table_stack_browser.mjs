/** Phone layout for the stacked product and after-Christmas tables.
 * Covers 320px, 360px, and 390px, plus a long shop name on the Midnight Blue page.
 * Desktop 1440px must keep the ordinary table columns.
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
    const where = document.querySelector("#where table");
    const recentHeading = [...document.querySelectorAll("h3")].find((h) => h.textContent.includes("Recently restocked Hobonichi"));
    const recent = recentHeading ? recentHeading.nextElementSibling.nextElementSibling.querySelector("table") : null;
    function inspect(table) {
      if (!table) return null;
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
      return {
        className: table.className,
        wrapClient: wrap.clientWidth,
        wrapScroll: wrap.scrollWidth,
        tableScroll: table.scrollWidth,
        overflowingTimes,
        overflowingCells,
        stacked,
        headerHidden,
        sideBySide,
        longShop: [...table.querySelectorAll("td")].some((td) => /Kerrisdale Stationery|Hobonichi Online Store/.test(td.textContent)),
      };
    }
    return { where: inspect(where), recent: inspect(recent) };
  })()`;

  const pages = [
    { path: "/hobonichi-weeks-2027/midnight-blue/", key: "where", longShop: true },
    { path: "/dot-grid-journal-restock-tracker/leuchtturm1917-hardcover-a5-dotted/", key: "where", longShop: false },
    { path: "/after-christmas-stationery-restock-watch/", key: "recent", longShop: false },
  ];

  for (const width of [320, 360, 390]) {
    await setViewport(width, 800);
    for (const page of pages) {
      await goto(origin + page.path);
      const data = await evaluate(MEASURE);
      const table = data[page.key];
      const label = `${page.path} @ ${width}px`;
      check(label + " table present", !!table, JSON.stringify(data));
      if (!table) continue;
      check(label + " stacked", table.stacked && table.headerHidden, JSON.stringify(table));
      check(label + " no wrap overflow", table.wrapScroll <= table.wrapClient + 1, JSON.stringify(table));
      check(label + " no clipped times", table.overflowingTimes === 0, JSON.stringify(table));
      check(label + " no overflowing cells", table.overflowingCells === 0, JSON.stringify(table));
      if (page.longShop) check(label + " long shop names present", table.longShop, JSON.stringify(table));
    }
  }

  await setViewport(1440, 900);
  for (const page of pages) {
    await goto(origin + page.path);
    const data = await evaluate(MEASURE);
    const table = data[page.key];
    const label = `${page.path} @ 1440px`;
    check(label + " table present", !!table, JSON.stringify(data));
    if (!table) continue;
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
