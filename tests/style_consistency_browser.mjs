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
    // A row of mixed restocks needs a stable fixture even on days with no changes.
    await goto(sessionId, origin + "/");
    const layout = await styles(sessionId, `(() => {
      const feed = document.createElement("div");
      feed.id = "hub-restocks";
      feed.className = "restocks just-restocks";
      const card = (name, extra = "", watch = "") =>
        '<li class="feed-item just-item"><span class="just-cat">Tracker</span><span class="feed-now">Status</span>' +
        '<div class="feed-body"><a class="just-title">' + name + '</a><span class="just-store">Shop name</span>' +
        '<span class="feed-when">Restocked 2 hr ago</span><span class="feed-checked">Checked 3 min ago</span>' + extra +
        '<span class="just-actions"><a class="just-visit">Visit shop</a>' + watch + '</span></div></li>';
      feed.innerHTML = '<ol class="feed">' + card("Short title") +
        card("A longer product title with edition and size that wraps onto another line",
          '<details class="feed-history"><summary>Earlier restock (1)</summary>Restocked yesterday</details>',
          '<button class="alert-item-btn">Add to watchlist</button>') + card("Another title") + '</ol>';
      document.querySelector("main").replaceChildren(feed);
      const spread = selector => {
        const tops = [...feed.querySelectorAll(selector)].map(el => el.getBoundingClientRect().top);
        return tops.length === 3 ? Math.max(...tops) - Math.min(...tops) : -1;
      };
      const rows = () => [spread(".feed-when"), spread(".just-visit")];
      const closed = rows();
      feed.querySelector("details").open = true;
      return [...closed, ...rows()];
    })()`);
    assert.ok(layout.every(delta => delta >= 0 && delta <= 1), JSON.stringify(layout));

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

    for (const route of ["/hobonichi-restock-tracker/", "/dot-grid-journal-restock-tracker/",
      "/everyday-notebooks/", "/limited-edition-fountain-pen-ink/", "/field-notes-restock-tracker/",
      "/tomoe-river-planners/", "/follow/"]) {
      await goto(sessionId, origin + route);
      const panel = await styles(sessionId, `(() => {
        const wrap = document.querySelector("#alerts");
        const disclosure = wrap.querySelector(".signup-disclosure");
        const jump = document.querySelector(".listings-jump");
        return {
          frames: [wrap, disclosure].map(el => parseFloat(getComputedStyle(el).borderTopWidth) > 0),
          afterJump: jump && jump.nextElementSibling === wrap,
          aboveIntro: jump && disclosure.getBoundingClientRect().bottom <= document.querySelector(".hero .lede").getBoundingClientRect().top
        };
      })()`);
      assert.deepEqual(panel.frames, [false, true], route);
      if (route !== "/follow/") assert.ok(panel.afterJump && panel.aboveIntro, route);
    }

    for (const route of ["/hobonichi-weeks-2027/", "/hobonichi-restock-tracker/"]) {
      await goto(sessionId, origin + route);
      await waitFor(async () => {
        const links = await styles(sessionId, `(() => {
          const actions = [...document.querySelectorAll("td.shop-action a, .compare-shops a.shop-action")];
          const paired = actions.every(link => {
            const row = link.closest("tr,li");
            const name = row.querySelector("td:first-child a, .compare-shop a");
            return name && name.href === link.href && name.tabIndex === 0 && link.tabIndex === -1;
          });
          for (const fold of document.querySelectorAll("main details")) fold.open = true;
          for (const toggle of document.querySelectorAll('.shop-toggle[aria-expanded="false"]')) toggle.click();
          const info = [...document.querySelectorAll("a.more-info")].filter(a => a.offsetHeight);
          return {count: actions.length, paired, hit: info.length && info.every(a => a.offsetHeight >= 32 && a.tabIndex === 0)};
        })()`);
        assert.ok(links.count > 0 && links.paired && links.hit, route + JSON.stringify(links));
      });
    }
  });

  console.log("style consistency browser checks passed");
} finally {
  ws.close();
  chrome.kill("SIGTERM");
  server.close();
}
