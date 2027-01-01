/** R2: store filters must count that shop's listings, not the whole product. */
import { createRequire } from "node:module";
const puppeteer = createRequire(import.meta.url)("puppeteer-core");

const chrome = process.env.CHROME || "/usr/local/bin/google-chrome";
const base = process.env.SITE_ORIGIN;
const failures = [];

function check(name, ok, detail) {
  if (!ok) failures.push(name + ": " + detail);
  console.log((ok ? "ok  " : "FAIL ") + name + (detail ? " — " + detail : ""));
}

async function cardState(page) {
  return page.$eval("#lt-hardcover-a5-ruled", (card) => ({
    hidden: card.hidden,
    tally: (card.querySelector(".compare-tally") || {}).textContent || "",
    shopLine: (card.querySelector(".shop-names") || {}).textContent || "",
    html: card.querySelector(".compare-tally") ? card.querySelector(".compare-tally").innerHTML : "",
  }));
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
    await page.goto(base + "/everyday-notebooks/", { waitUntil: "networkidle0" });
    const original = await cardState(page);
    const rows = await page.$eval("#lt-hardcover-a5-ruled", card =>
      card.dataset.listingFacets.split(";;").map(row => {
        const [shop, status] = row.split("|");
        return { shop, status };
      }).filter(row => !["gone_confirmed", "link_only"].includes(row.status)));
    const known = rows.filter(r => r.status !== "unknown");
    const available = known.filter(r => ["in_stock", "preorder"].includes(r.status)).length;
    const summary = known.length
      ? available + " of " + known.length + (known.length < rows.length ? " checked" : "") + " listings in stock or on preorder"
      : rows.length ? "couldn't check" : "unavailable";
    check("unfiltered tally counts successful checks", original.tally.includes(summary), original.tally);
    const atlas = rows.filter(r => r.shop === "atlas");
    const inStock = atlas.filter(r => r.status === "in_stock").length;
    const count = inStock + " of " + atlas.length + (atlas.length === 1 ? " listing" : " listings") + " in stock";
    const all = "All shops · " + available + " of " + rows.length;
    function checkFiltered(label, state) {
      check(label + " matches Atlas availability", state.hidden === !inStock, JSON.stringify(state));
      if (!inStock) return;
      check(label + " uses shop listing counts", state.tally.includes("Atlas Stationers · " + count), state.tally);
      check(label + " labels the global total", state.tally.includes(all), state.tally);
      check(label + " counts listings consistently", !/matching shops/.test(state.tally), state.tally);
      check(label + " keeps a clean listing link", /See every shop listing/.test(state.shopLine) &&
        !/Atlas Stationers/.test(state.shopLine) && !state.shopLine.includes(count), state.shopLine);
    }

    await page.select("[data-filter=store]", "atlas");
    await page.select("[data-filter=status]", "in_stock");
    await page.waitForFunction(() => location.search.includes("store=atlas") && (location.search.includes("status=in_stock") || location.search.includes("instock=1")));
    let state = await cardState(page);
    checkFiltered("interactive filter", state);

    await page.click("[data-filter=reset]");
    await page.waitForFunction(() => !location.search);
    state = await cardState(page);
    check("interactive clear restores original tally", state.tally === original.tally, JSON.stringify({ got: state.tally, want: original.tally }));
    check("interactive clear restores original shop line", state.shopLine === original.shopLine, JSON.stringify({ got: state.shopLine, want: original.shopLine }));

    await page.goto(base + "/everyday-notebooks/?store=atlas&status=in_stock", { waitUntil: "networkidle0" });
    state = await cardState(page);
    checkFiltered("direct filtered URL", state);
    await page.click("[data-filter=reset]");
    await page.waitForFunction(() => !location.search);
    state = await cardState(page);
    check("direct URL clear restores original tally", state.tally === original.tally, state.tally);
    check("direct URL clear restores original shop line", state.shopLine === original.shopLine, state.shopLine);
  } finally {
    await browser.close();
  }
  if (failures.length) {
    console.error(failures.join("\n"));
    process.exit(1);
  }
  console.log("browser store tally ok");
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
