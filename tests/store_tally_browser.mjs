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
    check("unfiltered tally keeps the global listing count", /35 of 54 listings in stock or on preorder/.test(original.tally), original.tally);

    await page.select("[data-filter=store]", "atlas");
    await page.select("[data-filter=status]", "in_stock");
    await page.waitForFunction(() => location.search.includes("store=atlas") && (location.search.includes("status=in_stock") || location.search.includes("instock=1")));
    let state = await cardState(page);
    check("interactive Atlas filter keeps the card", !state.hidden, JSON.stringify(state));
    check("interactive Atlas tally uses that shop's listings", /Atlas Stationers/.test(state.tally) && /2 of 3 listings in stock/.test(state.tally), state.tally);
    check("interactive Atlas tally labels the global total", /All shops/.test(state.tally) && /35 of 54/.test(state.tally), state.tally);
    check("interactive Atlas tally does not call listings shops", !/2 matching shops/.test(state.tally), state.tally);
    check("interactive shop line uses Atlas listing counts", /Atlas Stationers/.test(state.shopLine) && /2 of 3/.test(state.shopLine) && !/35 of 54 listings in stock or on preorder at Atlas/.test(state.shopLine), state.shopLine);

    await page.click("[data-filter=reset]");
    await page.waitForFunction(() => !location.search);
    state = await cardState(page);
    check("interactive clear restores original tally", state.tally === original.tally, JSON.stringify({ got: state.tally, want: original.tally }));
    check("interactive clear restores original shop line", state.shopLine === original.shopLine, JSON.stringify({ got: state.shopLine, want: original.shopLine }));

    await page.goto(base + "/everyday-notebooks/?store=atlas&status=in_stock", { waitUntil: "networkidle0" });
    state = await cardState(page);
    check("direct filtered URL uses Atlas listing counts", /Atlas Stationers/.test(state.tally) && /2 of 3 listings in stock/.test(state.tally) && /All shops/.test(state.tally), state.tally);
    await page.click("[data-filter=reset]");
    await page.waitForFunction(() => !location.search);
    state = await cardState(page);
    check("direct filtered URL then clear restores original tally", /35 of 54 listings in stock or on preorder/.test(state.tally) && !/matching shops/.test(state.tally), state.tally);
    check("direct filtered URL then clear restores original shop line", /35 of 54 listings in stock or on preorder/.test(state.shopLine) && /Atlas Stationers/.test(state.shopLine), state.shopLine);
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
