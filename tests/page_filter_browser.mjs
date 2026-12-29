/** Drive the real shop-list and tracker filters in Chrome. The fixture is synthetic. */
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import assert from "node:assert/strict";
const puppeteer = createRequire(import.meta.url)("puppeteer-core");

const chrome = [
  process.env.CHROME,
  "/usr/local/bin/google-chrome",
  "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
].filter(Boolean).find((candidate) => existsSync(candidate))
  || process.env.CHROME
  || "/usr/local/bin/google-chrome";
const base = process.env.FIXTURE_ORIGIN;
const failures = [];

function check(name, ok, detail) {
  if (!ok) failures.push(name + ": " + detail);
  console.log((ok ? "ok  " : "FAIL ") + name + (detail ? " — " + detail : ""));
}

async function rows(page, sel) {
  return page.evaluate((sel) => [...document.querySelectorAll(sel)].map(tr => ({
    hidden: tr.hidden,
    store: tr.getAttribute("data-store"),
    status: tr.getAttribute("data-status"),
    text: tr.textContent.replace(/\s+/g, " ").trim(),
  })), sel);
}

async function checkAvailability(page, path, status, shortcut, reset) {
  await page.goto(base + path);
  const expect = async (value, query) => {
    await page.waitForFunction(q => location.search === q, {}, query);
    assert.equal(await page.$eval(status, el => el.value), value, path);
    assert.equal(await page.$eval(shortcut, el => el.checked), value === "in_stock", path);
    assert.equal((await page.$$(".filter-chip")).length, value ? 1 : 0, path);
  };
  await page.select(status, "sold_out");
  await expect("sold_out", "?status=sold_out");
  await page.click(shortcut);
  await expect("in_stock", "?instock=1");
  await page.goBack();
  await expect("sold_out", "?status=sold_out");
  await page.goForward();
  await expect("in_stock", "?instock=1");
  await page.select(status, "sold_out");
  await expect("sold_out", "?status=sold_out");
  await page.select(status, "in_stock");
  await expect("in_stock", "?instock=1");
  await page.select(status, "");
  await expect("", "");
  await page.click(shortcut);
  await expect("in_stock", "?instock=1");
  await page.click(shortcut);
  await expect("", "");
  await page.goto(base + path + "?status=sold_out&instock=1");
  await expect("in_stock", "?instock=1");
  await page.reload();
  await expect("in_stock", "?instock=1");
  await page.click(".filter-chip button");
  await expect("", "");
  await page.goto(base + path + "?status=in_stock");
  await expect("in_stock", "?instock=1");
  await page.click(reset);
  await expect("", "");
}

async function checkShopFolds(page, width) {
  await page.setViewport({ width, height: 844 });
  await page.goto(base + "/folds.html");
  assert.equal(await page.$("[data-filter=sort]"), null);
  const store = "[data-filter=store]";
  const openPanel = async () => {
    if (width < 900) await page.click(".filter-panel-toggle");
  };
  await openPanel();
  for (const [id, label] of [
    ["atlas", "1 sold-out listing"],
    ["shop6", "1 shop with stock"],
    ["paper", "1 shop you can check directly"],
  ]) {
    await page.select(store, id);
    await page.waitForFunction(id => location.search === "?store=" + id, {}, id);
    const state = await page.evaluate(() => ({
      rows: [...document.querySelectorAll("tbody tr")].filter(tr => tr.getClientRects().length).map(tr => tr.dataset.store),
      tables: document.querySelectorAll("[data-shop-table]:not([hidden])").length,
      labels: [...document.querySelectorAll(".row-fold:not([hidden]) summary")].map(el => el.textContent),
      count: [...document.querySelectorAll("[data-filter-match], .page-match")].filter(el => el.getClientRects().length).map(el => el.textContent),
    }));
    assert.deepEqual(state, { rows: [id], tables: 1, labels: [label], count: ["1 of 10 listings"] });
  }
  await page.click("[data-filter=instock]");
  await page.waitForSelector(".card-empty", { visible: true });
  assert.equal((await page.$$("[data-shop-table]:not([hidden]), .row-fold:not([hidden])")).length, 0);
  await page.click("[data-filter=reset]");
  await page.waitForFunction(() => !location.search);
  assert.equal((await page.$$(".row-fold:not([hidden])")).length, 3);
  assert.equal((await page.$$(".row-fold[open]")).length, 0);
  assert.equal(await page.$eval('[data-rows="sold"] summary', el => el.textContent), "Show 2 sold-out listings");
  assert.equal(await page.$eval("[data-filter-match]", el => el.textContent), "10 of 10 listings");
  await page.$eval('[data-rows="direct"]', fold => { fold.open = true; });
  await page.select(store, "atlas");
  await page.waitForFunction(() => location.search === "?store=atlas");
  await page.click(".filter-chip button");
  await page.waitForFunction(() => !location.search);
  assert.equal(await page.$eval('[data-rows="direct"]', fold => fold.open), true);
}

async function run() {
  const browser = await puppeteer.launch({
    executablePath: chrome,
    headless: true,
    args: ["--no-sandbox", "--disable-gpu"],
  });
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 1280, height: 900 });
    await page.goto(base + "/list.html", { waitUntil: "networkidle0" });

    let state = await rows(page, "#stock tbody tr");
    check("list starts with every shop", state.length === 3 && state.every(r => !r.hidden), JSON.stringify(state));

    await page.focus("[data-filter=q]");
    await page.keyboard.type("sage");
    await page.waitForFunction(() => location.search.includes("q=sage"));
    state = await rows(page, "#stock tbody tr");
    check("search keeps the matching shop", state.filter(r => !r.hidden).length === 1 && state.find(r => !r.hidden).text.includes("Sage"), JSON.stringify(state));
    check("search writes the URL", (await page.evaluate(() => location.search)).includes("q=sage"), await page.evaluate(() => location.search));

    await page.select("[data-filter=status]", "sold_out");
    await page.waitForFunction(() => location.search.includes("status=sold_out"));
    state = await rows(page, "#stock tbody tr");
    check("status and search together can match nothing", state.every(r => r.hidden), JSON.stringify(state));
    check("empty note is visible", await page.$eval(".card-empty", el => !el.hidden), "");

    await page.click("[data-filter=reset]");
    await page.waitForFunction(() => !location.search);
    state = await rows(page, "#stock tbody tr");
    check("reset shows every shop", state.every(r => !r.hidden) && state.length === 3, JSON.stringify(state));

    await page.select("[data-filter=country]", "CA");
    await page.waitForFunction(() => location.search.includes("country=CA"));
    state = await rows(page, "#stock tbody tr");
    const ca = state.filter(r => !r.hidden);
    check("country filter keeps the Canadian shop", ca.length === 1 && ca[0].text.includes("Paper Mouse"), JSON.stringify(state));
    check("country writes the URL", (await page.evaluate(() => location.search)).includes("country=CA"), await page.evaluate(() => location.search));

    await page.select("[data-filter=status]", "sold_out");
    await page.waitForFunction(() => location.search.includes("status=sold_out") && location.search.includes("country=CA"));
    state = await rows(page, "#stock tbody tr");
    check("country and status together can match nothing", state.every(r => r.hidden), JSON.stringify(state));
    check("empty note is visible after country+status", await page.$eval(".card-empty", el => !el.hidden), "");

    await page.click("[data-filter=reset]");
    await page.waitForFunction(() => !location.search);
    state = await rows(page, "#stock tbody tr");
    check("reset clears the country filter", state.every(r => !r.hidden) && state.length === 3, JSON.stringify(state));

    await page.goBack();
    await page.waitForFunction(() => location.search.includes("status=sold_out"));
    state = await rows(page, "#stock tbody tr");
    check("back restores the empty filter", state.every(r => r.hidden), await page.evaluate(() => location.search));

    await page.goto(base + "/tracker.html", { waitUntil: "networkidle0" });
    await page.select("#f-status", "in_stock");
    await page.waitForFunction(() => location.search.includes("status=in_stock") || location.search.includes("instock=1"));
    const count = await page.$eval("#count", el => el.textContent);
    check("tracker status filter counts the in-stock row", count === "1 matching listing in 1 product", count);
    await page.focus("#f-q");
    await page.keyboard.type("no-such-notebook");
    await page.waitForFunction(() => document.querySelector(".empty-row"));
    check("tracker search empty state", !!(await page.$(".empty-row")), await page.$eval("#rows", el => el.textContent));
    await page.click("#f-reset");
    await page.waitForFunction(() => !location.search);
    check("tracker reset clears the URL", (await page.evaluate(() => location.search)) === "", await page.evaluate(() => location.search));

    await page.select("#f-country", "CA");
    await page.waitForFunction(() => location.search.includes("country=CA"));
    const caCount = await page.$eval("#count", el => el.textContent);
    check("tracker country filter counts the Canadian row", caCount === "1 matching listing in 1 product", caCount);
    await page.click("#f-reset");
    await page.waitForFunction(() => !location.search);

    await page.goto(base + "/fam.html", { waitUntil: "networkidle0" });
    const closed = await page.$$eval("details.fam-block", (els) => els.map((d) => ({ name: d.querySelector(".fam-name").textContent, open: d.open, meta: d.querySelector(".fam-meta").textContent })));
    check("families start collapsed with a stock count", closed.length === 2 && closed.every((d) => !d.open && /listings in stock/.test(d.meta)) && closed.some((d) => d.name === "Original A6"), JSON.stringify(closed));
    await page.focus("#f-q");
    await page.keyboard.type("Weeks");
    await page.waitForFunction(() => document.querySelectorAll("details.fam-block").length === 1 && document.querySelector("details.fam-block").open);
    check("search expands only the matching family", true, "");
    await page.click("#f-reset");
    await page.waitForFunction(() => document.querySelectorAll("details.fam-block").length === 2 && [...document.querySelectorAll("details.fam-block")].every((d) => !d.open));
    check("reset collapses every family", true, "");
    const toggle = await page.$eval("[data-group-toggle]", el => ({ hidden: el.hidden, text: el.textContent }));
    check("expand-all is visible when families are collapsed", !toggle.hidden && toggle.text === "Expand all", JSON.stringify(toggle));
    await page.click("[data-group-toggle]");
    const expanded = await page.$$eval("details.fam-block", (els) => els.map((d) => d.open));
    const afterExpand = await page.$eval("[data-group-toggle]", el => el.textContent);
    check("expand-all opens every family", expanded.length === 2 && expanded.every(Boolean) && afterExpand === "Collapse all", JSON.stringify({ expanded, afterExpand }));
    await page.click("[data-group-toggle]");
    const collapsed = await page.$$eval("details.fam-block", (els) => els.map((d) => d.open));
    const afterCollapse = await page.$eval("[data-group-toggle]", el => el.textContent);
    check("collapse-all closes every family", collapsed.length === 2 && collapsed.every(open => !open) && afterCollapse === "Expand all", JSON.stringify({ collapsed, afterCollapse }));
    await page.goto(base + "/fam.html#original-a6-en", { waitUntil: "networkidle0" });
    const linked = await page.$eval("#original-a6", (d) => d.open && d.contains(document.getElementById("original-a6-en")));
    check("a link inside a family opens that family", linked, "");
    await checkAvailability(page, "/folds.html", "[data-filter=status]", "[data-filter=instock]", "[data-filter=reset]");
    await checkAvailability(page, "/tracker.html", "#f-status", "#f-instock", "#f-reset");
    await checkShopFolds(page, 1280);
    await checkShopFolds(page, 390);
  } finally {
    await browser.close();
  }
  if (failures.length) {
    console.error(failures.join("\n"));
    process.exit(1);
  }
  console.log("browser page filters ok");
}

run().catch(err => { console.error(err); process.exit(1); });
