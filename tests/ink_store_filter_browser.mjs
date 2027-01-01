/** R1: ink tracker store+status filters must follow per-listing availability. */
import { createRequire } from "node:module";
const puppeteer = createRequire(import.meta.url)("puppeteer-core");

const chrome = process.env.CHROME || "/usr/local/bin/google-chrome";
const base = process.env.SITE_ORIGIN;
const failures = [];

function check(name, ok, detail) {
  if (!ok) failures.push(name + ": " + detail);
  console.log((ok ? "ok  " : "FAIL ") + name + (detail ? " — " + detail : ""));
}

function parseFacets(raw) {
  if (!raw) return [];
  return raw.split(";;").filter(Boolean).map((row) => {
    const p = row.split("|");
    return { s: p[0] || "", st: p[1] || "" };
  });
}

async function snapshot(page) {
  return page.evaluate(() => {
    const cards = [...document.querySelectorAll(".ink-card")].map((card) => ({
      id: card.id,
      hidden: card.hidden || !!(card.closest("details") && card.closest("details").hidden),
      facets: card.getAttribute("data-listing-facets") || "",
    }));
    const note = document.getElementById("ink-store-note");
    const empty = document.querySelector(".card-empty");
    return {
      cards,
      shown: cards.filter((c) => !c.hidden).map((c) => c.id).sort(),
      noteHidden: !note || note.hidden,
      noteText: note ? note.textContent.trim() : "",
      emptyHidden: !empty || empty.hidden,
      search: location.search,
    };
  });
}

function expectedShown(cards, store, status) {
  return cards
    .filter((card) => parseFacets(card.facets).some((l) => (!store || l.s === store) && (!status || l.st === status)))
    .map((card) => card.id)
    .sort();
}

async function applyStoreStatus(page, store) {
  await page.select("[data-filter=store]", store);
  await page.select("[data-filter=status]", "in_stock");
  await page.waitForFunction(
    (sid) => location.search.includes("store=" + sid) && (location.search.includes("status=in_stock") || location.search.includes("instock=1")),
    {},
    store,
  );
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
    await page.goto(base + "/limited-edition-fountain-pen-ink/", { waitUntil: "load" });
    await page.waitForFunction(() => !!window.DropWatchFilters);
    const shops = await page.$$eval("[data-filter=store] option", (opts) => opts.map((o) => o.value).filter(Boolean));
    const start = await snapshot(page);
    const expectedShops = [...new Set(start.cards.flatMap(c => parseFacets(c.facets).map(l => l.s)))].sort();
    check("ink shop options cover the listing facets", expectedShops.length > 0 &&
      JSON.stringify([...shops].sort()) === JSON.stringify(expectedShops), JSON.stringify(shops));
    const allIds = start.cards.map((c) => c.id).sort();

    for (const store of shops) {
      await page.goto(base + "/limited-edition-fountain-pen-ink/", { waitUntil: "load" });
      await applyStoreStatus(page, store);
      let state = await snapshot(page);
      const want = expectedShown(start.cards, store, "in_stock");
      check(store + " interactive cards match in-stock listings", JSON.stringify(state.shown) === JSON.stringify(want), JSON.stringify({ got: state.shown, want }));
      check(store + " interactive count", state.shown.length === want.length, state.shown.length + " vs " + want.length);
      if (!want.length) {
        check(store + " empty state", !state.emptyHidden, JSON.stringify(state));
      } else {
        check(store + " store note visible", !state.noteHidden && /Showing inks this shop lists/.test(state.noteText), state.noteText);
        const inkvent = state.cards.find((c) => c.id === "ink-diamine-inkvent-2026");
        if (inkvent && !parseFacets(inkvent.facets).some((l) => l.s === store && l.st === "in_stock")) {
          check(store + " hides sold-out Inkvent calendar", inkvent.hidden, JSON.stringify(inkvent));
        }
      }

      await page.goto(base + "/limited-edition-fountain-pen-ink/?store=" + store + "&status=in_stock", { waitUntil: "load" });
      state = await snapshot(page);
      check(store + " direct URL cards", JSON.stringify(state.shown) === JSON.stringify(want), JSON.stringify({ got: state.shown, want }));

      await page.reload({ waitUntil: "load" });
      state = await snapshot(page);
      check(store + " reload cards", JSON.stringify(state.shown) === JSON.stringify(want), JSON.stringify({ got: state.shown, want }));

      await page.goto(base + "/limited-edition-fountain-pen-ink/", { waitUntil: "load" });
      await applyStoreStatus(page, store);
      await page.goto(base + "/limited-edition-fountain-pen-ink/", { waitUntil: "load" });
      await page.goBack();
      await page.waitForFunction((sid) => location.search.includes("store=" + sid), {}, store);
      state = await snapshot(page);
      check(store + " back restores filtered cards", JSON.stringify(state.shown) === JSON.stringify(want), JSON.stringify({ got: state.shown, want }));
      await page.goForward();
      await page.waitForFunction(() => !location.search.includes("store="));
      state = await snapshot(page);
      check(store + " forward restores unfiltered cards", JSON.stringify(state.shown) === JSON.stringify(allIds), JSON.stringify(state.shown));

      await page.goto(base + "/limited-edition-fountain-pen-ink/?store=" + store + "&status=in_stock", { waitUntil: "load" });
      await page.click("[data-filter=reset]");
      await page.waitForFunction(() => !location.search);
      state = await snapshot(page);
      check(store + " clear all restores every card", JSON.stringify(state.shown) === JSON.stringify(allIds), JSON.stringify(state.shown));
      check(store + " clear all hides store note", state.noteHidden && !state.noteText, JSON.stringify({ hidden: state.noteHidden, text: state.noteText }));
    }
  } finally {
    await browser.close();
  }
  if (failures.length) {
    console.error(failures.join("\n"));
    process.exit(1);
  }
  console.log("browser ink store filters ok");
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
