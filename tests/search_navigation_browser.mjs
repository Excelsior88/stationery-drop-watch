/** Exercise the rebuilt homepage and trackers without contacting shops or production. */
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";

const puppeteer = createRequire(import.meta.url)("puppeteer-core");
const site = path.resolve("site");
const origin = "https://search.test";
const index = JSON.parse(readFileSync(path.join(site, "data/search-index.json"), "utf8"));
const mime = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
  ".woff2": "font/woff2", ".json": "application/json", ".svg": "image/svg+xml" };
const browser = await puppeteer.launch({
  executablePath: process.env.CHROME, headless: true, pipe: true, args: ["--no-sandbox", "--disable-gpu"],
});
try {
  const page = await browser.newPage();
  const errors = [];
  let offline = false;
  page.on("pageerror", err => errors.push(err.message));
  page.setDefaultTimeout(8000);
  await page.setRequestInterception(true);
  page.on("request", req => {
    const url = new URL(req.url());
    const file = path.resolve(site, "." + url.pathname + (url.pathname.endsWith("/") ? "index.html" : ""));
    if (url.origin !== origin || !file.startsWith(site + path.sep) || !existsSync(file)) return req.abort();
    if (offline && url.pathname === "/data/search-index.json") return req.respond({ status: 503 });
    return req.respond({ contentType: mime[path.extname(file)] || "application/octet-stream", body: readFileSync(file) });
  });

  const open = async route => {
    await page.goto(origin + route);
    await page.evaluate(() => document.fonts.ready);
  };
  const checkLanding = async () => {
    await page.waitForFunction(() => document.activeElement.id === "listings-title");
    await page.evaluate(() => document.fonts.ready);
    const state = await page.evaluate(() => {
      const rect = sel => document.querySelector(sel).getBoundingClientRect();
      return {
        mast: rect(".masthead").bottom, title: rect("#listings-title").top,
        filters: rect("#filters").bottom, height: innerHeight, width: innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
      };
    });
    assert.ok(state.title >= state.mast && state.filters <= state.height, page.url() + JSON.stringify(state));
    assert.equal(state.scrollWidth, state.width, page.url());
  };
  const submit = async action => {
    await Promise.all([page.waitForNavigation(), action()]);
  };

  for (const width of [390, 1280]) {
    await page.setViewport({ width, height: 844 });
    await open("/");
    await page.type("#find-q", "weeks");
    await page.waitForSelector("#find-opt-7");
    assert.equal(await page.$eval("#find-count", el => el.textContent), "Showing 8 suggestions");
    await page.hover("#find-opt-0");
    await submit(() => width === 390 ? page.click("#find-form button[type=submit]") : page.keyboard.press("Enter"));
    assert.equal(page.url(), origin + index.trackers.h.u + "?q=weeks#tracker");
    await page.waitForSelector("#rows article.compare");
    await checkLanding();
    const results = await page.evaluate(() => ({
      query: document.querySelector("#f-q").value, title: document.querySelector("#listings-title").textContent,
      count: document.querySelector("#count").textContent, products: document.querySelectorAll("#rows article.compare").length,
      first: document.querySelector("#rows article.compare").getBoundingClientRect().top,
      filters: document.querySelector("#filters").getBoundingClientRect().bottom,
    }));
    assert.equal(results.query, "weeks");
    assert.match(results.title, /weeks/);
    assert.ok(results.products > 8 && results.count.includes("in " + results.products + " products"), results.count);
    assert.ok(results.first >= results.filters && results.first < 844, JSON.stringify(results));
    await page.goBack();
    assert.equal(page.url(), origin + "/");
    await page.goForward();
    await page.waitForSelector("#rows article.compare");
    assert.equal(await page.$eval("#f-q", el => el.value), "weeks");
  }

  await page.setViewport({ width: 390, height: 844 });
  for (const key of ["h", "d", "e", "f", "t", "i"]) {
    await open(index.trackers[key].u);
    assert.ok(await page.$eval(".hero .listings-jump", el => el.getBoundingClientRect().bottom <= innerHeight), key);
    await page.click(".listings-jump");
    await checkLanding();
  }

  // Both the index and the listings must understand a category, even when
  // individual product names omit it or a shop name contains the same word.
  await page.setViewport({ width: 320, height: 640 });
  for (const [term, key] of [["ink", "i"], ["tomoe river", "t"], ["dot grid journal", "d"], ["notebooks", "e"]]) {
    await open("/");
    await page.type("#find-q", term);
    await page.waitForSelector("#find-opt-0");
    await submit(() => page.keyboard.press("Enter"));
    assert.equal(page.url(), origin + index.trackers[key].u + "?q=" + encodeURIComponent(term) + "#tracker");
    await checkLanding();
    assert.ok(await page.$("#tracker .group-sec:not([hidden])"), term);
  }

  // Keep this case independent of which shops restocked in the last few days.
  // A long status badge must stay readable without widening the tracker.
  await page.evaluate(() => {
    const card = document.createElement("section");
    card.className = "card";
    card.innerHTML = '<div class="restocks"><div class="feed-item"><span class="feed-now">now '
      + '<span class="badge gone_confirmed">Listing unavailable · under review</span></span></div></div>';
    document.querySelector("#tracker").before(card);
  });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);

  await open(index.trackers.h.u + "?q=weeks");
  await page.waitForSelector("#rows article.compare");
  await checkLanding();

  await open("/");
  await page.type("#find-q", "zebra mildliner");
  await page.keyboard.press("Enter");
  await page.waitForSelector("#find-actions", { visible: true });
  assert.match(await page.$eval("#find-count", el => el.textContent), /No matches/);
  assert.equal(page.url(), origin + "/");
  assert.equal(await page.$eval("#find-q", el => el.value), "zebra mildliner");
  await page.click("#find-actions a");
  await page.waitForFunction(() => document.activeElement.id === "trackers-h");
  await page.goBack();
  await page.click("#find-clear");
  assert.ok(await page.evaluate(() => document.activeElement.id === "find-q" && !document.activeElement.value));

  await page.type("#find-q", "starlight");
  await page.waitForSelector("#find-opt-0", { visible: true });
  const first = await page.$eval("#find-opt-0", el => el.href);
  await page.keyboard.press("ArrowDown");
  await submit(() => page.keyboard.press("Enter"));
  assert.equal(page.url(), first);

  await open("/");
  await page.type("#find-q", "atlas");
  await page.waitForSelector("#find-opt-0", { visible: true });
  await submit(() => page.click("#find-opt-0"));
  assert.match(page.url(), /\?store=atlas#tracker$/);
  await checkLanding();
  assert.match(await page.$eval("#listings-title", el => el.textContent), /Atlas/);

  offline = true;
  await open("/");
  await page.type("#find-q", "weeks");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.querySelector("#find-count").textContent.includes("temporarily unavailable"));
  assert.equal(page.url(), origin + "/");
  offline = false;
  await submit(() => page.click("#find-form button[type=submit]"));
  await checkLanding();
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
