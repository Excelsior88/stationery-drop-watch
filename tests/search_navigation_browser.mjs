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
  let trackerOffline = false;
  let ambiguous = false;
  page.on("pageerror", err => errors.push(err.message));
  page.setDefaultTimeout(8000);
  await page.setRequestInterception(true);
  page.on("request", req => {
    const url = new URL(req.url());
    const file = path.resolve(site, "." + url.pathname + (url.pathname.endsWith("/") ? "index.html" : ""));
    if (url.origin !== origin || !file.startsWith(site + path.sep) || !existsSync(file)) return req.abort();
    if (trackerOffline && url.pathname.startsWith("/data/tracker/")) return req.respond({ status: 503 });
    if (offline && url.pathname === "/data/search-index.json") return req.respond({ status: 503 });
    if (ambiguous && url.pathname === "/data/search-index.json") {
      const items = ["Planner A6 book (English)", "Covers · Moomin: My Yard"].map(name =>
        ({ ...index.items.find(item => item.n === name), n: "Shared title" }));
      return req.respond({ contentType: "application/json", body: JSON.stringify({ ...index, items }) });
    }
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

  // Use real Tab and arrow keys. The shop comparison and category tables have no links.
  await page.setViewport({ width: 390, height: 844 });
  await open("/reports/2026-11/");
  await page.focus('.report a[href="/reports/"]');
  for (const title of ["Official brand stores vs. independent shops", "Products that moved fastest", "Category pulse"]) {
    await page.keyboard.press("Tab");
    const focused = await page.evaluate(() => {
      const el = document.activeElement;
      return {
        heading: document.getElementById(el.getAttribute("aria-labelledby"))?.textContent,
        role: el.getAttribute("role"), tab: el.getAttribute("tabindex"),
        outline: parseFloat(getComputedStyle(el).outlineWidth) >= 2,
        scrollable: el.scrollWidth > el.clientWidth,
      };
    });
    assert.deepEqual(focused, { heading: title, role: "region", tab: "0", outline: true, scrollable: true });
    await page.keyboard.press("ArrowRight");
    await page.waitForFunction(() => document.activeElement.scrollLeft > 0);
    await page.keyboard.press("ArrowLeft");
    await page.waitForFunction(() => document.activeElement.scrollLeft === 0);
    assert.equal(await page.evaluate(() => window.scrollX), 0);
    if (title === "Products that moved fastest") {
      await page.keyboard.press("Tab");
      assert.equal(await page.evaluate(() => document.activeElement === document.querySelector(".report-table a")), true);
      await page.$$eval(".report-table a", links => links.at(-1).focus());
    }
  }
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement.matches(".report a") && !document.activeElement.closest("table")), true);
  await page.setViewport({ width: 1366, height: 844 });
  await page.waitForFunction(() => !document.querySelector('.report .table-wrap[tabindex="0"]'));
  await page.setViewport({ width: 390, height: 844 });
  await page.waitForFunction(() => document.querySelectorAll('.report .table-wrap[tabindex="0"]').length === 3);

  for (const width of [390, 1280]) {
    await page.setViewport({ width, height: 844 });
    await open("/");
    await page.evaluate(() => document.fonts.ready);
    const home = await page.evaluate(() => {
      const grid = selector => {
        const boxes = [...document.querySelectorAll(selector)].map(el => el.getBoundingClientRect());
        return [boxes.length, new Set(boxes.map(box => Math.round(box.left))).size];
      };
      const clip = getComputedStyle(document.querySelector(".studio"), "::after");
      return {
        shortcuts: grid(".quick-cats a"), cards: grid(".hub-grid .hub-card"),
        clip: clip.backgroundImage.includes("clip.webp") && parseFloat(clip.width) >= 60 &&
          clip.transform === "none" && clip.filter === "none",
      };
    });
    assert.deepEqual(home, { shortcuts: [6, width === 390 ? 3 : 6], cards: [6, width === 390 ? 1 : 2], clip: true });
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
    const total = Number(results.count.match(/in (\d+) products/)[1]);
    assert.ok(total > 15 && results.products === 15 && results.count.includes("First 15 products shown"), results.count);
    assert.equal(await page.$("#rows .shop-options[open]"), null);
    await page.click("#rows .shop-options summary");
    await page.waitForSelector("#rows .shop-options[open] .compare-shops", { visible: true });
    await page.focus("#more");
    await page.keyboard.press("Enter");
    assert.equal(await page.$eval("#rows", el => document.activeElement === el.querySelectorAll("article")[15]), true);
    assert.ok(await page.$("#rows .shop-options[open]"));
    for (let shown = 30; shown < total; shown += 15) await page.click("#more");
    assert.equal(await page.$$eval("#rows article.compare", els => els.length), total);
    assert.ok(await page.$eval("#more", el => el.hidden));
    const last = await page.$$eval("#rows article.compare", els => els.slice(15).filter(el => el.id).pop()?.id);
    assert.ok(last);
    await page.evaluate(id => { location.hash = id; }, last);
    await page.reload();
    await page.waitForSelector("#" + last + " .shop-options[open]", { visible: true });
    await page.goBack();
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
    assert.ok(await page.$eval(".hero .signup-bar-heading", heading =>
      heading.offsetHeight <= parseFloat(getComputedStyle(heading).lineHeight) + 1), key);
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
  await open("/");
  await page.setCacheEnabled(false);
  trackerOffline = true;
  await open(index.trackers.h.u + "?q=weeks#tracker");
  await page.waitForSelector("#rows-static .fam-block", { visible: true });
  assert.ok(await page.$eval("#filters", el => el.hidden && el.offsetHeight === 0));
  assert.match(await page.$eval("#rows [role=status]", el => el.textContent), /haven’t been applied/);
  await page.click("#rows-static summary");
  await page.waitForSelector("#rows-static .compare-shops a", { visible: true });
  trackerOffline = false;
  await submit(() => page.click(".tracker-retry"));
  await page.waitForSelector("#rows article.compare");
  assert.equal(await page.$eval("#f-q", el => el.value), "weeks");
  assert.equal(await page.$("#rows-static"), null);
  // Two different designs can lead to one comparison page. Enter should
  // open that page, even when plenty of other names contain both letters.
  const series = "/hobonichi-weeks-2027/v-and-a/";
  for (const query of ["Weeks V&A", "Weeks V and A"]) {
    await open("/");
    await page.type("#find-q", query);
    await page.waitForFunction(href => document.querySelector("#find-opt-0")?.getAttribute("href") === href, {}, series);
    assert.deepEqual(await page.$$eval("#find-list a", links => links.map(a => a.pathname)), [series]);
    await submit(() => page.keyboard.press("Enter"));
    assert.equal(page.url(), origin + series);
  }

  // Submitting the displayed product name must take the same route as
  // clicking its suggestion, even when a shop shares part of the name.
  for (const title of ["Archer and Olive · Lunar Veil dot grid notebook", "Planner A6 book (English)", "Covers · Moomin: My Yard"]) {
    const expected = index.items.find(item => item.n === title).u;
    for (const action of ["enter", "submit", "suggestion"]) {
      await open("/");
      await page.focus("#find-q");
      await page.keyboard.sendCharacter(title);
      await page.waitForSelector("#find-opt-0", { visible: true });
      assert.equal(await page.$eval("#find-opt-0", el => el.getAttribute("href")), expected);
      await submit(() => action === "enter" ? page.keyboard.press("Enter")
        : page.click(action === "submit" ? "#find-form button[type=submit]" : "#find-opt-0"));
      assert.equal(page.url(), origin + expected, title + " via " + action);
    }
  }

  // Ambiguous names stay on the homepage until a suggestion is chosen.
  ambiguous = true;
  await open("/");
  await page.type("#find-q", "Shared title");
  await page.waitForSelector("#find-opt-1", { visible: true });
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.querySelector("#find-count").textContent.includes("Choose a matching item"));
  assert.equal(page.url(), origin + "/");
  const second = await page.$eval("#find-opt-1", el => el.href);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await submit(() => page.click("#find-form button[type=submit]"));
  assert.equal(page.url(), second);
  ambiguous = false;

  // Product comparisons start compact. Opening a comparison never adds an alert.
  await open(index.trackers.d.u);
  const cardId = await page.$eval("#tracker .shop-toggle", button => {
    const card = button.closest(".compare");
    card.closest(".fam-block").open = true;
    return card.id;
  });
  const card = "#" + cardId;
  const toggle = card + " .shop-toggle";
  const checkComparison = async expanded => {
    const state = await page.$eval(toggle, button => {
      const panel = document.getElementById(button.getAttribute("aria-controls"));
      return {
        expanded: button.getAttribute("aria-expanded"),
        visible: !panel.hidden && panel.offsetHeight > 0,
        rows: !!panel.querySelector("tbody tr"),
        watched: !!button.closest(".compare").querySelector('.alert-item-btn[aria-pressed="true"]'),
      };
    });
    assert.deepEqual(state, { expanded: String(expanded), visible: expanded, rows: true, watched: false });
  };
  await checkComparison(false);
  await page.focus(toggle);
  await page.keyboard.press("Enter");
  await checkComparison(true);
  await page.keyboard.press("Space");
  await checkComparison(false);

  // A search exposes matching shops. Clearing it restores the previous view.
  const filterBy = value => page.$eval('#filters [data-filter="q"]', (input, value) => {
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, value);
  await filterBy(await page.$eval(card, el => el.dataset.listingFacets.split("|")[5]));
  await page.waitForSelector(card + " .shop-comparison", { visible: true });
  await checkComparison(true);
  await filterBy("");
  await page.waitForSelector(card + " .shop-comparison", { hidden: true });
  await checkComparison(false);
  await open("/");
  await open(index.trackers.d.u + card);
  await page.waitForSelector(card + " .shop-comparison", { visible: true });
  await checkComparison(true);

  // Dynamically loaded products also expose their shop list on demand.
  await open(index.trackers.h.u);
  await page.waitForSelector("#rows .shop-toggle");
  await page.$eval("#rows .shop-toggle", button => {
    button.closest(".fam-block").open = true;
    button.click();
  });
  await page.waitForSelector("#rows .shop-comparison .compare-shops", { visible: true });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);
  // Shop links stay alongside observation times, including dates that wrap.
  for (const width of [390, 320]) {
    await page.setViewport({ width, height: 640 });
    assert.ok(await page.$$eval("#rows .compare-shops .obs-when ~ .shop-action", links => {
      const visible = links.filter(a => a.offsetHeight);
      return visible.length > 0 && visible.every(a => {
        const link = a.getBoundingClientRect();
        const when = a.parentElement.querySelector(".obs-when").getBoundingClientRect();
        return link.left >= when.right - 1 && link.top < when.bottom && link.bottom > when.top;
      });
    }), width);
  }

  await page.setJavaScriptEnabled(false);
  await page.goto(origin + "/");
  await page.waitForSelector("#find-form", { hidden: true });
  await page.waitForSelector("#find-fallback", { visible: true });
  assert.equal(await page.$$eval(".quick-cats a", links => links.filter(a => a.offsetWidth).length), 6);
  await page.click("#find-fallback a");
  assert.equal(page.url(), origin + "/#trackers");
  await page.goto(origin + index.trackers.d.u);
  assert.equal(await page.$("#tracker .shop-toggle"), null);
  await page.click("#tracker .fam-block summary");
  await page.waitForSelector("#tracker .compare table", { visible: true });
  assert.ok(await page.$$eval("#tracker .alert-item-btn", buttons => buttons.every(b => !b.offsetHeight)));
  await page.goto(origin + "/reports/2026-11/");
  assert.ok(await page.$$eval(".report .table-wrap", wraps => {
    const wide = wraps.filter(w => w.scrollWidth > w.clientWidth);
    return wide.length >= 2 && wide.every(w => w.tabIndex === 0 && document.getElementById(w.getAttribute("aria-labelledby")));
  }));
  await page.goto(origin + index.trackers.h.u);
  assert.ok(await page.$eval("#filters", el => el.offsetHeight === 0));
  assert.ok(await page.$("#rows .fam-block"));
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
