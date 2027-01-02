// Computed-style checks for VIS-04 and VIS-07, plus the prose-paragraph edge case.
import assert from "node:assert/strict";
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
  if (!found) throw new Error("Chrome is required for style consistency browser tests");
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
const debugPort = await freePort();
const profileDir = mkdtempSync(path.join(tmpdir(), "sdw-style-chrome-"));
const chrome = spawn(chromePath, [
  "--headless=new",
  "--disable-gpu",
  "--no-sandbox",
  "--disable-dev-shm-usage",
  "--remote-debugging-address=127.0.0.1",
  `--user-data-dir=${profileDir}`,
  `--remote-debugging-port=${debugPort}`,
  "about:blank",
], { stdio: "ignore" });

async function waitFor(fn, timeout = 15000) {
  const start = Date.now();
  let last;
  while (Date.now() - start < timeout) {
    try { return await fn(); } catch (err) { last = err; }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw last || new Error("timeout");
}

const version = await waitFor(async () => {
  const res = await fetch(`http://127.0.0.1:${debugPort}/json/version`);
  if (!res.ok) throw new Error("chrome not ready");
  return res.json();
});

const ws = new WebSocket(version.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  ws.addEventListener("open", resolve);
  ws.addEventListener("error", reject);
});

let nextId = 0;
const pending = new Map();
ws.addEventListener("message", (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    if (msg.error) reject(new Error(JSON.stringify(msg.error)));
    else resolve(msg.result);
  }
});

function send(method, params = {}, sessionId) {
  const id = ++nextId;
  ws.send(JSON.stringify({ id, method, params, sessionId }));
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
}

async function withPage(width, height, fn) {
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  await send("Emulation.setDeviceMetricsOverride", {
    width, height, deviceScaleFactor: 1, mobile: width <= 500,
  }, sessionId);
  await send("Page.enable", {}, sessionId);
  await send("Runtime.enable", {}, sessionId);
  try {
    return await fn(sessionId);
  } finally {
    await send("Target.closeTarget", { targetId });
  }
}

async function goto(sessionId, url) {
  await send("Page.navigate", { url }, sessionId);
  await waitFor(async () => {
    const { result } = await send("Runtime.evaluate", {
      expression: "document.readyState",
      returnByValue: true,
    }, sessionId);
    if (result.value !== "complete") throw new Error("loading");
    return true;
  });
}

async function styles(sessionId, expression) {
  const { result, exceptionDetails } = await send("Runtime.evaluate", {
    expression, returnByValue: true,
  }, sessionId);
  if (exceptionDetails) throw new Error(exceptionDetails.text || "eval failed");
  return result.value;
}

try {
  await withPage(1440, 900, async (sessionId) => {
    await goto(sessionId, origin + "/privacy/");
    const privacy = await styles(sessionId, `(() => {
      const eyebrow = document.querySelector("p.eyebrow");
      const para = [...document.querySelectorAll(".prose p")].find((p) => !p.classList.contains("eyebrow") && !p.classList.contains("lede") && !p.classList.contains("muted"));
      return {
        eyebrow: getComputedStyle(eyebrow).fontSize,
        para: getComputedStyle(para).fontSize,
      };
    })()`);
    assert.equal(privacy.eyebrow, "11.84px");
    assert.equal(privacy.para, "18px");

    await goto(sessionId, origin + "/field-notes-quarterly-editions/");
    const tip = await styles(sessionId, `(() => {
      const tip = document.querySelector("p.tip-line");
      const small = document.querySelector("p.muted.small");
      const eyebrow = document.querySelector("p.eyebrow");
      return {
        tip: tip && getComputedStyle(tip).fontSize,
        small: small && getComputedStyle(small).fontSize,
        eyebrow: getComputedStyle(eyebrow).fontSize,
      };
    })()`);
    assert.equal(tip.eyebrow, "11.84px");
    assert.equal(tip.tip, "16px");

    await goto(sessionId, origin + "/shop/");
    const shop = await styles(sessionId, `(() => {
      const eyebrow = document.querySelector("article > p.eyebrow");
      const card = document.querySelector(".shop-card:not(#level-up-collection):not(#cute-pastel-collection)");
      const level = document.querySelector("#level-up-collection h3");
      return {
        eyebrow: getComputedStyle(eyebrow).fontSize,
        card: getComputedStyle(card).backgroundColor,
        levelFamily: getComputedStyle(level).fontFamily,
        levelColor: getComputedStyle(level).color,
      };
    })()`);
    assert.equal(shop.eyebrow, "11.84px");
    assert.equal(shop.card, "rgb(255, 253, 248)");
    assert.match(shop.levelFamily, /Liberation Sans/);
    assert.equal(shop.levelColor, "rgb(34, 34, 58)");

    await goto(sessionId, origin + "/hobonichi-techo-vs-cousin-vs-weeks/");
    const guide = await styles(sessionId, `(() => {
      const eyebrow = document.querySelector("p.eyebrow");
      const nav = document.querySelector('.site-nav-bar a[aria-current="page"], .site-nav-bar a[aria-current=page]');
      return {
        body: document.body.className,
        eyebrowBg: getComputedStyle(eyebrow).backgroundColor,
        eyebrowSize: getComputedStyle(eyebrow).fontSize,
        navBg: getComputedStyle(nav).backgroundColor,
      };
    })()`);
    assert.equal(guide.body, "");
    assert.equal(guide.eyebrowBg, "rgba(0, 0, 0, 0)");
    assert.equal(guide.eyebrowSize, "11.84px");
    assert.equal(guide.navBg, "rgb(45, 42, 50)");

    await goto(sessionId, origin + "/hobonichi-restock-tracker/");
    const tracker = await styles(sessionId, `(() => {
      const eyebrow = document.querySelector(".hero .eyebrow");
      return {
        body: document.body.className,
        eyebrowBg: getComputedStyle(eyebrow).backgroundColor,
        eyebrowSize: getComputedStyle(eyebrow).fontSize,
      };
    })()`);
    assert.equal(tracker.body, "trk-hobonichi");
    assert.equal(tracker.eyebrowBg, "rgb(168, 69, 46)");
    assert.equal(tracker.eyebrowSize, "11.84px");

    await goto(sessionId, origin + "/lamy-special-edition-release-calendar/");
    const lamy = await styles(sessionId, `getComputedStyle(document.querySelector(".lamy-entry")).backgroundColor`);
    assert.equal(lamy, "rgb(255, 253, 248)");
    const pill = await styles(sessionId, `(() => {
      const menu = document.querySelector(".nav-dropdown.is-current");
      const summary = menu.querySelector("summary");
      const colors = () => [getComputedStyle(summary).backgroundColor, getComputedStyle(summary).color,
        getComputedStyle(summary, "::after").borderRightColor];
      const closed = colors();
      summary.click();
      return { closed, open: menu.open, expanded: colors() };
    })()`);
    const paperOnInk = ["rgb(45, 42, 50)", "rgb(251, 246, 236)", "rgb(251, 246, 236)"];
    assert.equal(pill.open, true);
    assert.deepEqual(pill.closed, paperOnInk, "Lamy Trackers label and arrow before opening");
    assert.deepEqual(pill.expanded, paperOnInk, "Lamy Trackers label and arrow while open");

    const prosePages = [
      "/privacy/", "/terms/", "/about/", "/shop/", "/guides/",
      "/field-notes-quarterly-editions/", "/hobonichi-techo-vs-cousin-vs-weeks/",
      "/where-to-buy-hobonichi-2027/", "/for-shops/", "/contact/",
    ];
    for (const pathName of prosePages) {
      await goto(sessionId, origin + pathName);
      const sizes = await styles(sessionId, `(() => {
        const eyebrows = [...document.querySelectorAll(".prose .eyebrow")].map((el) => getComputedStyle(el).fontSize);
        const tips = [...document.querySelectorAll(".prose p.tip-line")].map((el) => getComputedStyle(el).fontSize);
        const plains = [...document.querySelectorAll(".prose p")].filter((p) => !p.className).map((el) => getComputedStyle(el).fontSize);
        return { eyebrows, tips, plains };
      })()`);
      assert.ok(sizes.eyebrows.length > 0, pathName + " has an eyebrow");
      for (const size of sizes.eyebrows) assert.equal(size, "11.84px", pathName + " eyebrow");
      for (const size of sizes.tips) assert.equal(size, "16px", pathName + " tip line");
      for (const size of sizes.plains) assert.equal(size, "18px", pathName + " plain paragraph");
    }
  });

  await withPage(390, 844, async (sessionId) => {
    await goto(sessionId, origin + "/privacy/");
    const mobile = await styles(sessionId, `(() => {
      const eyebrow = document.querySelector("p.eyebrow");
      const para = [...document.querySelectorAll(".prose p")].find((p) => !p.classList.contains("eyebrow") && !p.classList.contains("lede") && !p.classList.contains("muted"));
      return { eyebrow: getComputedStyle(eyebrow).fontSize, para: getComputedStyle(para).fontSize };
    })()`);
    assert.equal(mobile.eyebrow, "11.84px");
    assert.equal(mobile.para, "16px");

    await goto(sessionId, origin + "/field-notes-quarterly-editions/");
    const mobileTip = await styles(sessionId, `getComputedStyle(document.querySelector("p.tip-line")).fontSize`);
    assert.equal(mobileTip, "16px");

    await goto(sessionId, origin + "/lamy-special-edition-release-calendar/");
    const labels = await styles(sessionId, `(() => {
      document.querySelector(".nav-menu > summary").click();
      return [...document.querySelectorAll(".nav-trackers a")].map(link => {
        const range = document.createRange();
        range.selectNodeContents(link);
        return range.getBoundingClientRect().left;
      });
    })()`);
    assert.equal(labels.length, 7);
    assert.ok(labels[0] > 0 && labels.every(x => x === labels[0]), "Lamy aligns with the six tracker labels");
    const pen = await styles(sessionId, `(() => {
      const link = document.querySelector('.nav-trackers a[aria-current="page"]');
      const icon = getComputedStyle(link, "::before");
      return { image: icon.backgroundImage, width: icon.width, height: icon.height };
    })()`);
    assert.match(pen.image, /\/brand\/lamy-pen\.svg/, "Lamy releases has its own pen illustration");
    assert.ok(parseFloat(pen.width) > 0 && pen.width === pen.height, "The pen has a visible square slot");
  });

  console.log("style consistency browser checks passed");
} finally {
  ws.close();
  chrome.kill("SIGTERM");
  server.close();
}
