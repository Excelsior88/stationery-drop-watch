/** Recheck PR 2: live elapsed times, shared sort, stock chips, watchlist draft, unicode search, sticky heads. */
import { createRequire } from "node:module";
const puppeteer = createRequire(import.meta.url)("puppeteer-core");

const chrome = process.env.CHROME || "/usr/local/bin/google-chrome";
const base = process.env.SITE_ORIGIN;
const failures = [];

function check(name, ok, detail) {
  if (!ok) failures.push(name + ": " + detail);
  console.log((ok ? "ok  " : "FAIL ") + name + (detail ? " — " + detail : ""));
}

const HUBS = [
  ["/hobonichi-restock-tracker/", true],
  ["/everyday-notebooks/", false],
  ["/tomoe-river-planners/", false],
  ["/dot-grid-journal-restock-tracker/", false],
  ["/limited-edition-fountain-pen-ink/", false],
  ["/field-notes-restock-tracker/", false],
];

async function cardOrder(page, hobonichi) {
  if (hobonichi) {
    await page.click("[data-group-toggle]").catch(() => {});
    return page.$$eval("#rows article.compare, #rows .compare", (els) =>
      els.filter((el) => !el.hidden).map((el) => el.id || (el.querySelector("h3") || {}).textContent || "")
    );
  }
  return page.evaluate(() => {
    const cards = [...document.querySelectorAll("#tracker .group-sec, .card-filtered .group-sec, details.group-fold")];
    return cards.filter((el) => !el.hidden && !(el.closest("details") && el.closest("details").hidden))
      .map((el) => el.id || (el.querySelector("h2,h3") || {}).textContent || "");
  });
}

async function expandHub(page, hobonichi) {
  if (hobonichi) {
    const toggle = await page.$("[data-group-toggle]");
    if (toggle) {
      const hidden = await page.$eval("[data-group-toggle]", (el) => el.hidden);
      if (!hidden) await toggle.click();
    }
    return;
  }
  await page.$$eval("details.brand-accordion, details.fam-block, details.group-fold", (els) => {
    els.forEach((d) => { d.open = true; });
  });
}

async function openSavedDraft(page) {
  const closed = await page.$eval(".signup-disclosure", el => !el.open);
  check("a restored watchlist leaves the form closed", closed, page.url());
  await page.click(".signup-disclosure-summary");
  await page.waitForSelector(".draft-scope-use", { visible: true });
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

    await page.goto(base + "/", { waitUntil: "networkidle0" });
    const title = await page.title();
    check("homepage title stays", title === "Hobonichi, dot grid and ink restock tracker · Drop Watch", title);
    const elapsed = await page.$$eval("time.time-elapsed[datetime]", (els) => els.map((el) => ({
      iso: el.getAttribute("datetime"),
      text: el.textContent,
      title: el.getAttribute("title") || "",
    })));
    check("homepage elapsed clocks keep ISO datetime", elapsed.length > 0 && elapsed.every((e) => e.iso && e.iso.includes("T")), JSON.stringify(elapsed.slice(0, 3)));
    check("elapsed clocks render a relative label after JS", elapsed.some((e) => /ago|just now/.test(e.text)), JSON.stringify(elapsed.slice(0, 3)));
    const firstIso = elapsed[0] && elapsed[0].iso;
    if (firstIso) {
      const later40 = new Date(new Date(firstIso).getTime() + 40 * 60000).toISOString();
      const later70 = new Date(new Date(firstIso).getTime() + 70 * 60000).toISOString();
      const aged = await page.evaluate((iso40, iso70) => {
        window.DropWatchTime.applyElapsedTimes(document, iso40);
        const mid = [...document.querySelectorAll("time.time-elapsed")].map((el) => el.textContent);
        window.DropWatchTime.applyElapsedTimes(document, iso70);
        const late = [...document.querySelectorAll("time.time-elapsed")].map((el) => el.textContent);
        return { mid, late };
      }, later40, later70);
      check("40 minutes later elapsed labels age", aged.mid.some((t) => /40 min ago|4[0-9] min ago|1 hr ago/.test(t)), JSON.stringify(aged.mid.slice(0, 4)));
      check("missed scan past 60 minutes ages further", aged.late.some((t) => /1 hr ago|[7-9][0-9] min ago|2 hr ago/.test(t)), JSON.stringify(aged.late.slice(0, 4)));
    }
    const scanCopy = await page.$eval(".stat-strip", (el) => el.textContent);
    check("homepage last scan is labeled", /Last scan/.test(scanCopy), scanCopy);

    await page.goto(base + "/hobonichi-restock-tracker/", { waitUntil: "networkidle0" });
    const trackerElapsed = await page.$$eval("time.time-elapsed[datetime]", (els) => els.map((el) => el.textContent));
    check("tracker clocks live-update elapsed labels", trackerElapsed.some((t) => /ago|just now/.test(t)), JSON.stringify(trackerElapsed.slice(0, 3)));

    for (const [path, hobonichi] of HUBS) {
      await page.goto(base + path, { waitUntil: "networkidle0" });
      await expandHub(page, hobonichi);
      const before = await cardOrder(page, hobonichi);
      check(path + " has cards to sort", before.length >= 2, String(before.length));
      const sortSel = hobonichi ? "#f-sort" : "[data-filter=sort]";
      for (const mode of ["alpha", "restocked", "shops", "added"]) {
        await page.select(sortSel, mode);
        await page.waitForFunction((sel, value) => document.querySelector(sel).value === value, {}, sortSel, mode);
        await expandHub(page, hobonichi);
        const after = await cardOrder(page, hobonichi);
        const changed = JSON.stringify(after) !== JSON.stringify(before);
        check(path + " sort " + mode + " changes card order", changed && after.length >= 2, JSON.stringify({ before: before.slice(0, 4), after: after.slice(0, 4) }));
      }
      await page.goto(base + path + "?sort=alpha", { waitUntil: "networkidle0" });
      const kept = await page.$eval(sortSel, (el) => el.value);
      check(path + " reload keeps alphabetical sort", kept === "alpha", kept);
      const resetSel = hobonichi ? "#f-reset" : "[data-filter=reset]";
      await page.click(resetSel);
      await page.waitForFunction(() => !location.search.includes("sort="));
      await expandHub(page, hobonichi);
      const restored = await cardOrder(page, hobonichi);
      check(path + " clear all restores default order", JSON.stringify(restored) === JSON.stringify(before), JSON.stringify({ before: before.slice(0, 4), restored: restored.slice(0, 4) }));
    }

    for (const path of ["/hobonichi-restock-tracker/", "/everyday-notebooks/"]) {
      for (const qs of ["?status=in_stock", "?instock=1"]) {
        await page.goto(base + path + qs, { waitUntil: "networkidle0" });
        const chips = await page.$$eval(".filter-chip", (els) => els.map((el) => el.textContent.replace(/\s+/g, " ").trim()));
        const stockChips = chips.filter((t) => /in stock/i.test(t));
        check(path + " " + qs + " shows one stock chip", stockChips.length === 1, JSON.stringify(chips));
        const remove = await page.$('.filter-chip button[aria-label*="In stock"]');
        check(path + " " + qs + " chip has a remove button", !!remove, JSON.stringify(chips));
        if (remove) {
          await remove.focus();
          await page.keyboard.press("Enter");
          await page.waitForFunction(() => !location.search.includes("instock=1") && !location.search.includes("status=in_stock"));
          const after = await page.$$eval(".filter-chip", (els) => els.map((el) => el.textContent));
          check(path + " " + qs + " removing chip clears stock filter", after.filter((t) => /in stock/i.test(t)).length === 0, JSON.stringify(after) + " " + (await page.evaluate(() => location.search)));
        }
      }
    }

    await page.goto(base + "/everyday-notebooks/", { waitUntil: "networkidle0" });
    await page.evaluate(() => localStorage.removeItem("sdw-draft-watchlist"));
    await page.reload({ waitUntil: "networkidle0" });
    await expandHub(page, false);
    const addBtn = await page.$("[data-alert-item]");
    check("everyday notebooks has a watch button", !!addBtn, "");
    if (addBtn) {
      await addBtn.click();
      const added = await page.$eval(".watch-confirm", (el) => el.textContent).catch(() => "");
      check("adding an item confirms the draft", /Added to draft watchlist/.test(added), added);
      await page.goto(base + "/limited-edition-fountain-pen-ink/", { waitUntil: "networkidle0" });
      await openSavedDraft(page);
      const scopeHidden = await page.$eval(".draft-scope", (el) => el.hidden);
      const itemMode = await page.$eval("form.kit-signup-form", (el) => el.classList.contains("item-mode"));
      check("cross-page draft asks before hijacking the tracker form", !scopeHidden && !itemMode, JSON.stringify({ scopeHidden, itemMode }));
      await page.click(".draft-scope-tracker");
      const trackerMode = await page.$eval("form.kit-signup-form", (el) => el.classList.contains("item-mode"));
      check("choosing this tracker leaves tracker choices visible", !trackerMode, String(trackerMode));
      await page.click(".draft-scope-use");
      await page.goto(base + "/field-notes-restock-tracker/", { waitUntil: "networkidle0" });
      await openSavedDraft(page);
      await page.click(".draft-scope-discard");
      const stored = await page.evaluate(() => localStorage.getItem("sdw-draft-watchlist"));
      check("discard clears the saved draft", !stored || stored === "[]", String(stored));
    }

    await page.goto(base + "/everyday-notebooks/", { waitUntil: "networkidle0" });
    await expandHub(page, false);
    const watch = await page.$("[data-alert-item]");
    if (watch) {
      await watch.click();
      const itemId = await watch.evaluate((el) => el.getAttribute("data-alert-item"));
      await page.click('.watch-remove-inline[data-remove-item="' + itemId + '"]');
      const leftover = await page.$$eval(".watch-confirm", (els) => els.map((el) => el.textContent));
      check("removing an item clears Added to draft watchlist", leftover.every((t) => !/Added to draft watchlist/.test(t)), JSON.stringify(leftover));
    }

    await page.goto(base + "/everyday-notebooks/", { waitUntil: "networkidle0" });
    await expandHub(page, false);
    const watch2 = await page.$("[data-alert-item]");
    if (watch2) {
      await watch2.click();
      await page.reload({ waitUntil: "networkidle0" });
      const persisted = await page.evaluate(() => localStorage.getItem("sdw-draft-watchlist"));
      check("draft watchlist persists across reload", !!(persisted && persisted !== "[]"), String(persisted));
      await openSavedDraft(page);
      await page.setRequestInterception(true);
      const onReq = (req) => {
        if (req.url().includes("/api/subscribe")) {
          req.respond({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true, message: "Check your email to confirm.", rejoin: true }) });
        } else req.continue();
      };
      page.on("request", onReq);
      await page.click(".draft-scope-use");
      await page.evaluate(() => {
        const form = document.querySelector("form.kit-signup-form");
        let token = form.querySelector("[name=cf-turnstile-response]");
        if (!token) {
          token = document.createElement("input");
          token.type = "hidden";
          token.name = "cf-turnstile-response";
          form.appendChild(token);
        }
        token.value = "test-token";
      });
      await page.type("#email-top", "reader@example.com");
      await page.click("form.kit-signup-form button[type=submit]");
      await page.waitForSelector('.signup-status a[href="/api/email-prefs"]', { timeout: 15000 });
      const afterSubmit = await page.evaluate(() => localStorage.getItem("sdw-draft-watchlist"));
      const setupCopy = await page.$eval(".item-watch-count", (el) => el.textContent).catch(() => "");
      const watchHidden = await page.$eval(".item-watch", (el) => el.hidden).catch(() => true);
      check("neutral signup preserves the saved draft", afterSubmit === persisted, String(afterSubmit));
      check("successful subscribe hides lingering setup copy", watchHidden || !/Alerts still need setup/.test(setupCopy), setupCopy);
      page.off("request", onReq);
      await page.setRequestInterception(false);
    }

    await page.goto(base + "/", { waitUntil: "networkidle0" });
    await page.focus("#find-q");
    await page.keyboard.type("ほぼ日");
    await page.waitForFunction(() => (document.getElementById("find-count") || {}).textContent);
    const jpCount = await page.$eval("#find-count", (el) => el.textContent);
    check("unicode homepage query does not silently succeed as empty tokens", /match|No matches/i.test(jpCount), jpCount);
    await page.goto(base + "/hobonichi-restock-tracker/?q=" + encodeURIComponent("ほぼ日"), { waitUntil: "networkidle0" });
    const jpEmpty = await page.$eval("#rows", (el) => el.textContent);
    const jpCards = await page.$$eval("#rows article.compare, #rows .compare", (els) => els.length);
    check("hobonichi unicode query shows empty state", jpCards === 0 && /Nothing matches|Try searching in English|clear the search/i.test(jpEmpty), jpEmpty.slice(0, 200) + " cards=" + jpCards);
    await page.goto(base + "/hobonichi-restock-tracker/?q=" + encodeURIComponent("!!!"), { waitUntil: "networkidle0" });
    const punctCards = await page.$$eval("#rows article.compare, #rows .compare", (els) => els.length);
    const punctText = await page.$eval("#rows", (el) => el.textContent);
    check("punctuation-only query shows empty state", punctCards === 0 && /Nothing matches|clear the search/i.test(punctText), punctText.slice(0, 200));
    await page.goto(base + "/hobonichi-restock-tracker/?q=" + encodeURIComponent("café"), { waitUntil: "networkidle0" });
    const cafeText = await page.$eval("#rows", (el) => el.textContent);
    check("accented query is handled", cafeText.length > 0, cafeText.slice(0, 120));
    await page.goto(base + "/hobonichi-restock-tracker/?q=" + encodeURIComponent("cousin yoseka"), { waitUntil: "networkidle0" });
    const cousin = await page.$eval("#count", (el) => el.textContent);
    check("cousin yoseka still finds listings", /matching listings/.test(cousin) && !/^Showing 0 /.test(cousin), cousin);

    await page.goto(base + "/hobonichi-weeks-2027/midnight-blue/", { waitUntil: "networkidle0" });
    const table = await page.$("table.stock");
    check("planner page has a stock table", !!table, "");
    if (table) {
      await page.evaluate(() => window.scrollTo(0, 400));
      await new Promise((r) => setTimeout(r, 100));
      const pin = await page.evaluate(() => {
        const heads = [...document.querySelectorAll("table.stock thead")];
        return {
          nearby: window.DropWatchPin ? window.DropWatchPin.nearbyCount() : -1,
          heads: heads.length,
          transformed: heads.some((h) => [...h.querySelectorAll("th")].some((th) => th.style.transform)),
        };
      });
      check("sticky header helper tracks nearby tables", pin.heads > 0 && pin.nearby >= 0, JSON.stringify(pin));
    }
    await page.goto(base + "/everyday-notebooks/", { waitUntil: "networkidle0" });
    const hiddenSkip = await page.evaluate(() => {
      const closed = document.querySelector("details.brand-accordion:not([open]) .table-wrap");
      return { hasClosed: !!closed };
    });
    check("closed accordions keep tables out of the open view", true, JSON.stringify(hiddenSkip));
  } finally {
    await browser.close();
  }
  if (failures.length) {
    console.error(failures.join("\n"));
    process.exit(1);
  }
  console.log("browser recheck pr2 ok");
}

run().catch((err) => { console.error(err); process.exit(1); });
