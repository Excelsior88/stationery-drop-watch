// Browser checks for the compact signup bar: collapsed default, expand triggers,
// watchlist cadence lock, form payload, homepage How we check stock, overflow.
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
  if (!found) throw new Error("Chrome is required for signup bar browser tests");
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
let profileDir = mkdtempSync(path.join(tmpdir(), "sdw-signup-chrome-"));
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

let ws;
try {
  let version;
  try {
    version = await chromeVersion();
  } catch (_) {
    try { chrome.kill("SIGKILL"); } catch (_) {}
    await new Promise((r) => setTimeout(r, 300));
    debugPort = await freePort();
    profileDir = mkdtempSync(path.join(tmpdir(), "sdw-signup-chrome-"));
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
      if (ready !== "complete") throw new Error("loading");
      return true;
    });
    await evaluate("new Promise((r) => setTimeout(r, 200))");
  }

  async function setViewport(width, height) {
    await send("Emulation.setDeviceMetricsOverride", {
      width, height, deviceScaleFactor: 1, mobile: width < 800,
    }, sessionId);
  }

  async function signupState() {
    return evaluate(`(() => {
      const box = document.getElementById("alerts");
      const disclosure = box && box.querySelector("details.signup-disclosure");
      const how = document.getElementById("how-we-check");
      const rect = box ? box.getBoundingClientRect() : { height: 0, right: 0 };
      const kids = [...(disclosure ? disclosure.querySelectorAll(".strip-trackers, .strip-cadence, .signup-email-row, .strip-check, input[type=email]") : [])];
      return {
        open: !!(disclosure && disclosure.open),
        height: Math.round(rect.height),
        forms: document.querySelectorAll("form.kit-signup-form").length,
        pills: document.querySelectorAll(".signup-strip .strip-check").length,
        cadence: document.querySelectorAll('.signup-strip input[name="cadence"]').length,
        title: document.title,
        howOpen: how ? how.open : null,
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
        stripRight: rect.right,
        childRights: kids.map((el) => el.getBoundingClientRect().right),
        badge: (document.querySelector(".signup-draft-badge") || {}).textContent || "",
        badgeHidden: !document.querySelector(".signup-draft-badge") || document.querySelector(".signup-draft-badge").hidden,
        termsVisible: !!(document.querySelector(".strip-agree a[href='/terms/']") && document.querySelector(".strip-agree").offsetParent),
      };
    })()`);
  }

  const views = [[1280, 800], [520, 800], [414, 896], [390, 844], [375, 812], [340, 568], [320, 568]];
  const pages = ["/", "/everyday-notebooks/"];

  for (const width of [320, 390, 1280]) {
    await setViewport(width, 844);
    await goto(origin + "/reports/2026-11/");
    assert.equal(await evaluate("document.documentElement.scrollWidth <= window.innerWidth"), true);
    await goto(origin + "/shop/");
    assert.equal(await evaluate("document.documentElement.scrollWidth <= window.innerWidth"), true);
    assert.equal(await evaluate("document.querySelectorAll('.shop-formats a').length"), 3);
    assert.equal(await evaluate("Array.from(document.querySelectorAll('.shop-formats a')).every(a => document.querySelector(a.hash)?.tagName === 'H2')"), true);
  }
  await setViewport(1280, 800);
  await goto(origin + "/");
  let state = await signupState();
  assert.equal(state.open, false, "homepage signup loads collapsed");
  assert.equal(state.forms, 1);
  assert.equal(state.pills, 6);
  assert.equal(state.cadence, 2);
  assert.equal(state.howOpen, false, "How we check stock starts collapsed");
  await evaluate("document.querySelector('#how-we-check summary').click()");
  assert.equal((await signupState()).howOpen, true);
  assert.equal(await evaluate("document.querySelector('#how-we-check .trust').getBoundingClientRect().height > 0"), true);
  await evaluate("document.querySelector('#how-we-check summary').click()");
  assert.equal(state.title, "Hobonichi, dot grid and ink restock tracker · Drop Watch");
  const collapsedHome = state.height;

  await evaluate(`document.querySelector(".signup-disclosure-summary").click()`);
  await evaluate("new Promise((r) => setTimeout(r, 50))");
  state = await signupState();
  assert.equal(state.open, true, "toggle expands the signup bar");
  assert.ok(state.height > collapsedHome, "expanded bar is taller than collapsed");

  await goto(origin + "/#alerts");
  state = await signupState();
  assert.equal(state.open, true, "hash #alerts expands the signup bar");

  await goto(origin + "/");
  await evaluate(`document.querySelector('a[href="/#alerts"], a[href="#alerts"]').click()`);
  await evaluate("new Promise((r) => setTimeout(r, 80))");
  state = await signupState();
  assert.equal(state.open, true, "Alerts nav click expands the signup bar");

  const trackers = [
    ["/hobonichi-restock-tracker/", "hobonichi"], ["/dot-grid-journal-restock-tracker/", "dot-grid"],
    ["/everyday-notebooks/", "everyday-notebooks"], ["/field-notes-restock-tracker/", "field-notes"],
    ["/limited-edition-fountain-pen-ink/", "inks"], ["/tomoe-river-planners/", "tomoe-river-planners"],
  ];
  for (const width of [1280, 390]) {
    await setViewport(width, 844);
    for (const [path, tag] of trackers) {
      await goto(origin + path + "?source=test");
      const nav = await evaluate(`(async () => {
        const menu = document.querySelector(".nav-menu");
        const mobile = innerWidth < 900;
        const picked = () => [...document.querySelectorAll(".strip-check input:checked")].map(el => el.id);
        const initial = picked();
        document.querySelector(".strip-check input:not(:checked)").click();
        document.querySelector("#alerts-cadence-daily").click();
        const before = picked();
        if (mobile) menu.querySelector("summary").click();
        await new Promise(r => setTimeout(r, 50));
        document.querySelector((mobile ? ".site-nav-panel" : ".site-nav-bar") + ' a[href="#alerts"]').click();
        await new Promise(r => setTimeout(r, 300));
        const summary = document.querySelector(".signup-disclosure-summary");
        return { initial, before, after: picked(), path: location.pathname + location.search + location.hash,
          daily: document.querySelector("#alerts-cadence-daily").checked,
          open: document.querySelector(".signup-disclosure").open,
          menuOpen: menu.open || document.documentElement.classList.contains("nav-locked"),
          focused: document.activeElement === summary,
          visible: summary.getBoundingClientRect().top >= document.querySelector(".masthead").getBoundingClientRect().bottom - 1
            && summary.getBoundingClientRect().bottom < innerHeight };
      })()`);
      assert.deepEqual(nav.initial, ["alerts-tag-" + tag], path);
      assert.deepEqual(nav.after, nav.before);
      assert.equal(nav.path, path + "?source=test#alerts");
      assert.ok(nav.daily && nav.open && !nav.menuOpen && nav.focused && nav.visible, JSON.stringify(nav));
    }
  }
  await send("Emulation.setScriptExecutionDisabled", { value: true }, sessionId);
  await send("Page.navigate", { url: origin + "/everyday-notebooks/?scripts=off" }, sessionId);
  await waitFor(async () => {
    if (await evaluate("document.readyState") !== "complete") throw new Error("loading");
    return true;
  });
  await send("Emulation.setScriptExecutionDisabled", { value: false }, sessionId);
  const fallback = await evaluate(`(() => {
    document.querySelector(".signup-disclosure").open = true;
    return {
      link: document.querySelector(".signup-fallback a").href,
      visible: !!document.querySelector(".signup-fallback").offsetHeight,
      formHidden: !document.querySelector(".kit-signup-form").offsetHeight,
      buttonsHidden: getComputedStyle(document.querySelector(".alert-item-btn")).display === "none"
    };
  })()`);
  assert.deepEqual(fallback, { link: "https://stationery-drop-watch.kit.com/ada05fa216", visible: true, formHidden: true, buttonsHidden: true });
  await setViewport(1280, 800);
  await goto(origin + "/everyday-notebooks/");
  state = await signupState();
  assert.equal(state.open, false, "tracker signup loads collapsed");
  const watchClicked = await evaluate(`(() => {
    const btn = document.querySelector("[data-alert-item]");
    if (!btn) return false;
    for (let parent = btn.parentElement; parent; parent = parent.parentElement) {
      if (parent.tagName === "DETAILS") parent.open = true;
    }
    btn.focus();
    if (document.activeElement !== btn) return false;
    btn.click();
    return true;
  })()`);
  assert.equal(watchClicked, true, "everyday notebooks has Add to watchlist");
  await evaluate("new Promise((r) => setTimeout(r, 80))");
  state = await signupState();
  assert.equal(state.open, true, "Add to watchlist expands the signup bar");

  const watchLabels = await evaluate(`(() => {
    const btn = document.querySelector('[data-alert-item][aria-pressed="true"]');
    const remove = Array.from(btn.parentElement.querySelectorAll(".watch-remove-inline"))
      .find(el => el.dataset.removeItem === btn.dataset.alertItem);
    const result = {
      label: btn.dataset.alertLabel, selected: btn.getAttribute('aria-label'),
      disabled: btn.getAttribute('aria-disabled'), remove: remove.getAttribute('aria-label')
    };
    remove.click();
    result.focus = document.activeElement === btn;
    result.add = btn.getAttribute('aria-label');
    btn.click();
    return result;
  })()`);
  assert.equal(watchLabels.selected, "On watchlist: " + watchLabels.label);
  assert.equal(watchLabels.disabled, "true");
  assert.equal(watchLabels.remove, "Remove " + watchLabels.label + " from watchlist");
  assert.ok(watchLabels.add.includes(watchLabels.label));
  assert.equal(watchLabels.focus, true);

  const cadenceLock = await evaluate(`(() => {
    const daily = document.querySelector('input[name=cadence][value=daily]');
    const instant = document.querySelector('input[name=cadence][value=instant]');
    const note = document.querySelector(".item-cadence-note");
    const locked = { instant: instant.checked, dailyDisabled: daily.disabled, noteHidden: note.hidden };
    document.querySelector(".item-watch-clear").click();
    return {
      locked,
      restoredDailyDisabled: document.querySelector('input[name=cadence][value=daily]').disabled,
    };
  })()`);
  assert.equal(cadenceLock.locked.instant, true);
  assert.equal(cadenceLock.locked.dailyDisabled, true);
  assert.equal(cadenceLock.locked.noteHidden, false);
  assert.equal(cadenceLock.restoredDailyDisabled, false);

  await goto(origin + "/");
  await setViewport(320, 568);
  await evaluate(`localStorage.setItem("sdw-draft-watchlist", JSON.stringify([{id:"weeks-midnight-blue", label:"Weeks Midnight Blue"}]))`);
  await goto(origin + "/");
  state = await signupState();
  assert.equal(state.open, true, "saved draft that needs a scope choice expands the bar");
  assert.match(state.badge, /1 item in draft/);
  assert.equal(await evaluate("document.documentElement.scrollWidth"), 320, "draft fits at 320px");
  const switchBack = await evaluate(`(() => {
    const draft = document.querySelector(".draft-scope-use");
    const trackers = document.querySelector(".draft-scope-tracker");
    trackers.click();
    document.querySelector("#alerts-cadence-daily").click();
    draft.click();
    const itemMode = draft.ariaPressed === "true" && document.querySelector("#alerts-cadence-instant").checked
      && !document.querySelector(".draft-scope-discard").offsetHeight;
    trackers.click();
    return itemMode && trackers.ariaPressed === "true" && document.querySelector("#alerts-cadence-daily").checked;
  })()`);
  assert.ok(switchBack, "scope can change without losing tracker cadence");

  const payload = await evaluate(`(async () => {
    const form = document.querySelector("form.kit-signup-form");
    form.querySelector(".draft-scope-tracker").click();
    document.querySelector('input[name=cadence][value=daily]').click();
    const token = document.createElement("input");
    token.name = "cf-turnstile-response";
    token.type = "hidden";
    token.value = "mock-token";
    form.append(token);
    form.querySelector("#email-top").value = "reader@example.com";
    let captured = null;
    const original = window.fetch;
    window.fetch = async (url, init) => {
      const raw = init && init.body;
      let body = "";
      if (raw && typeof raw.forEach === "function") {
        const parts = [];
        raw.forEach((value, key) => parts.push(key + "=" + value));
        body = parts.join("&");
      } else {
        body = String(raw || "");
      }
      captured = { url: String(url), body };
      return new Response(JSON.stringify({ ok: true, message: "Check your email to confirm." }), {
        status: 200, headers: { "content-type": "application/json" },
      });
    };
    form.requestSubmit();
    for (let i = 0; i < 100 && form.querySelector("button[type=submit]").disabled; i++) await new Promise(r => setTimeout(r, 20));
    window.fetch = original;
    return captured;
  })()`);
  assert.ok(payload, "form submit fired");
  assert.match(payload.url, /\/api\/subscribe/);
  assert.match(payload.body, /email_address=reader@example.com/);
  assert.match(payload.body, /cadence=daily/);
  assert.match(payload.body, /tags\[\]=/);
  assert.doesNotMatch(payload.body, /item(?:s\[\])?=/);
  assert.match(payload.body, /cf-turnstile-response=mock-token/);
  const retained = () => evaluate(`({
    ids: JSON.parse(localStorage.getItem("sdw-draft-watchlist")).map(row => row.id),
    cadence: localStorage.getItem("sdw-draft-cadence"),
    manage: !!document.querySelector('.signup-status a[href="/api/email-prefs"]')
  })`);
  const saved = { ids: ["weeks-midnight-blue"], cadence: "daily", manage: true };
  assert.deepEqual(await retained(), saved, "tracker-only signup preserves draft and cadence");

  const result = await evaluate(`(async () => {
    const form = document.querySelector(".kit-signup-form");
    const token = form.querySelector("[name=cf-turnstile-response]");
    const email = form.querySelector("#email-top");
    const status = form.querySelector(".signup-status");
    const sent = [];
    const original = window.fetch;
    let finish;
    window.fetch = (url, init) => {
      sent.push([...init.body.entries()]);
      return new Promise(resolve => {
        finish = () => resolve(Response.json({ok:true, rejoin:true, message:"Check your inbox."}));
      });
    };
    const wait = async (ready = () => !form.querySelector("button[type=submit]").disabled) => {
      const deadline = Date.now() + 15000;
      while (!ready()) {
        if (Date.now() > deadline) throw new Error("Timed out waiting for signup: " + status.textContent);
        await new Promise(r => setTimeout(r, 20));
      }
    };
    form.querySelector(".draft-scope-use").click();
    email.value = "reader@example.com";
    token.value = "";
    form.requestSubmit();
    email.value = "updated@example.com";
    token.value = "late-token";
    await wait();
    const cancelled = { count:sent.length, message:status.textContent, email:email.value };
    token.value = "";
    form.requestSubmit();
    await wait();
    const timeout = { count:sent.length, message:status.textContent, email:email.value, link:status.querySelector("a").href };
    form.requestSubmit();
    token.value = "fresh-token";
    await wait(() => finish);
    finish();
    await wait();
    const success = { email:email.value, draft:localStorage.getItem("sdw-draft-watchlist"),
      manage: !!status.querySelector('a[href="/api/email-prefs"]'),
      rejoin: !!status.querySelector('a[href="https://stationery-drop-watch.kit.com/ada05fa216"]') };
    form.querySelector(".draft-scope-use").click();
    email.value = "first@example.com";
    token.value = "second-token";
    form.requestSubmit();
    email.value = "later@example.com";
    document.querySelector('[data-alert-item]:not([data-alert-item="weeks-midnight-blue"])').click();
    finish();
    await wait();
    window.fetch = original;
    return { cancelled, timeout, success, sent, editedEmail:email.value, message:status.textContent };
  })()`);
  assert.equal(result.cancelled.count, 0);
  assert.match(result.cancelled.message, /Nothing was sent/);
  assert.equal(result.cancelled.email, "updated@example.com");
  assert.equal(result.timeout.count, 0);
  assert.match(result.timeout.message, /retry/);
  assert.equal(result.timeout.email, "updated@example.com");
  assert.equal(result.timeout.link, "https://stationery-drop-watch.kit.com/ada05fa216");
  assert.equal(result.sent.length, 2);
  for (const fields of result.sent) {
    assert.deepEqual(fields.filter(([key]) => key === "items[]"), [["items[]", "weeks-midnight-blue"]]);
    assert.equal(Object.fromEntries(fields).cadence, "instant");
    assert.equal(Object.fromEntries(fields)["tags[]"], undefined);
  }
  assert.equal(Object.fromEntries(result.sent[0])["cf-turnstile-response"], "fresh-token");
  assert.equal(Object.fromEntries(result.sent[1]).email_address, "first@example.com");
  assert.deepEqual(JSON.parse(result.success.draft).map(row => row.id), saved.ids);
  assert.ok(result.success.manage && result.success.rejoin && !result.success.email);
  assert.equal(result.editedEmail, "later@example.com");
  assert.match(result.message, /later edits/);
  const edited = await retained();
  assert.equal(edited.ids.length, 2);
  assert.equal(edited.cadence, "daily");
  await evaluate(`localStorage.removeItem("sdw-draft-watchlist");
    window.dispatchEvent(new StorageEvent("storage", { key:"sdw-draft-watchlist" }))`);
  assert.equal(await evaluate('document.querySelector(".signup-draft-badge").hidden'), true);

  for (const pagePath of pages) {
    for (const [width, height] of views) {
      await setViewport(width, height);
      await evaluate(`localStorage.removeItem("sdw-draft-watchlist"); localStorage.removeItem("sdw-draft-cadence");`);
      await goto(origin + pagePath);
      let view = await signupState();
      assert.equal(view.open, false, `${pagePath} collapsed at ${width}x${height}`);
      assert.ok(view.scrollWidth <= width, `${pagePath} collapsed scrollWidth ${view.scrollWidth} > ${width}`);
      assert.ok(view.stripRight <= width, `${pagePath} collapsed strip right ${view.stripRight} > ${width}`);
      await evaluate(`document.querySelector(".signup-disclosure-summary").click()`);
      await evaluate("new Promise((r) => setTimeout(r, 50))");
      view = await signupState();
      assert.equal(view.open, true, `${pagePath} expanded at ${width}x${height}`);
      assert.ok(view.scrollWidth <= width, `${pagePath} expanded scrollWidth ${view.scrollWidth} > ${width}`);
      assert.ok(view.stripRight <= width, `${pagePath} expanded strip right ${view.stripRight} > ${width}`);
      assert.ok(view.childRights.every((right) => right <= width + 0.5), `${pagePath} expanded child right overflow at ${width}: ${Math.max(...view.childRights)}`);
      assert.equal(view.termsVisible, true, `${pagePath} Terms/Privacy stay visible when expanded`);
      if (width <= 520) {
        const notes = await evaluate(`(() => {
          const options = document.querySelector(".strip-cadence-options");
          const or = options.getBoundingClientRect();
          return [...document.querySelectorAll(".signup-strip .strip-radio-desc")].map((el) => {
            const cs = getComputedStyle(el);
            const r = el.getBoundingClientRect();
            const radio = el.closest(".strip-radio").getBoundingClientRect();
            return {
              text: el.textContent,
              display: cs.display,
              visible: cs.display !== "none" && r.width > 0 && r.height > 0,
              overflowX: el.scrollWidth > el.clientWidth + 1,
              clipped: r.right > radio.right + 0.5 || r.left < radio.left - 0.5 || r.bottom > radio.bottom + 0.5 || r.right > or.right + 0.5 || r.left < or.left - 0.5,
            };
          });
        })()`);
        assert.equal(notes.length, 2, `${pagePath} shows both cadence notes at ${width}`);
        assert.deepEqual(notes.map((n) => n.text), [
          "Every restock, right away",
          "One evening email on days your trackers have restocks",
        ]);
        for (const note of notes) {
          assert.equal(note.display === "none", false, `${pagePath} cadence note hidden at ${width}: ${note.text}`);
          assert.equal(note.visible, true, `${pagePath} cadence note not visible at ${width}: ${note.text}`);
          assert.equal(note.overflowX, false, `${pagePath} cadence note overflow at ${width}: ${note.text}`);
          assert.equal(note.clipped, false, `${pagePath} cadence note clipped at ${width}: ${note.text}`);
        }
      }
      if (width >= 361 && width <= 420) {
        const fit = await evaluate(`(() => {
          const input = document.querySelector(".signup-email-row input[type=email]");
          const btn = document.querySelector(".signup-email-row button[type=submit]");
          const cs = getComputedStyle(input);
          const pad = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight);
          const canvas = document.createElement("canvas");
          const ctx = canvas.getContext("2d");
          ctx.font = cs.font;
          const placeholderWidth = ctx.measureText(input.getAttribute("placeholder") || "you@example.com").width;
          return {
            inner: input.clientWidth - pad,
            placeholderWidth,
            buttonWidth: btn.getBoundingClientRect().width,
            inputWidth: input.getBoundingClientRect().width,
            stacked: getComputedStyle(document.querySelector(".signup-email-row")).flexDirection === "column",
          };
        })()`);
        assert.equal(fit.stacked, false, `${pagePath} email row stays side-by-side at ${width}`);
        assert.ok(fit.inner >= fit.placeholderWidth, `${pagePath} placeholder clipped at ${width}: inner ${fit.inner} < ${fit.placeholderWidth}`);
        assert.ok(fit.buttonWidth < fit.inputWidth, `${pagePath} Notify me wider than email at ${width}: ${fit.buttonWidth} >= ${fit.inputWidth}`);
      }
    }
  }

  // A watchlist must remain usable in this page even when it cannot be saved.
  await setViewport(390, 844);
  for (const blocked of ["getItem", "setItem", "silent"]) {
    await evaluate("localStorage.clear()");
    await goto(origin + "/hobonichi-weeks-2027/bow-tie-sheep-sheep-sheep/");
    const draft = await evaluate(`(() => {
      const method = "${blocked}";
      if (method === "silent") Storage.prototype.setItem = () => {};
      else Storage.prototype[method] = () => { throw new DOMException("Storage blocked"); };
      const form = document.querySelector(".kit-signup-form");
      const btn = document.querySelector("[data-alert-item]");
      const daily = form.querySelector("input[value=daily]");
      daily.click();
      btn.click();
      // A restored page or a notification from another tab must not discard the draft.
      window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
      window.dispatchEvent(new StorageEvent("storage", { key:"sdw-draft-watchlist" }));
      const note = form.querySelector(".draft-storage-notice");
      const result = {
        warning: note && note.offsetHeight > 0 && note.getAttribute("role") === "status" && note.textContent,
        near: btn.parentElement.querySelector(".watch-confirm")?.textContent,
        name: btn.getAttribute("aria-label"),
        ready: new FormData(form).get("items[]") === btn.dataset.alertItem,
        fits: document.documentElement.scrollWidth <= innerWidth
      };
      form.querySelector(".draft-scope-tracker").click();
      result.daily = daily.checked && !daily.disabled;
      result.temporary = form.querySelector(".draft-scope-use").textContent;
      form.querySelector(".draft-scope-use").click();
      result.restored = new FormData(form).get("items[]") === btn.dataset.alertItem;
      return result;
    })()`);
    assert.match(draft.warning, /only on this page/, blocked);
    assert.equal(draft.near, draft.warning, blocked);
    assert.match(draft.name, /^In this draft/, blocked);
    assert.doesNotMatch(draft.temporary, /saved/i, blocked);
    assert.ok(draft.ready && draft.fits && draft.daily && draft.restored, JSON.stringify(draft));
  }
  // A previous saved version can still exist when a removal fails.
  await goto(origin + "/hobonichi-weeks-2027/bow-tie-sheep-sheep-sheep/");
  const removed = await evaluate(`(() => {
    const btn = document.querySelector("[data-alert-item]");
    btn.click();
    const remove = Storage.prototype.removeItem;
    Storage.prototype.removeItem = () => { throw new DOMException("Storage blocked"); };
    document.querySelector(".watch-remove-inline").click();
    const warning = document.querySelector(".draft-storage-notice");
    const text = warning.offsetHeight && warning.textContent;
    const kept = localStorage.getItem("sdw-draft-watchlist");
    Storage.prototype.removeItem = remove;
    btn.click();
    return { text, kept: !!kept, recovered: warning.hidden && btn.textContent === "On watchlist" };
  })()`);
  assert.match(removed.text, /earlier draft may return/);
  assert.ok(removed.kept && removed.recovered);
  await evaluate("localStorage.clear()");

  // A regular page-width check misses content cut off by a fixed-width table.
  await goto(origin + "/where-to-buy-hobonichi-2027/");
  await evaluate(`document.querySelector(".wtb-items li").insertAdjacentHTML("beforeend",
    '<span class="badge gone_confirmed">Listing unavailable · under review</span>')`);
  for (const width of [320, 360, 390, 430]) {
    await setViewport(width, 844);
    for (const size of [100, 200]) {
      await evaluate(`document.documentElement.style.fontSize = "${size}%"`);
      assert.ok(await evaluate(`[...document.querySelectorAll(".wtb-items .badge, .wtb-items .more-info")].every(b => {
        const rect = b.getBoundingClientRect();
        const text = document.createRange();
        text.selectNodeContents(b);
        const cell = b.closest("td").getBoundingClientRect();
        const words = text.getBoundingClientRect();
        return rect.width > 0 && rect.right <= cell.right + 1 &&
          words.left >= cell.left - 1 && words.right <= cell.right + 1;
      })`), "guide label clipped at " + width + " and text size " + size + "%");
    }
  }
  await setViewport(390, 844);
  for (const path of ["/", "/best-dot-grid-journals/", "/dot-grid-journal-restock-tracker/",
      "/shop/reading-journal/", "/hobonichi-japanese-edition-for-english-speakers/"]) {
    await goto(origin + path);
    const fits = await evaluate(`(async () => {
      document.documentElement.style.fontSize = "200%";
      for (const d of document.querySelectorAll("main details")) d.open = true;
      await document.fonts.ready;
      return document.documentElement.scrollWidth <= innerWidth;
    })()`);
    assert.ok(fits, path + " overflowed with enlarged text");
  }

  console.log("signup_bar_browser_test ok");
} finally {
  try { ws && ws.close(); } catch (_) {}
  try { chrome.kill("SIGKILL"); } catch (_) {}
  server.close();
}
