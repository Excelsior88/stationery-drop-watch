// Stationery Drop Watch: client-side table filtering. The check time is shown once per table (build_site.py).
(function () {
  if (document.documentElement && document.documentElement.classList) {
    document.documentElement.classList.add("has-js");
  }
  if (window.DropWatchTime) window.DropWatchTime.showLocalTimes(document);
  const mast = document.querySelector(".masthead");
  const filterBar = document.querySelector("#filters");
  const compactMq = window.matchMedia ? window.matchMedia("(max-width: 900px), (max-height: 520px)") : null;
  const isCompactFilters = () => !!(compactMq && compactMq.matches);
  const pinMast = () => {
    if (mast) document.documentElement.style.setProperty("--mast", Math.ceil(mast.getBoundingClientRect().height) + "px");
    if (filterBar) {
      document.documentElement.style.setProperty("--filter-h", Math.ceil(filterBar.getBoundingClientRect().height) + "px");
    }
  };
  window.DropWatchPinChrome = pinMast;
  window.DropWatchStickyOffset = () => {
    pinMast();
    const mastH = mast ? mast.getBoundingClientRect().height : 0;
    const filterH = filterBar ? filterBar.getBoundingClientRect().height : 0;
    return Math.ceil(mastH + filterH + 16);
  };
  window.DropWatchRevealHash = (el) => {
    if (!el) return;
    const brand = (el.matches && (el.matches("details.brand-accordion") || (el.id && el.id.indexOf("brand-") === 0 && el.tagName === "DETAILS")))
      ? el
      : null;
    const fold = el.closest("details.group-fold");
    const heading = (brand && (brand.querySelector(":scope > summary") || brand))
      || (fold && (fold.querySelector("summary h2, summary .fam-name") || fold.querySelector("summary")))
      || (el.classList && el.classList.contains("print-drop-pip") ? el : null)
      || el.querySelector(".compare-head h2, .compare-head h3, h2, h3")
      || el;
    const go = () => {
      const offset = window.DropWatchStickyOffset();
      const top = heading.getBoundingClientRect().top + window.scrollY - offset;
      window.scrollTo(0, Math.max(0, Math.round(top)));
    };
    go();
    requestAnimationFrame(go);
    setTimeout(go, 50);
    setTimeout(go, 250);
  };
  if (mast || filterBar) {
    pinMast();
    window.addEventListener("resize", pinMast);
    if (typeof ResizeObserver !== "undefined") {
      if (mast) new ResizeObserver(pinMast).observe(mast);
      if (filterBar) new ResizeObserver(pinMast).observe(filterBar);
    }
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(pinMast).catch(() => {});
  }
  // Compact CSS hides the Filters summary on phones and short viewports, so <details class="filter-more">
  // stays open there and the panel itself is the collapse. Desktop keeps the summary hidden and the details open.
  (function () {
    const details = document.querySelectorAll("details.filter-more");
    if (!details.length || !window.matchMedia) return;
    const mq = window.matchMedia("(max-width: 900px), (max-height: 520px)");
    const sync = () => { details.forEach(el => { el.open = true; }); };
    sync();
    if (mq.addEventListener) mq.addEventListener("change", sync);
    else if (mq.addListener) mq.addListener(sync);
  })();
  (function () {
    const form = document.querySelector("#filters");
    if (!form) return;
    const toggle = form.querySelector(".filter-panel-toggle");
    const panel = form.querySelector(".filter-panel");
    const clearBtn = form.querySelector(".filter-clear-compact");
    const matchEl = form.querySelector("[data-filter-match]");
    if (!toggle || !panel) return;
    const setOpen = (open) => {
      const y = window.scrollY;
      form.classList.toggle("is-open", open);
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      pinMast();
      window.scrollTo(0, y);
      requestAnimationFrame(() => window.scrollTo(0, y));
    };
    toggle.addEventListener("click", () => setOpen(!form.classList.contains("is-open")));
    if (clearBtn) clearBtn.addEventListener("click", () => {
      const reset = form.querySelector("#f-reset, [data-filter=reset]");
      if (reset) reset.click();
    });
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && form.classList.contains("is-open")) {
        setOpen(false);
        toggle.focus();
      }
    });
    const syncCompact = () => {
      if (!isCompactFilters()) setOpen(false);
      pinMast();
    };
    if (compactMq) {
      if (compactMq.addEventListener) compactMq.addEventListener("change", syncCompact);
      else if (compactMq.addListener) compactMq.addListener(syncCompact);
    }
    window.DropWatchSyncFilterChrome = (info) => {
      const n = info && info.activeCount ? info.activeCount : 0;
      toggle.textContent = n ? ("Filters (" + n + ")") : "Filters";
      if (matchEl) matchEl.textContent = (info && info.matchText) || "";
      if (clearBtn) clearBtn.hidden = !n;
    };
    window.DropWatchSyncFilterChrome({ activeCount: 0, matchText: "" });
  })();
  // The Hobonichi tracker moved from the homepage to its own page. Old links such as /#listings, /#tracker or
  // /?product=x#tracker can't be redirected by the server (the part after # never reaches it), so forward them here.
  // #sold-out-everywhere used to be a block on the tracker. That list now lives on its own page.
  const here = location.pathname;
  if (location.hash === "#sold-out-everywhere" && here !== "/sold-out-everywhere/" && here !== "/sold-out-everywhere/index.html") {
    location.replace("/sold-out-everywhere/" + location.search);
  } else if (here === "/" || here === "/index.html") {
    const moved = { tracker: "tracker", listings: "tracker", "by-product": "by-product", rows: "tracker" };
    const h = location.hash.slice(1), q = new URLSearchParams(location.search);
    const filt = ["product", "type", "store", "status", "q", "country"].some(k => q.get(k));
    // Old /#faq and /faq land on this page's Good to know, not the Hobonichi tracker.
    if (h === "faq" && !filt) location.replace("/#good-to-know" + location.search);
    else if (moved[h] || filt) location.replace("/hobonichi-restock-tracker/" + location.search + (moved[h] ? "#" + moved[h] : (h ? "#" + h : "#tracker")));
  }
  const LABEL = { in_stock: "In stock", preorder: "Preorder", coming_soon: "Not yet on sale", sold_out: "Sold out", unknown: "Couldn't check", link_only: "Link only", gone_confirmed: "Listing unavailable \u00b7 under review" };
  const displayStatus = r => (r && (r.gc || r.st === "gone_confirmed")) ? "gone_confirmed" : (r && r.st) || "";
  const statusBadge = (st, gc) => {
    const key = gc || st === "gone_confirmed" ? "gone_confirmed" : st;
    if (key === "link_only") {
      return `<span class="lo-wrap"><a class="more-info" href="/transparency/" aria-label="More information about link-only listings (Transparency page)">More Information</a><span class="badge link_only">Link only</span></span>`;
    }
    return `<span class="badge ${esc(key)}">${LABEL[key] || esc(key)}</span>`;
  };
  // Shared homepage and tracker search: fold accents, collapse space, match every token.
  // Keep paired initials such as V&A together. Two single-letter matches
  // elsewhere in a title or shop name don't identify the same collection.
  const foldSearch = s => (s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").normalize("NFC")
    .replace(/\b([a-z])(?:\s*&\s*|\s+and\s+)([a-z])\b/g, "$1&$2");
  const searchTokens = q => foldSearch(q).match(/\b[a-z]&[a-z]\b|[\p{L}\p{N}]+/gu) || [];
  const searchHay = text => foldSearch(text);
  const searchMatch = (hay, tokens) => {
    if (!tokens || !tokens.length) return true;
    const folded = searchHay(hay);
    return tokens.every(t => folded.includes(t));
  };
  const queryHits = (hay, raw) => {
    const q = (raw || "").trim();
    if (!q) return true;
    const tokens = searchTokens(q);
    if (!tokens.length) return false;
    return searchMatch(hay, tokens);
  };
  const SEARCH_RANK = { h: 0, d: 1, i: 2, p: 3, g: 4 };
  // The compact "Dot grid" tag stands for the full navigation label.
  const categoryText = label => label === "Dot grid" ? "Dot grid journals" : label;
  const itemHay = (idx, item) => foldSearch([item.n, item.q || "", (item.sh || []).map(i => idx.shops[i].n).join(" "), categoryText(idx.trackers[item.t].l)].join(" "));
  const categoryWords = tracker => {
    const words = searchTokens(categoryText(tracker.l));
    return new Set(words.flatMap(word => word.endsWith("s") ? [word, word.slice(0, -1)] : [word]));
  };
  const categoryMatch = (idx, tokens) => Object.keys(idx.trackers).find(key => {
    if (key === "g" || key === "p") return false;
    const words = categoryWords(idx.trackers[key]);
    return tokens.every(t => words.has(t));
  });
  const destinationFromIndex = (idx, raw) => {
    if (!idx) return "";
    const tokens = searchTokens(raw);
    const query = foldSearch(raw).replace(/\s+/g, " ").trim();
    if (query.length < 2 || !tokens.length) return "";
    // A category can also be part of a shop name (ink, notebooks, Hobonichi).
    // Keep broad searches across shops. A picked shop link still filters by store.
    const category = categoryMatch(idx, tokens);
    if (category) return safeHref(idx.trackers[category].u + "?q=" + encodeURIComponent(tokens.join(" ")) + "#tracker");
    const shopOnly = idx.shops.filter(shop => tokens.every(t => foldSearch(shop.n).includes(t)));
    if (shopOnly.length === 1 && shopOnly[0].p.length) {
      const pages = shopOnly[0].p.slice().sort((a, b) => (b.c - a.c) || ((SEARCH_RANK[a.t] ?? 9) - (SEARCH_RANK[b.t] ?? 9)));
      return safeHref(pages[0].u + "#tracker");
    }
    const labels = Object.values(idx.trackers).map(categoryWords);
    const shopTerms = tokens.filter(t => !labels.some(words => words.has(t)));
    const named = idx.shops.filter(shop => shopTerms.some(t => searchTokens(shop.n).includes(t)));
    const store = named.length === 1 ? named[0] : null;
    const rest = store ? tokens.filter(t => searchTokens(store.n).indexOf(t) < 0) : tokens;
    const storeAt = store ? idx.shops.indexOf(store) : -1;
    const hits = idx.items.filter(item => {
      if (store && (item.sh || []).indexOf(storeAt) < 0) return false;
      return rest.every(t => itemHay(idx, item).includes(t));
    });
    if (!hits.length) return "";
    // Enter and the suggestion list should agree when variants share a page.
    if (!store && hits.every(item => item.u === hits[0].u)) return safeHref(hits[0].u);
    const counts = {};
    hits.forEach(item => { counts[item.t] = (counts[item.t] || 0) + 1; });
    const best = Object.keys(counts).sort((a, b) => counts[b] - counts[a] || (SEARCH_RANK[a] ?? 9) - (SEARCH_RANK[b] ?? 9))[0];
    if (best === "g") return safeHref(hits.find(item => item.t === "g").u);
    const q = (rest.length ? rest : tokens).join(" ");
    let url = safeHref((idx.trackers[best] || idx.trackers.h).u) + "?q=" + encodeURIComponent(q);
    if (store) url += "&store=" + encodeURIComponent(store.i);
    return url + (best === "p" ? "#lamy-filters" : "#tracker");
  };
  window.DropWatchSearch = { fold: foldSearch, tokens: searchTokens, hay: searchHay, match: searchMatch, queryHits: queryHits, destination: destinationFromIndex };

  // The compact filter panel hides its inputs. Keep the search visible above it.
  const listingsTitle = document.getElementById("listings-title");
  const categoryLabel = listingsTitle ? categoryText(listingsTitle.dataset.category) : "";
  const defaultTitle = listingsTitle && listingsTitle.textContent;
  function updateListingsTitle(query, store) {
    if (!listingsTitle) return;
    const shop = store && store.value && store.selectedOptions[0].textContent;
    const title = query.trim() ? "Results for \u201c" + query.trim() + "\u201d" : (shop ? "Listings" : defaultTitle);
    listingsTitle.textContent = shop ? title + " at " + shop : title;
  }

  // Enhance only tracker cards with real comparison rows. Without JS the original
  // tables stay readable. Keep availability, warnings and design links outside.
  let comparisonNumber = 0;
  const comparisons = new WeakMap();
  function compactListings(root) {
    const panels = [];
    for (const card of root.querySelectorAll(".compare")) {
      const head = card.querySelector(".compare-head");
      const title = head?.querySelector("h2, h3");
      const rows = [...card.children].filter(el =>
        el.matches(".compare-shops, .table-wrap, details.row-fold, .shop-hint"));
      // Some cards already link to a dedicated shop page or use native
      // pagination disclosures. Don't create a redundant or empty control.
      if (!title || !rows.some(el => !el.matches(".shop-hint")) || comparisons.has(card)) continue;
      const panel = document.createElement("div");
      panel.id = "shop-comparison-" + ++comparisonNumber;
      panel.className = "shop-comparison";
      rows[0].before(panel);
      panel.append(...rows);
      const button = document.createElement("button");
      button.className = "shop-toggle";
      button.type = "button";
      button.setAttribute("aria-controls", panel.id);
      head.append(button);
      const show = open => {
        panel.hidden = !open;
        button.setAttribute("aria-expanded", String(open));
        button.textContent = open ? "Hide shops" : "Compare shops";
        button.setAttribute("aria-label", button.textContent + " for " + title.textContent);
        // A sold-out or link-only product may have every row in a fold.
        if (open && !panel.querySelector(":scope > .table-wrap:not([hidden])")) {
          panel.querySelectorAll("details.row-fold:not([hidden])").forEach(d => { d.open = true; });
        }
      };
      button.addEventListener("click", () => show(panel.hidden));
      show(false);
      comparisons.set(card, show);
      panels.push({ card, panel, show });
    }
    // Keep matching shops visible when filtering. Clearing the last filter
    // restores the shopper's expansion choices from before the search.
    let filtering = false;
    return active => {
      if (!active && !filtering) return;
      for (const entry of panels) {
        if (!filtering) entry.wasOpen = !entry.panel.hidden;
        entry.show(active ? !entry.card.hidden : entry.wasOpen);
      }
      filtering = active;
    };
  }
  function revealComparison(el) {
    const card = el.closest(".compare");
    if (card) comparisons.get(card)?.(true);
  }

  const groupSel = "details.fam-block, details.group-fold";
  function bindGroupToggle(btn, root) {
    if (!btn) return () => {};
    const scope = root || document;
    const sync = () => {
      const items = [...scope.querySelectorAll(groupSel)].filter(d => !d.hidden);
      if (!items.length) { btn.hidden = true; return; }
      btn.hidden = false;
      const allOpen = items.every(d => d.open);
      btn.textContent = allOpen ? "Collapse all" : "Expand all";
      btn.setAttribute("aria-pressed", allOpen ? "true" : "false");
    };
    if (!btn.dataset.bound) {
      btn.dataset.bound = "1";
      btn.addEventListener("click", () => {
        const items = [...scope.querySelectorAll(groupSel)].filter(d => !d.hidden);
        const open = !items.every(d => d.open);
        items.forEach(d => { d.open = open; });
        scope.querySelectorAll(".compare").forEach(card => comparisons.get(card)?.(open));
        sync();
      });
      scope.addEventListener("toggle", ev => {
        if (ev.target.closest && ev.target.matches && ev.target.matches(groupSel)) sync();
      }, true);
    }
    sync();
    return sync;
  }
  // Links built from data only ever point at https:// pages or same-site paths ("/x", never "//host").
  // Anything else (javascript:, data:, http:, protocol-relative) becomes "#". build_site.py checks the same rule.
  const safeHref = u => { const s = String(u ?? "").trim(); return /^(?:https:\/\/|\/(?![\/\\]))/i.test(s) ? s : "#"; };
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ITEM_WATCH_LIMIT = 10;
  const WATCH_KEY = "sdw-draft-watchlist";
  const CADENCE_KEY = "sdw-draft-cadence";
  const watchedItems = [];
  const pageDraftNotice = "Draft changes are only on this page. Finish setting up alerts before leaving.";
  let lastStoredDraft = null;
  let draftUnsaved = false;
  let pageCadence = "";
  let draftScope = "";
  const scopePrompt = () => draftUnsaved ? "Choose this draft or trackers before you subscribe." :
    "Choose your saved watchlist or trackers before you subscribe.";
  const parseFacets = raw => {
    if (!raw) return [];
    if (raw.charAt(0) === "[") {
      try { const data = JSON.parse(raw); return Array.isArray(data) ? data : []; }
      catch (e) { return []; }
    }
    return raw.split(";;").filter(Boolean).map(row => {
      const p = row.split("|");
      return { s: p[0] || "", st: p[1] || "", c: p[2] || "", z: p[3] || "", l: p[4] || "", n: p[5] || "", q: p[6] || "" };
    });
  };
  const listingMatches = (listing, filters) => {
    if (!listing) return false;
    if (filters.store && listing.s !== filters.store) return false;
    if (filters.status && listing.st !== filters.status) return false;
    if (filters.size && (listing.z || "") !== filters.size) return false;
    if (filters.lang && (listing.l || "") !== filters.lang) return false;
    if (filters.country && (listing.c || "") !== filters.country) return false;
    const hay = (listing.q || "") + " " + (listing.n || "") + " " + categoryLabel;
    if (filters.qRaw != null) {
      if (!queryHits(hay, filters.qRaw)) return false;
    } else if (filters.qTokens && filters.qTokens.length && !searchMatch(hay, filters.qTokens)) return false;
    return true;
  };
  const matchingListings = (listings, filters) => (listings || []).filter(l => listingMatches(l, filters));
  const cardMatches = (listings, filters) => matchingListings(listings, filters).length > 0;
  const checkedListings = (listings) => (listings || []).filter(l => l && l.st !== "link_only");
  const distinctShopIds = (listings) => [...new Set(checkedListings(listings).map(l => l.s).filter(Boolean))];
  const availabilityPhrase = (statusFilter) => statusFilter === "in_stock" ? "in stock" : "in stock or on preorder";
  const buyableCount = (listings, statusFilter) => {
    const rows = checkedListings(listings);
    if (statusFilter === "in_stock") return rows.filter(l => l.st === "in_stock").length;
    return rows.filter(l => l.st === "in_stock" || l.st === "preorder").length;
  };
  const listingTallyCopy = (listings, statusFilter) => {
    const tracked = checkedListings(listings);
    const rows = tracked.filter(row => displayStatus(row) !== "gone_confirmed");
    const gone = tracked.length - rows.length;
    const count = buyableCount(rows, statusFilter) + " of " + rows.length + " " + pluralWord(rows.length, "listing", "listings") + " " + availabilityPhrase(statusFilter);
    if (!gone) return count;
    return (rows.length ? count + " \u00b7 " : "") + gone + " " + pluralWord(gone, "listing", "listings") + " unavailable";
  };
  const shopNameOf = (listings, storeId) => {
    const hit = (listings || []).find(l => l && l.s === storeId && l.n);
    return (hit && hit.n) || storeId || "";
  };
  const pluralWord = (n, one, many) => (n === 1 ? one : many);
  const countByStatus = (listings, status) => checkedListings(listings).filter(l => l.st === status).length;
  const availableCount = (listings) => checkedListings(listings).filter(l => l.st === "in_stock" || l.st === "preorder").length;
  const allShopsLine = (listings) => "All shops \u00b7 " + listingTallyCopy(listings, "");
  const conditionLead = (listings, statusFilter) => {
    const rows = checkedListings(listings);
    if (statusFilter === "sold_out") {
      const sold = countByStatus(rows, "sold_out");
      return sold + " sold-out " + pluralWord(sold, "listing", "listings") + " \u00b7 " + availableCount(rows) + " available";
    }
    if (statusFilter === "preorder") {
      const pre = countByStatus(rows, "preorder");
      return pre + " preorder " + pluralWord(pre, "listing", "listings") + " \u00b7 " + countByStatus(rows, "in_stock") + " in stock";
    }
    if (statusFilter === "in_stock") return listingTallyCopy(rows, "in_stock");
    if (statusFilter === "unknown") {
      const unk = countByStatus(rows, "unknown");
      return unk + " " + pluralWord(unk, "listing", "listings") + " couldn't be checked";
    }
    if (statusFilter === "coming_soon") {
      const n = countByStatus(rows, "coming_soon");
      return n + " " + pluralWord(n, "listing", "listings") + " not yet on sale";
    }
    if (statusFilter === "gone_confirmed") {
      const n = rows.filter(l => l.st === "gone_confirmed" || l.gc).length;
      return n + " unavailable " + pluralWord(n, "listing", "listings");
    }
    return listingTallyCopy(rows, statusFilter);
  };
  const soldOutShopNote = (listings, matched) => {
    const soldShops = new Set(checkedListings(matched).filter(l => l.st === "sold_out").map(l => l.s).filter(Boolean));
    const stockShops = distinctShopIds(checkedListings(listings).filter(l => l.st === "in_stock"));
    if (!stockShops.length) return "";
    const overlap = stockShops.filter(id => soldShops.has(id));
    if (!overlap.length) {
      return stockShops.length + " other " + pluralWord(stockShops.length, "shop has", "shops have") + " stock";
    }
    return stockShops.length + " " + pluralWord(stockShops.length, "shop has", "shops have") + " another variant in stock";
  };
  const filteredCardParts = (listings, matched, filters) => {
    const secondary = allShopsLine(listings);
    const status = filters && filters.status;
    if (matched.length && matched.every(l => l.st === "link_only")) {
      const n = new Set(matched.map(l => l.s)).size;
      const primary = filters && filters.store ? shopNameOf(listings, filters.store) + " \u00b7 Link only"
        : n + " " + pluralWord(n, "shop", "shops") + " to check directly";
      return { primary, secondary: checkedListings(listings).length ? secondary : "" };
    }
    if (filters && filters.store) {
      const shopRows = checkedListings(listings).filter(l => l.s === filters.store);
      const primary = shopNameOf(listings, filters.store) + " \u00b7 " + (status ? conditionLead(shopRows, status) : listingTallyCopy(shopRows, ""));
      return { primary, secondary };
    }
    if (status === "sold_out") {
      const soldShown = countByStatus(matched, "sold_out");
      const note = soldOutShopNote(listings, matched);
      const primary = soldShown + " sold-out " + pluralWord(soldShown, "listing", "listings") + (note ? " \u00b7 " + note : "");
      return { primary, secondary };
    }
    if (status) {
      const shops = distinctShopIds(matched);
      const primary = conditionLead(matched, status) + " \u00b7 " + shops.length + " matching " + pluralWord(shops.length, "shop", "shops");
      return { primary, secondary };
    }
    const shops = distinctShopIds(matched);
    const listingN = checkedListings(matched).length;
    const primary = shops.length + (shops.length === 1 ? " matching shop" : " matching shops")
      + " \u00b7 " + listingN + " matching " + pluralWord(listingN, "listing", "listings");
    return { primary, secondary };
  };
  const filteredCardCopy = (listings, matched, filters) => {
    const parts = filteredCardParts(listings, matched, filters);
    return parts.secondary ? parts.primary + " \u00b7 " + parts.secondary : parts.primary;
  };
  const filteredBrandCopy = (brandListings, matched, filters, fullTally) => {
    const listingN = matched.length;
    const storeName = filters && filters.store ? shopNameOf(brandListings, filters.store) : "";
    let lead;
    if (filters && filters.status === "sold_out") {
      const sold = countByStatus(matched, "sold_out");
      lead = sold + " sold-out " + pluralWord(sold, "listing", "listings") + (storeName ? " at " + storeName : "");
    } else {
      lead = listingN + " matching " + pluralWord(listingN, "listing", "listings") + (storeName ? " at " + storeName : "");
    }
    return lead + " \u00b7 All shops \u00b7 " + (fullTally || listingTallyCopy(brandListings, ""));
  };
  const writeFilteredTally = (tally, parts) => {
    if (!tally || !parts) return;
    tally.replaceChildren();
    const primary = document.createElement("span");
    primary.className = "tally-primary";
    primary.textContent = parts.primary;
    tally.append(primary);
    if (parts.secondary) {
      const secondary = document.createElement("span");
      secondary.className = "tally-secondary";
      secondary.textContent = parts.secondary;
      tally.append(secondary);
    }
  };
  window.DropWatchFilters = { parseFacets, listingMatches, matchingListings, cardMatches, distinctShopIds, listingTallyCopy, filteredCardCopy, filteredCardParts, filteredBrandCopy, conditionLead, soldOutShopNote };
  function loadDraftWatch() {
    try {
      const stored = localStorage.getItem(WATCH_KEY);
      const raw = JSON.parse(stored || "[]");
      if (!Array.isArray(raw)) return;
      lastStoredDraft = stored;
      watchedItems.length = 0;
      raw.slice(0, ITEM_WATCH_LIMIT).forEach(it => {
        if (it && it.id && !watchedItems.some(x => x.id === it.id)) watchedItems.push({ id: String(it.id), label: String(it.label || it.id) });
      });
    } catch (e) {}
  }
  function saveDraftWatch() {
    const value = watchedItems.length ? JSON.stringify(watchedItems) : null;
    const wasUnsaved = draftUnsaved;
    try {
      // Don't overwrite an unseen draft if reads were blocked or another tab
      // updated it while this page had unsaved edits.
      const stored = localStorage.getItem(WATCH_KEY);
      if (stored === lastStoredDraft && stored !== value) {
        if (value === null) localStorage.removeItem(WATCH_KEY);
        else localStorage.setItem(WATCH_KEY, value);
      }
      draftUnsaved = localStorage.getItem(WATCH_KEY) !== value;
      if (!draftUnsaved) lastStoredDraft = value;
    } catch (e) {
      draftUnsaved = true;
    }
    if (draftUnsaved !== wasUnsaved) document.querySelectorAll(".watch-confirm").forEach(note => note.remove());
  }
  loadDraftWatch();
  function syncAlertButtons() {
    const selected = new Set(watchedItems.map(it => it.id));
    document.querySelectorAll("[data-alert-item]").forEach(btn => {
      const id = btn.getAttribute("data-alert-item") || "";
      const on = selected.has(id);
      if (!btn.getAttribute("data-alert-text")) btn.setAttribute("data-alert-text", (btn.textContent || "").trim() || "Add to watchlist");
      const idle = btn.getAttribute("data-alert-text") || "Add to watchlist";
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      const label = btn.getAttribute("data-alert-label") || id;
      if (on && draftUnsaved) btn.textContent = "In this draft";
      else btn.textContent = on ? "On watchlist" : idle;
      btn.setAttribute("aria-label", btn.textContent + ": " + label);
      if (on) btn.setAttribute("aria-disabled", "true");
      else btn.removeAttribute("aria-disabled");
      btn.classList.toggle("is-added", on);
      const extra = Array.from(btn.parentElement.querySelectorAll(".watch-remove-inline"))
        .find(el => el.getAttribute("data-remove-item") === id);
      if (on && !extra) {
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "watch-remove-inline";
        remove.setAttribute("data-remove-item", id);
        remove.setAttribute("aria-label", "Remove " + label + " from watchlist");
        remove.textContent = "Remove";
        btn.after(remove);
      } else if (!on) {
        if (extra) extra.remove();
      }
    });
  }
  function syncDraftBar() {
    const bar = document.getElementById("draft-watch-bar");
    if (bar) bar.hidden = true;
  }
  // Both filter bars expose the same choice twice. The last user action wins.
  // Accept old status=in_stock links, but write only instock=1 for that choice.
  function availabilityControls(status, shortcut) {
    const set = value => {
      if (status) status.value = value;
      if (shortcut) shortcut.checked = value === "in_stock";
    };
    if (status) status.addEventListener("input", () => set(status.value));
    if (shortcut) shortcut.addEventListener("change", () => set(shortcut.checked ? "in_stock" : ""));
    const read = params => {
      const stockOn = params.get("instock") === "1" || params.get("status") === "in_stock";
      set(stockOn ? "in_stock" : params.get("status") || "");
      if (stockOn && shortcut && params.has("status")) {
        params.delete("status");
        params.set("instock", "1");
        history.replaceState(history.state, "", location.pathname + "?" + params + location.hash);
      }
    };
    return { read, clear: () => set("") };
  }
  const dataEl = document.getElementById("stock-data");
  // The tracker's rows are a separate, content-hashed file (data-src); older pages carry them inline.
  // If the file can't be loaded, the server-rendered table from <noscript> is shown instead.
  const showStaticRows = () => {
    const ns = document.querySelector("#rows noscript");
    if (ns && !document.getElementById("rows-static")) {
      const box = document.createElement("div");
      box.id = "rows-static";
      box.innerHTML = ns.textContent;
      const notice = document.createElement("p");
      notice.setAttribute("role", "status");
      notice.textContent = "We couldn\u2019t load the filters. These are all listings from the last page update. Your filters haven\u2019t been applied.";
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "btn-ghost tracker-retry";
      retry.textContent = "Retry loading filters";
      retry.addEventListener("click", () => location.reload());
      ns.replaceWith(notice, retry, box);
      document.querySelectorAll("#tracker #filters, #tracker .filter-note, #more").forEach(el => { el.hidden = true; });
      if (window.DropWatchTime) window.DropWatchTime.showLocalTimes(box);
      pinMast();
      if (location.hash) window.requestAnimationFrame(() => openLinkedDetails(true));
    }
  };
  const runTracker = raw => {
    // Rows come either as a plain list or packed ({k: keys, d: shared string tables, r: value rows}, see pack_rows in build_site.py).
    const rows = (() => {
      if (Array.isArray(raw)) return raw;
      return raw.r.map(vals => {
        const row = {};
        raw.k.forEach((k, i) => {
          const v = vals[i];
          if (v === null) return;
          row[k] = raw.d[k] ? raw.d[k][v] : v;
        });
        return row;
      });
    })();
    const order = { in_stock: 0, preorder: 1, coming_soon: 2, sold_out: 3, unknown: 4, gone_confirmed: 4, link_only: 5 };
    // Partner shops come first within the same status (pr 3 Bosc, 2 Laywine's, 1 any other partner), never ahead of a better status.
    rows.sort((a, b) => (order[displayStatus(a)] - order[displayStatus(b)]) || ((b.pr || 0) - (a.pr || 0)) || a.s.localeCompare(b.s));
    const $ = id => document.getElementById(id);
    const f = {};
    ["product", "type", "store", "status", "q", "size", "lang", "country", "sort"].forEach(k => {
      const el = $("f-" + k);
      if (el) f[k] = el;
    });
    const instockEl = $("f-instock");
    const availability = availabilityControls(f.status, instockEl);
    const chipsEl = $("filter-chips");
    const readParams = () => {
      const params = new URLSearchParams(location.search);
      for (const k in f) f[k].value = params.get(k) || (k === "sort" ? "status" : "");
      availability.read(params);
    };
    readParams();
    const PAGE = 15; let limit = PAGE;
    const more = document.getElementById("more");
    if (more) more.addEventListener("click", () => {
      const cards = [...document.querySelectorAll("#rows article.compare")];
      const expanded = cards.map(c => !!c.querySelector(".shop-options[open]"));
      limit += PAGE;
      render();
      const next = document.querySelectorAll("#rows article.compare");
      expanded.forEach((open, i) => {
        const panel = next[i]?.querySelector(".shop-options");
        if (open && panel) panel.open = true;
      });
      const first = next[cards.length];
      if (first) {
        first.tabIndex = -1;
        first.focus({ preventScroll: true });
        first.scrollIntoView({ block: "start" });
      }
    });
    let filterTimer = 0;
    const syncUrl = (push) => {
      const p = new URLSearchParams();
      for (const k in f) {
        if (k === "sort") { if (f[k].value && f[k].value !== "status") p.set(k, f[k].value); continue; }
        if (k === "status" && instockEl && (instockEl.checked || f[k].value === "in_stock")) continue;
        if (f[k].value) p.set(k, f[k].value);
      }
      if (instockEl && (instockEl.checked || (f.status && f.status.value === "in_stock"))) p.set("instock", "1");
      const next = location.pathname + (p.toString() ? "?" + p : "") + location.hash;
      if (next === location.pathname + location.search + location.hash) return;
      history[push ? "pushState" : "replaceState"](null, "", next);
    };
    const chipLabels = { product: "Product", type: "Type", store: "Store", status: "Status", size: "Size", lang: "Language", country: "Based in", q: "Search", instock: "In stock only", sort: "Sort" };
    const sortLabels = { status: "Default", restocked: "Recently restocked", shops: "Most shops in stock", alpha: "Alphabetical", added: "Recently added" };
    function renderChips() {
      if (!chipsEl) return;
      const chips = [];
      const stockOn = !!((instockEl && instockEl.checked) || (f.status && f.status.value === "in_stock"));
      if (stockOn) chips.push(["instock", "In stock only"]);
      ["q", "product", "type", "store", "status", "size", "lang", "country"].forEach(k => {
        if (!f[k] || !f[k].value) return;
        if (k === "status" && f[k].value === "in_stock" && instockEl) return;
        const opt = f[k].tagName === "SELECT" ? f[k].selectedOptions[0] : null;
        const label = (opt && opt.textContent) || f[k].value;
        chips.push([k, (chipLabels[k] || k) + ": " + label]);
      });
      if (f.sort && f.sort.value && f.sort.value !== "status") chips.push(["sort", "Sort: " + (sortLabels[f.sort.value] || f.sort.value)]);
      chipsEl.hidden = !chips.length;
      chipsEl.replaceChildren();
      chips.forEach(([key, text]) => {
        const span = document.createElement("span");
        span.className = "filter-chip";
        span.appendChild(document.createTextNode(text));
        const btn = document.createElement("button");
        btn.type = "button";
        btn.setAttribute("aria-label", "Remove " + text);
        btn.textContent = "\u00d7";
        btn.addEventListener("click", () => {
          if (key === "instock" || key === "status") availability.clear();
          else if (key === "sort" && f.sort) f.sort.value = "status";
          else if (f[key]) f[key].value = "";
          render(); syncUrl(true);
          const nextChip = chipsEl.querySelector("button");
          const next = nextChip || f.q || instockEl || reset;
          if (next && next.focus) next.focus();
        });
        span.appendChild(btn);
        chipsEl.appendChild(span);
      });
      if (f.sort) f.sort.classList.toggle("is-active-sort", !!(f.sort.value && f.sort.value !== "status"));
    }
    // Filters work on listings; the table then groups the matching listings by product:
    // one header row per product (name, type, design page), then one row per shop with its status.
    function groupRows(out) {
      const groups = new Map();
      for (const r of out) {
        if (!groups.has(r.g)) groups.set(r.g, []);
        groups.get(r.g).push(r);
      }
      const best = ls => Math.min(...ls.map(r => order[displayStatus(r)] ?? 9));
      const nShops = ls => new Set(ls.map(r => r.sid)).size;
      const inShops = ls => new Set(ls.filter(r => r.st === "in_stock").map(r => r.sid)).size;
      const latestRa = ls => ls.reduce((m, r) => (r.ra && (!m || r.ra > m) ? r.ra : m), "");
      const latestFs = ls => ls.reduce((m, r) => (r.fs && (!m || r.fs > m) ? r.fs : m), "");
      const alpha = (a, b) => a[0].gn.localeCompare(b[0].gn) || a[0].g.localeCompare(b[0].g);
      const mode = (f.sort && f.sort.value) || "status";
      const list = [...groups.values()];
      if (mode === "restocked") list.sort((a, b) => (latestRa(b) || "").localeCompare(latestRa(a) || "") || alpha(a, b));
      else if (mode === "shops") list.sort((a, b) => (inShops(b) - inShops(a)) || (nShops(b) - nShops(a)) || alpha(a, b));
      else if (mode === "alpha") list.sort(alpha);
      else if (mode === "added") list.sort((a, b) => (latestFs(b) || "").localeCompare(latestFs(a) || "") || alpha(a, b));
      else list.sort((a, b) => (best(a) - best(b)) || (nShops(b) - nShops(a)) || alpha(a, b));
      return list;
    }
    function listingTally(all, summarize) {
      const active = all.filter(r => displayStatus(r) !== "gone_confirmed");
      const gone = all.length - active.length;
      if (!gone) return summarize(active);
      return (active.length ? summarize(active) + " \u00b7 " : "")
        + gone + " " + pluralWord(gone, "listing", "listings") + " unavailable";
    }
    const tally = all => listingTally(all, activeTally);
    const shopTally = all => listingTally(all, activeShopTally);
    function activeTally(all) {
      // Link-only listings are never counted as checked or in stock.
      const ls = all.filter(r => r.st !== "link_only");
      const n = ls.length;
      const unk = ls.filter(r => r.st === "unknown").length;
      const inn = ls.filter(r => r.st === "in_stock").length;
      if (!n) return all.length ? "Link only, we don't check stock" : "No listings";
      if (unk === n) return n === 1 ? "couldn't check this listing" : "couldn't check these " + n + " listings";
      if (unk) return inn + " of " + (n - unk) + " checked listings in stock \u00b7 " + unk + " couldn't be checked";
      return inn + " of " + n + " listings in stock";
    }
    function activeShopTally(all) {
      const ls = all.filter(r => r.st !== "link_only");
      const links = new Set(all.filter(r => r.st === "link_only").map(r => r.sid)).size;
      if (!ls.length) return activeTally(all);
      const shops = new Set(ls.map(r => r.sid)).size;
      const inShops = new Set(ls.filter(r => r.st === "in_stock").map(r => r.sid)).size;
      return activeTally(ls) + " \u00b7 " + inShops + " of " + shops + " " + (shops === 1 ? "shop" : "shops") + " in stock" + (links ? " \u00b7 " + links + " " + (links === 1 ? "shop" : "shops") + " link only" : "");
    }
    function soldEverywhereNote(ls) {
      const monitored = ls.filter(r => r.st !== "link_only");
      if (!monitored.length || monitored.some(r => r.st !== "sold_out")) return "";
      const n = new Set(monitored.map(r => r.sid)).size;
      const text = n > 1 ? `Sold out at every shop we track (${n} shops).` : "Sold out at the only shop we track.";
      return `<p class="muted small">${text}</p>`;
    }
    function observationBits(r) {
      const when = r.ck ? `<span class="sub obs-when">${r.st === "unknown" ? "Attempted" : "Observed"} <time class="time-instant" datetime="${esc(r.ck)}" title="${esc(r.ck)}">${esc(r.ck)}</time></span>` : "";
      if (r.gc) return when;
      const flag = r.paused ? '<span class="obs-flag obs-failed">Check paused</span>' : (r.st === "unknown") ? `<span class="obs-flag obs-failed">Check failed</span>` : "";
      const action = `<a class="shop-action" href="${esc(safeHref(r.u))}" target="_blank" rel="noopener">${r.st === "in_stock" || r.st === "preorder" ? "Shop" : "Check shop"}</a>`;
      return when + flag + action;
    }
    function listingView(rows) {
      return (rows || []).map(r => ({ s: r.sid, st: displayStatus(r), n: r.s }));
    }
    function contentFiltersOn() {
      return Object.values(f).some(el => {
        if (el === f.sort) return false;
        if (el === f.status) return !!(el.value && el.value !== "in_stock");
        return (el.value || "").trim() !== "";
      }) || stockFilterOn();
    }
    const linkOnly = rows.filter(r => r.st === "link_only").length;
    function resultCount(shown, total, products) {
      const filtered = contentFiltersOn();
      const partial = shown < total ? `Showing ${shown} of ` : "";
      const unit = pluralWord(total, "listing", "listings");
      const productUnit = pluralWord(products, "product", "products");
      const breakdown = !filtered && linkOnly ? ` (${rows.length - linkOnly} tracked, ${linkOnly} link only)` : "";
      return `${partial}${total} ${filtered ? "matching " : ""}${unit} in ${products} ${productUnit}${breakdown}`;
    }
    function filteredTallyParts(shown, full) {
      const listings = listingView(full);
      const matched = listingView(shown);
      return filteredCardParts(listings, matched, {
        store: f.store && f.store.value,
        status: stockFilterOn() ? "in_stock" : (f.status && f.status.value),
      });
    }
    function filteredTally(shown, full) {
      const overall = shopTally(full);
      if (!contentFiltersOn() || shown.length === full.length) return overall;
      return filteredCardCopy(listingView(full), listingView(shown), {
        store: f.store && f.store.value,
        status: stockFilterOn() ? "in_stock" : (f.status && f.status.value),
      });
    }
    function tallyMarkup(shown, full) {
      if (!contentFiltersOn() || shown.length === full.length) return esc(shopTally(full));
      const parts = filteredTallyParts(shown, full);
      return `<span class="tally-primary">${esc(parts.primary)}</span>`
        + (parts.secondary ? `<span class="tally-secondary">${esc(parts.secondary)}</span>` : "");
    }
    function productCard(ls, full, compact = false) {
      full = full || ls;
      const h = ls[0] || full[0];
      const anchor = h.c && /^[A-Za-z][\w-]*$/.test(h.c) ? ` id="${esc(h.c)}"` : "";
      const shops = new Set(full.map(r => r.sid)).size;
      const bits = [esc(h.t), shops + " " + (shops === 1 ? "shop" : "shops")];
      if (h.dp) bits.push(`<a href="${esc(safeHref(h.dp))}">${esc(h.dpl || "Design page")}</a>`);
      const shopsHtml = ls.map(r => `<li><span class="compare-shop">${r.gc ? esc(r.s) : `<a href="${esc(safeHref(r.u))}" target="_blank" rel="noopener">${esc(r.s)}</a>`}${r.rg ? ` <span class="region" title="Shop's home country">${esc(r.rg)}</span> ` : ""}${r.p && r.p !== r.gn ? `<span class="sub variant">${esc(r.p)}</span>` : ""}${r.title && r.title !== r.gn && r.title !== r.p ? `<span class="sub">${esc(r.title)}</span>` : ""}</span>${statusBadge(r.st, r.gc)}${observationBits(r)}${r.on && r.st === "sold_out" ? `<span class="official-note">${esc(r.on)}</span>` : ""}</li>`).join("");
      const restockBadge = h.rl ? `<span class="badge restock-count">${esc(h.rl)}</span>` : "";
      const watchable = full.some(r => r.st !== "link_only");
      const alertBtn = watchable && h.c && /^[A-Za-z][\w-]*$/.test(h.c)
        ? `<button type="button" class="alert-item-btn" data-alert-item="${esc(h.c)}" data-alert-label="${esc(h.gn)}" data-alert-text="Add to watchlist" aria-pressed="false" aria-label="${esc("Add " + h.gn + " to watchlist")}">Add to watchlist</button>`
        : "";
      const list = `<ul class="compare-shops">${shopsHtml}</ul>`;
      const options = compact
        ? `<details class="shop-options"><summary>View ${ls.length} ${pluralWord(ls.length, "listing", "listings")}<span class="sr-only"> for ${esc(h.gn)}</span></summary>${list}</details>`
        : list;
      return `<article class="compare"${anchor}><header class="compare-head"><h3>${h.dp && !h.dpl ? `<a href="${esc(safeHref(h.dp))}">${esc(h.gn)}</a>` : esc(h.gn)}</h3>${restockBadge}${alertBtn}<p class="compare-tally">${tallyMarkup(ls, full)}</p><p class="sub">${bits.join(" \u00b7 ")}</p>${soldEverywhereNote(full)}</header>${options}</article>`;
    }
    let honorHash = true;
    const stockFilterOn = () => !!((instockEl && instockEl.checked) || (f.status && f.status.value === "in_stock"));
    const filtersActive = () => Object.values(f).some(el => {
      if (el === f.sort) return el.value && el.value !== "status";
      if (el === f.status) return !!(el.value && el.value !== "in_stock");
      return (el.value || "").trim() !== "";
    }) || stockFilterOn();
    const hashId = () => {
      try { return decodeURIComponent((location.hash || "").slice(1)); }
      catch (e) { return ""; }
    };
    function openHashTarget(scroll) {
      const id = hashId();
      if (!id) return;
      const el = document.getElementById(id);
      if (!el) return;
      let node = el;
      while (node) {
        if (node.tagName === "DETAILS") node.open = true;
        node = node.parentElement;
      }
      if (scroll) revealHash(el);
    }
    function rowMatchesStatus(r, want) {
      if (!want) return true;
      if (want === "gone_confirmed") return !!r.gc || r.st === "gone_confirmed";
      if (want === "unknown") return r.st === "unknown" && !r.gc;
      return r.st === want;
    }
    function render() {
      const box = $("rows");
      if (!box) return;
      const qRaw = f.q ? f.q.value : "";
      updateListingsTitle(qRaw, f.store);
      const qTokens = searchTokens(qRaw);
      const statusWant = stockFilterOn() ? "in_stock" : (f.status && f.status.value);
      const out = rows.filter(r =>
        (!f.product || !f.product.value || (f.product.value === "__other" ? !r.c : r.c === f.product.value)) &&
        (!f.type || !f.type.value || r.t === f.type.value) &&
        (!f.store || !f.store.value || r.sid === f.store.value) &&
        rowMatchesStatus(r, statusWant) &&
        (!f.size || !f.size.value || (r.sz || "") === f.size.value) &&
        (!f.lang || !f.lang.value || (r.lg || "") === f.lang.value) &&
        (!f.country || !f.country.value || (r.rg || "") === f.country.value) &&
        queryHits((r.p || "") + " " + (r.gn || "") + " " + (r.title || "") + " " + (r.s || "") + " " + categoryLabel, qRaw));
      const groups = groupRows(out);
      const fullByGroup = new Map();
      for (const r of rows) {
        if (!fullByGroup.has(r.g)) fullByGroup.set(r.g, []);
        fullByGroup.get(r.g).push(r);
      }
      const hasFam = groups.some(ls => ls[0].fam);
      // Page whole products in display order, never split one product's shops.
      // Keep the unfiltered family directory intact for section and design links.
      const compact = hasFam && contentFiltersOn() && groups.length > PAGE && !!more;
      const linked = honorHash && hashId();
      if (compact) {
        groups.sort((a, b) => (a[0].fo ?? 99) - (b[0].fo ?? 99));
        const target = linked && groups.findIndex(ls => ls.some(r => r.c === linked || r.g === linked || r.fam === linked));
        if (target >= limit) limit = (Math.floor(target / PAGE) + 1) * PAGE;
      }
      const shownGroups = compact ? groups.slice(0, limit) : groups;
      const n = shownGroups.reduce((total, ls) => total + ls.length, 0);
      if (more) {
        const remaining = groups.length - shownGroups.length;
        more.hidden = !remaining;
        const next = Math.min(PAGE, remaining);
        more.textContent = `Show ${next} more ${pluralWord(next, "product", "products")}`;
      }
      let html;
      if (!shownGroups.length) {
        const bits = [];
        if (f.q && f.q.value.trim()) bits.push('search "' + f.q.value.trim() + '"');
        ["product", "type", "store", "size", "lang", "country"].forEach(k => { if (f[k] && f[k].value) bits.push(k + " " + f[k].value); });
        if (statusWant) bits.push(statusWant === "in_stock" ? "in stock only" : LABEL[statusWant]);
        const qMiss = !!(f.q && f.q.value.trim() && !qTokens.length);
        const msg = bits.length
          ? (qMiss
            ? `Nothing matches ${bits.join(", ")}. Try searching in English, or clear the search.`
            : `Nothing matches ${bits.join(", ")}. Edit the search or clear the filters.`)
          : "Nothing matches those filters.";
        html = box.tagName === "TBODY"
          ? `<tr class="empty-row"><td colspan="2">${esc(msg)} <button type="button" class="filter-reset" id="f-reset-empty">Clear all filters</button></td></tr>`
          : `<p class="empty-row">${esc(msg)} <button type="button" class="filter-reset" id="f-reset-empty">Clear all filters</button></p>`;
      } else if (!hasFam) {
        html = shownGroups.map(g => productCard(g, fullByGroup.get(g[0].g) || g)).join("");
      } else {
        const fams = [];
        for (const g of shownGroups) {
          const key = g[0].fam || "";
          let bucket = fams.find(item => item.key === key);
          if (!bucket) {
            bucket = { key, name: g[0].famn || "Other", fo: g[0].fo == null ? 99 : g[0].fo, items: [] };
            fams.push(bucket);
          }
          bucket.items.push(g);
        }
        fams.sort((a, b) => a.fo - b.fo);
        const active = filtersActive();
        html = fams.map(fam => {
          const flat = fam.items.flat();
          const fullFlat = fam.items.flatMap(ls => fullByGroup.get(ls[0].g) || ls);
          const linkedHere = honorHash && linked && (linked === fam.key || fam.items.some(ls => ls.some(r => r.g === linked || r.c === linked)));
          const open = active || linkedHere ? " open" : "";
          const fid = /^[A-Za-z][\w-]*$/.test(fam.key) ? ` id="${esc(fam.key)}"` : "";
          const famCopy = active && contentFiltersOn()
            ? filteredBrandCopy(listingView(fullFlat), listingView(flat), {
              store: f.store && f.store.value,
              status: stockFilterOn() ? "in_stock" : (f.status && f.status.value),
            }, tally(fullFlat))
            : tally(fullFlat);
          return `<details class="fam-block"${fid}${open}><summary><span class="fam-name">${esc(fam.name)}</span><span class="fam-meta">${esc(famCopy)}</span></summary><div class="fam-products">${fam.items.map(ls => productCard(ls, fullByGroup.get(ls[0].g) || ls, compact)).join("")}</div></details>`;
        }).join("");
      }
      box.innerHTML = html;
      if (hasFam && !contentFiltersOn()) compactListings(box);
      if (window.DropWatchTime) window.DropWatchTime.showLocalTimes(box);
      const emptyReset = document.getElementById("f-reset-empty");
      if (emptyReset && reset) emptyReset.addEventListener("click", () => reset.click());
      syncAlertButtons();
      if (honorHash) {
        openHashTarget(false);
        const target = linked && $(linked);
        const panel = target && target.matches("article.compare") && target.querySelector(".shop-options");
        if (panel) panel.open = true;
        if (target) revealComparison(target);
      }
      renderChips();
      const countEl = $("count");
      const page = shownGroups.length < groups.length ? ` \u00b7 First ${shownGroups.length} products shown` : "";
      if (countEl) countEl.textContent = resultCount(n, out.length, groups.length) + page;
      if (window.DropWatchSyncFilterChrome) {
        let activeCount = 0;
        Object.keys(f).forEach(k => {
          if (k === "sort") { if (f[k].value && f[k].value !== "status") activeCount++; return; }
          if (k === "status" && instockEl && instockEl.checked) return;
          if (f[k] && (f[k].value || "").trim()) activeCount++;
        });
        if (instockEl && instockEl.checked) activeCount++;
        window.DropWatchSyncFilterChrome({
          activeCount,
          matchText: groups.length + (groups.length === 1 ? " product" : " products"),
        });
      }
      const toggleBtn = document.querySelector("#tracker [data-group-toggle]") || document.querySelector("[data-group-toggle]");
      bindGroupToggle(toggleBtn, box.closest("#tracker") || document);
    }
    const reset = document.getElementById("f-reset");
    const onFilter = (push) => { limit = PAGE; render(); syncUrl(push); };
    Object.values(f).forEach(el => el.addEventListener("input", () => {
      clearTimeout(filterTimer);
      filterTimer = setTimeout(() => onFilter(el === f.q || el === f.status), el === f.q ? 250 : 0);
    }));
    if (instockEl) instockEl.addEventListener("change", () => {
      clearTimeout(filterTimer);
      onFilter(true);
    });
    if (reset) reset.addEventListener("click", () => {
      for (const k in f) f[k].value = k === "sort" ? "status" : "";
      clearTimeout(filterTimer);
      availability.clear();
      honorHash = false;
      onFilter(true);
      honorHash = true;
    });
    window.addEventListener("popstate", () => { clearTimeout(filterTimer); readParams(); limit = PAGE; render(); });
    window.addEventListener("hashchange", () => {
      const id = hashId();
      if (!id) return;
      if (!$(id) && more && !more.hidden) render();
      const target = $(id);
      if (target && target.matches("#rows article.compare")) {
        const panel = target.querySelector(".shop-options");
        if (panel) panel.open = true;
        openHashTarget(true);
      }
    });
    render();
    // The initial fragment may have been processed while the JSON was in flight.
    const target = $(hashId());
    if (target && target.closest("#rows")) openHashTarget(true);
  };
  if (dataEl) {
    if (dataEl.dataset.src) {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 12000);
      fetch(dataEl.dataset.src, { credentials: "same-origin", signal: controller.signal })
        .then(r => (r.ok ? r.json() : Promise.reject(new Error("HTTP " + r.status))))
        .then(runTracker)
        .catch(showStaticRows)
        .finally(() => clearTimeout(timeout));
    } else {
      try { runTracker(JSON.parse(dataEl.textContent)); } catch (_) { showStaticRows(); }
    }
  }
  // Shop lists on family pages and design pages: search, store, and status, in place.
  function shopTableFilter(wrap) {
    // Cache the table structure once. A product may have only folded rows.
    const tables = [...wrap.querySelectorAll("[data-shop-table]")].map(table => {
      const fold = table.closest("details.row-fold");
      const summary = fold && fold.querySelector("summary");
      return { table, fold, summary, original: summary?.textContent, rows: [...table.querySelectorAll("tbody tr")] };
    });
    return filtersOn => {
      for (const group of tables) {
        const { table, fold, summary, rows } = group;
        const visible = rows.filter(row => !row.hidden);
        table.hidden = !visible.length;
        if (!fold) continue;
        fold.hidden = table.hidden;
        if (!filtersOn) {
          if (group.wasOpen !== undefined) {
            fold.open = group.wasOpen;
            delete group.wasOpen;
            summary.textContent = group.original;
          }
          continue;
        }
        if (group.wasOpen === undefined) group.wasOpen = fold.open;
        fold.open = !fold.hidden;
        if (fold.hidden) continue;
        if (fold.dataset.rows === "sold") {
          summary.textContent = visible.length + " sold-out " + pluralWord(visible.length, "listing", "listings");
        } else {
          const n = new Set(visible.map(row => row.dataset.store)).size;
          summary.textContent = n + " " + pluralWord(n, "shop", "shops")
            + (fold.dataset.rows === "direct" ? " you can check directly" : " with stock");
        }
      }
    };
  }
  const form = document.querySelector("form.page-filter");
  if (form) {
    const wrap = form.closest("#tracker") || form.closest("#stock") || form.parentElement;
    const cards = wrap.classList.contains("group-sec") ? [wrap] : [...wrap.querySelectorAll(".group-sec")];
    const syncComparisons = wrap.id === "tracker" ? compactListings(wrap) : null;
    const syncShopTables = shopTableFilter(wrap);
    const pageMatch = wrap.querySelector(".page-match");
    const productTally = c => c.querySelector(".compare-tally") || c.closest("details.group-fold")?.querySelector("summary .fam-meta");
    const heads = [...wrap.querySelectorAll(".shop-head")];
    const empty = wrap.querySelector(".card-empty");
    const brands = [...wrap.querySelectorAll("details.brand-accordion")];
    brands.forEach(b => { const m = b.querySelector("summary [data-brand-count]"); b.dataset.fullTally = m ? m.textContent : ""; });
    const cardShopLine = (c) => {
      const marked = c.querySelector("[data-shop-line]");
      if (marked) return marked;
      const line = c.querySelector(".shop-names")
        || [...c.querySelectorAll("p.muted.small")].find(p => /listings in stock/.test(p.textContent || ""));
      if (line) line.dataset.shopLine = "1";
      return line;
    };
    cards.forEach(c => {
      const tally = productTally(c);
      if (tally) tally.dataset.fullHtml = tally.innerHTML;
      const shopLine = cardShopLine(c);
      if (shopLine) shopLine.dataset.fullHtml = shopLine.innerHTML;
    });
    let preFilter = null;
    const qEl = form.querySelector("[data-filter=q]");
    const storeEl = form.querySelector("[data-filter=store]");
    const statusEl = form.querySelector("[data-filter=status]");
    const sizeEl = form.querySelector("[data-filter=size]");
    const langEl = form.querySelector("[data-filter=lang]");
    const countryEl = form.querySelector("[data-filter=country]");
    const sortEl = form.querySelector("[data-filter=sort]");
    const instockEl = form.querySelector("[data-filter=instock]");
    const availability = availabilityControls(statusEl, instockEl);
    const chipsEl = form.querySelector("[data-filter=chips]");
    const reset = form.querySelector("[data-filter=reset]");
    const read = () => {
      const params = new URLSearchParams(location.search);
      if (qEl) qEl.value = params.get("q") || "";
      if (storeEl) storeEl.value = params.get("store") || "";
      if (sizeEl) sizeEl.value = params.get("size") || "";
      if (langEl) langEl.value = params.get("lang") || "";
      if (countryEl) countryEl.value = params.get("country") || "";
      if (sortEl) sortEl.value = params.get("sort") || "status";
      availability.read(params);
    };
    const write = (push) => {
      const p = new URLSearchParams(location.search);
      const set = (k, v) => { if (v) p.set(k, v); else p.delete(k); };
      set("q", qEl && qEl.value.trim());
      set("store", storeEl && storeEl.value);
      const stockOn = !!((instockEl && instockEl.checked) || (statusEl && statusEl.value === "in_stock"));
      set("status", (stockOn && instockEl) ? "" : (statusEl && statusEl.value));
      set("size", sizeEl && sizeEl.value);
      set("lang", langEl && langEl.value);
      set("country", countryEl && countryEl.value);
      set("sort", sortEl && sortEl.value && sortEl.value !== "status" ? sortEl.value : "");
      set("instock", (stockOn && instockEl) ? "1" : "");
      p.delete("product");
      const next = location.pathname + (p.toString() ? "?" + p : "") + location.hash;
      if (next !== location.pathname + location.search + location.hash)
        history[push ? "pushState" : "replaceState"](null, "", next);
    };
    const renderPageChips = () => {
      if (!chipsEl) return;
      const chips = [];
      const stockOn = !!((instockEl && instockEl.checked) || (statusEl && statusEl.value === "in_stock"));
      if (stockOn) chips.push(["instock", "In stock only"]);
      [[qEl, "q", "Search"], [storeEl, "store", "Store"], [statusEl, "status", "Status"],
       [sizeEl, "size", "Size"], [langEl, "lang", "Language"], [countryEl, "country", "Based in"]].forEach(([el, key, label]) => {
        if (!el || !(el.value || "").trim()) return;
        if (key === "status" && el.value === "in_stock" && instockEl) return;
        const opt = el.tagName === "SELECT" ? el.selectedOptions[0] : null;
        chips.push([key, label + ": " + ((opt && opt.textContent) || el.value)]);
      });
      if (sortEl && sortEl.value && sortEl.value !== "status") {
        const opt = sortEl.selectedOptions[0];
        chips.push(["sort", "Sort: " + ((opt && opt.textContent) || sortEl.value)]);
      }
      chipsEl.hidden = !chips.length;
      chipsEl.replaceChildren();
      chips.forEach(([key, text]) => {
        const span = document.createElement("span");
        span.className = "filter-chip";
        span.appendChild(document.createTextNode(text));
        const btn = document.createElement("button");
        btn.type = "button";
        btn.setAttribute("aria-label", "Remove " + text);
        btn.textContent = "\u00d7";
        btn.addEventListener("click", () => {
          if (key === "instock" || key === "status") availability.clear();
          else if (key === "sort" && sortEl) sortEl.value = "status";
          else if (key === "q" && qEl) qEl.value = "";
          else if (key === "store" && storeEl) storeEl.value = "";
          else if (key === "size" && sizeEl) sizeEl.value = "";
          else if (key === "lang" && langEl) langEl.value = "";
          else if (key === "country" && countryEl) countryEl.value = "";
          filter(); write(true);
          const nextChip = chipsEl.querySelector("button");
          const next = nextChip || qEl || instockEl || reset;
          if (next && next.focus) next.focus();
        });
        span.appendChild(btn);
        chipsEl.appendChild(span);
      });
      if (sortEl) sortEl.classList.toggle("is-active-sort", !!(sortEl.value && sortEl.value !== "status"));
    };
    let timer = 0;
    let skipHash = false;
    let hashScrolled = false;
    const openGroupHash = (scroll) => {
      const id = (() => { try { return decodeURIComponent((location.hash || "").slice(1)); } catch (e) { return ""; } })();
      if (!id) return;
      const el = document.getElementById(id);
      if (!el) return;
      let node = el;
      while (node) {
        if (node.tagName === "DETAILS") node.open = true;
        node = node.parentElement;
      }
      if (scroll) revealHash(el);
    };
    const rowListing = (tr, head) => ({
      s: tr.getAttribute("data-store") || "",
      st: (tr.getAttribute("data-status") || "").split(/\s+/).filter(Boolean)[0] || "",
      c: (tr.getAttribute("data-country") || "").split(/\s+/).filter(Boolean)[0] || "",
      z: tr.getAttribute("data-size") || "",
      l: tr.getAttribute("data-lang") || "",
      q: (head || "") + " " + (tr.textContent || ""),
      n: tr.querySelector("a") ? tr.querySelector("a").textContent : "",
    });
    const cardListings = (c) => {
      const facets = parseFacets(c.getAttribute("data-listing-facets"));
      if (facets.length) return facets;
      const head = c.closest("details.group-fold")?.querySelector("summary")?.textContent || c.querySelector("h2,h3")?.textContent || "";
      return [...c.querySelectorAll("tbody tr")].map(tr => rowListing(tr, head));
    };
    const cardName = (c) => c.getAttribute("data-sort-name") || ((c.querySelector("h2,h3") || {}).textContent || "").trim();
    const cardNum = (c, key) => Number(c.getAttribute(key) || 0) || 0;
    const cardStamp = (c, key) => c.getAttribute(key) || "";
    const sortParents = () => {
      const parents = [...wrap.querySelectorAll(".fam-products")];
      if (!parents.length) parents.push(wrap);
      return parents;
    };
    const stampOriginalOrder = () => {
      sortParents().forEach(parent => {
        [...parent.children].forEach((child, i) => {
          const host = child.matches && (child.matches(".group-sec") || child.matches("details.group-fold")) ? child : null;
          if (host && host.dataset.origIndex == null) host.dataset.origIndex = String(i);
        });
      });
    };
    const applyCardSort = () => {
      stampOriginalOrder();
      const mode = (sortEl && sortEl.value) || "status";
      sortParents().forEach(parent => {
        const hosts = [...parent.children].filter(el => el.matches && (el.matches(".group-sec") || el.matches("details.group-fold")));
        if (hosts.length < 2) return;
        const keyed = hosts.map(host => {
          const card = host.matches(".group-sec") ? host : (host.querySelector(".group-sec") || host);
          return { host, card, name: cardName(card), id: card.id || host.id || "" };
        });
        keyed.sort((a, b) => {
          if (mode === "alpha") return a.name.localeCompare(b.name) || a.id.localeCompare(b.id);
          if (mode === "restocked") return cardStamp(b.card, "data-restocked").localeCompare(cardStamp(a.card, "data-restocked")) || a.name.localeCompare(b.name) || a.id.localeCompare(b.id);
          if (mode === "shops") return (cardNum(b.card, "data-in-shops") - cardNum(a.card, "data-in-shops")) || (cardNum(b.card, "data-shops") - cardNum(a.card, "data-shops")) || a.name.localeCompare(b.name) || a.id.localeCompare(b.id);
          if (mode === "added") return cardStamp(b.card, "data-added").localeCompare(cardStamp(a.card, "data-added")) || a.name.localeCompare(b.name) || a.id.localeCompare(b.id);
          return (Number(a.host.dataset.origIndex) - Number(b.host.dataset.origIndex));
        });
        keyed.forEach(item => parent.appendChild(item.host));
      });
    };
    const filter = () => {
      const stockOn = !!((instockEl && instockEl.checked) || (statusEl && statusEl.value === "in_stock"));
      const qRaw = (qEl && qEl.value) || "";
      updateListingsTitle(qRaw, storeEl);
      const qTokens = searchTokens(qRaw);
      const store = storeEl ? storeEl.value : "";
      const status = stockOn ? "in_stock" : (statusEl ? statusEl.value : "");
      const size = sizeEl ? sizeEl.value : "";
      const lang = langEl ? langEl.value : "";
      const country = countryEl ? countryEl.value : "";
      const filters = { qTokens, store, status, size, lang, country, qRaw };
      const filtersOn = !!(qRaw.trim() || store || status || size || lang || country);
      if (sortEl) applyCardSort();
      let shown = 0;
      let matchText = "";
      for (const c of cards) {
        const listings = cardListings(c);
        const matched = matchingListings(listings, filters);
        const rows = [...c.querySelectorAll("tbody tr")];
        const head = c.closest("details.group-fold")?.querySelector(".fam-name")?.textContent || c.querySelector("h2,h3")?.textContent || "";
        for (const tr of rows) {
          const facets = parseFacets(tr.getAttribute("data-listing-facets"));
          const hit = facets.length ? cardMatches(facets, filters) : listingMatches(rowListing(tr, head), filters);
          tr.hidden = filtersOn && !hit;
        }
        const visibleRows = rows.filter(tr => !tr.hidden);
        const any = !filtersOn || (rows.length ? visibleRows.length > 0 : matched.length > 0);
        // The note counts all direct shops. Filtered direct rows already explain how to check.
        const directNote = c.querySelector(".link-only-note");
        if (directNote) directNote.hidden = filtersOn;
        const hint = c.querySelector(".shop-hint");
        if (hint) hint.hidden = !any;
        if (cards.length === 1 && rows.length) {
          matchText = visibleRows.length + " of " + rows.length + " " + pluralWord(rows.length, "listing", "listings");
        }
        const names = c.querySelector("[data-shop-names]");
        const shopLine = cardShopLine(c);
        const tally = productTally(c);
        if (filtersOn) {
          const parts = filteredCardParts(listings, matched, filters);
          writeFilteredTally(tally, parts);
          if (shopLine) {
            const link = shopLine.querySelector("a");
            const href = link ? link.getAttribute("href") : "";
            shopLine.replaceChildren();
            if (href) {
              const next = document.createElement("a");
              next.href = href;
              next.className = "see-every-shop";
              next.textContent = "See every shop listing \u2192";
              shopLine.append(next);
            }
          } else if (names) {
            const shops = [...new Set((matched.length ? matched : listings).map(l => l.n).filter(Boolean))];
            if (store) names.textContent = shopNameOf(listings, store);
            else if (shops.length) names.textContent = shops.join(", ");
          }
        } else {
          if (tally && tally.dataset.fullHtml) tally.innerHTML = tally.dataset.fullHtml;
          if (shopLine && shopLine.dataset.fullHtml) shopLine.innerHTML = shopLine.dataset.fullHtml;
          if (window.DropWatchTime) window.DropWatchTime.showLocalTimes(c);
        }
        const keep = c.contains(form);
        c.hidden = !keep && filtersOn && !any;
        const fold = c.closest("details.group-fold");
        if (fold) {
          fold.hidden = c.hidden;
          if (filtersOn && any) fold.open = true;
          else if (!filtersOn) fold.open = false;
        }
        if (any) shown++;
      }
      syncShopTables(filtersOn);
      if (syncComparisons) syncComparisons(filtersOn);
      if (!matchText) matchText = shown + " of " + cards.length + " " + pluralWord(cards.length, "product", "products");
      if (pageMatch) {
        pageMatch.hidden = !filtersOn;
        pageMatch.textContent = filtersOn ? matchText : "";
      }
      // Brand accordions (dot grid tracker): open the brands that have matching rows, hide the rest, keep the counts live.
      if (brands.length) {
        wrap.classList.toggle("filtered-brands", filtersOn);
        if (filtersOn && !preFilter) preFilter = brands.map(b => b.open);
        brands.forEach((b, i) => {
          const filtersNow = { qTokens, store, status, size, lang, country };
          const secs = [...b.querySelectorAll(".group-sec")];
          const visibleSecs = secs.filter(sec => !sec.hidden);
          const brandListings = secs.flatMap(sec => cardListings(sec));
          let matches = 0;
          const matchedRows = [];
          visibleSecs.forEach(sec => {
            const listings = cardListings(sec);
            const hit = filtersOn ? matchingListings(listings, filtersNow) : listings;
            matches += hit.length;
            matchedRows.push(...hit);
          });
          const text = !filtersOn ? b.dataset.fullTally : filteredBrandCopy(brandListings, matchedRows, filtersNow, b.dataset.fullTally);
          b.querySelectorAll("[data-brand-count]").forEach(el => { el.textContent = text; });
          const pill = document.querySelector('[data-brand-jump="' + b.id + '"]');
          if (pill) {
            pill.querySelectorAll("[data-brand-count]").forEach(el => { el.textContent = text; });
            pill.classList.toggle("is-empty", filtersOn && !matches);
            if (filtersOn && !matches) pill.setAttribute("aria-disabled", "true"); else pill.removeAttribute("aria-disabled");
          }
          b.hidden = filtersOn && !matches;
          if (filtersOn) b.open = matches > 0;
          else if (preFilter) b.open = preFilter[i];
        });
        if (!filtersOn) preFilter = null;
      }
      for (const h of heads) {
        let el = h.nextElementSibling, vis = false;
        while (el && !el.classList.contains("shop-head")) {
          const sec = el.classList.contains("group-sec") ? el : el.querySelector && el.querySelector(".group-sec");
          if (sec && !sec.hidden && !el.hidden) vis = true;
          el = el.nextElementSibling;
        }
        h.hidden = !vis;
      }
      const inkNote = wrap.querySelector("#ink-store-note");
      if (inkNote) {
        if (store || qTokens.length) {
          inkNote.hidden = false;
          inkNote.replaceChildren();
          if (qTokens.length) {
            const qText = (qEl && qEl.value.trim()) || "";
            inkNote.append(document.createTextNode(shown
              ? 'Showing inks that match "' + qText + '". '
              : 'No ink on the tracker matches "' + qText + '". '));
            const all = document.createElement("a");
            all.href = location.pathname + "#tracker";
            all.textContent = "Show all inks";
            inkNote.append(all);
          } else {
            const listed = [...wrap.querySelectorAll(".ink-card, .group-sec")].some(card => {
              const facets = parseFacets(card.getAttribute("data-listing-facets"));
              return facets.length ? facets.some(l => l.s === store) : (card.getAttribute("data-stores") || "").split(/\s+/).includes(store);
            });
            inkNote.textContent = shown ? "Showing inks this shop lists."
              : (listed ? "This shop has no matching ink for those filters." : "This shop has no ink on the tracker.");
          }
        } else {
          inkNote.hidden = true;
          inkNote.replaceChildren();
        }
      }
      if (empty) {
        empty.hidden = shown > 0;
        if (shown === 0) {
          const bits = [];
          if (qEl && qEl.value.trim()) bits.push('search "' + qEl.value.trim() + '"');
          if (store) bits.push("store");
          if (status) bits.push("status " + status);
          if (size) bits.push("size " + size);
          if (lang) bits.push("language " + lang);
          if (country) bits.push("country " + country);
          empty.replaceChildren();
          const qMiss = !!(qEl && qEl.value.trim() && !qTokens.length);
          empty.append(document.createTextNode(bits.length
            ? "Nothing matches " + bits.join(", ") + ". "
            : "Nothing on this page matches those filters. "));
          const clearBtn = document.createElement("button");
          clearBtn.type = "button";
          clearBtn.className = "filter-reset";
          clearBtn.setAttribute("data-filter", "reset");
          clearBtn.textContent = "Clear all filters";
          if (reset) clearBtn.addEventListener("click", () => reset.click());
          empty.append(clearBtn);
          if (qEl && qEl.value.trim()) empty.append(document.createTextNode(qMiss
            ? " Try searching in English, or clear the search."
            : " Edit the search or try a product name."));
        }
      }
      if (skipHash) skipHash = false;
      else { openGroupHash(!hashScrolled); hashScrolled = true; }
      renderPageChips();
      if (window.DropWatchSyncFilterChrome) {
        let activeCount = 0;
        if (qEl && qEl.value.trim()) activeCount++;
        if (storeEl && storeEl.value) activeCount++;
        if (statusEl && statusEl.value && !(instockEl && instockEl.checked && statusEl.value === "in_stock")) activeCount++;
        if (sizeEl && sizeEl.value) activeCount++;
        if (langEl && langEl.value) activeCount++;
        if (countryEl && countryEl.value) activeCount++;
        if (sortEl && sortEl.value && sortEl.value !== "status") activeCount++;
        if (instockEl && instockEl.checked) activeCount++;
        window.DropWatchSyncFilterChrome({
          activeCount,
          matchText,
        });
      }
      const toggleBtn = form.parentElement && form.parentElement.querySelector("[data-group-toggle]");
      bindGroupToggle(toggleBtn, wrap);
    };
    const schedule = (push, wait) => {
      clearTimeout(timer);
      timer = setTimeout(() => { filter(); write(push); }, wait);
    };
    read();
    // Old dot-grid links pointed at a shop heading (#shop-archerolive). The list is grouped
    // by product now, so that hash opens the store filter instead of a missing heading.
    const shopHash = () => {
      const m = /^shop-([A-Za-z0-9_-]+)$/.exec((location.hash || "").slice(1));
      if (!m || !storeEl) return false;
      if (![...storeEl.options].some(o => o.value === m[1])) return false;
      storeEl.value = m[1];
      return true;
    };
    const fromShop = shopHash();
    if (qEl) qEl.addEventListener("input", () => schedule(true, 250));
    if (storeEl) storeEl.addEventListener("input", () => schedule(true, 0));
    if (statusEl) statusEl.addEventListener("input", () => schedule(true, 0));
    if (sizeEl) sizeEl.addEventListener("input", () => schedule(true, 0));
    if (langEl) langEl.addEventListener("input", () => schedule(true, 0));
    if (countryEl) countryEl.addEventListener("input", () => schedule(true, 0));
    if (sortEl) sortEl.addEventListener("input", () => schedule(true, 0));
    if (instockEl) instockEl.addEventListener("change", () => schedule(true, 0));
    if (reset) reset.addEventListener("click", () => {
      if (qEl) qEl.value = "";
      if (storeEl) storeEl.value = "";
      availability.clear();
      if (sizeEl) sizeEl.value = "";
      if (langEl) langEl.value = "";
      if (countryEl) countryEl.value = "";
      if (sortEl) sortEl.value = "status";
      document.querySelectorAll("details.group-fold").forEach(d => { d.open = false; });
      brands.forEach(b => { b.open = false; });
      preFilter = null;
      skipHash = true;
      schedule(true, 0);
    });
    window.addEventListener("hashchange", () => {
      if (shopHash()) { filter(); const first = wrap.querySelector("details.group-fold:not([hidden])"); if (first) revealHash(first); return; }
      openGroupHash(true);
    });
    window.addEventListener("popstate", () => { clearTimeout(timer); read(); shopHash(); filter(); });
    filter();
    if (fromShop) {
      const first = wrap.querySelector("details.group-fold:not([hidden])");
      if (first) revealHash(first);
    }
    const pid = new URLSearchParams(location.search).get("product");
    const target = pid && document.getElementById(pid);
    if (target) { revealComparison(target); revealHash(target); }
  }
  // A #anchor inside a closed group (a guide section, a family, a product) opens that group.
  const openLinkedDetails = (scroll) => {
    const raw = (location.hash || "").slice(1);
    if (!raw) return;
    let id = raw;
    try { id = decodeURIComponent(raw); } catch (e) { return; }
    const el = document.getElementById(id);
    if (!el) return;
    let node = el;
    while (node) {
      if (node.tagName === "DETAILS") node.open = true;
      node = node.parentElement;
    }
    revealComparison(el);
    const signupBox = (el.id === "alerts" || el.id === "signup") ? (document.getElementById("alerts") || el) : el.closest("#alerts");
    if (signupBox) {
      const disclosure = signupBox.querySelector("details.signup-disclosure");
      if (disclosure) disclosure.open = true;
    }
    if (scroll) revealHash(el.id === "signup" ? (document.getElementById("alerts") || el) : el);
  };
  function revealHash(el) {
    // These destinations precede the sticky filters. Product anchors below them
    // still need the full masthead + filter offset in DropWatchRevealHash.
    const target = el.id === "tracker" ? listingsTitle
      : el.id === "trackers" ? document.getElementById("trackers-h")
      : el.id === "lamy-filters" ? el : null;
    if (target) {
      target.focus({ preventScroll: true });
      el.scrollIntoView({ block: "start" });
      return;
    }
    if (window.DropWatchRevealHash) window.DropWatchRevealHash(el);
    else {
      const box = el.closest("details") || el;
      const go = () => box.scrollIntoView({ block: "start" });
      go();
      requestAnimationFrame(go);
    }
  }
  window.addEventListener("hashchange", () => openLinkedDetails(true));
  openLinkedDetails(true);
  window.addEventListener("load", () => openLinkedDetails(true));
  // Shared search links from before #tracker was added still lead to results.
  if (listingsTitle && !location.hash) {
    const params = new URLSearchParams(location.search);
    if ((params.get("q") || params.get("store")) && !params.get("product")) {
      revealHash(document.getElementById("tracker"));
    }
  }
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => openLinkedDetails(true)).catch(() => {});
  // The HTML keeps report tables keyboard accessible without JS. Skip a Tab stop
  // when the columns fit, including after zoom, rotation or a font change.
  if (typeof ResizeObserver !== "undefined") {
    document.querySelectorAll(".report .table-wrap[aria-labelledby]").forEach(wrap => {
      const update = () => { wrap.tabIndex = wrap.scrollWidth > wrap.clientWidth ? 0 : -1; };
      const observer = new ResizeObserver(update);
      observer.observe(wrap);
      observer.observe(wrap.querySelector("table"));
      update();
    });
  }
  // Horizontal scrollers cannot use viewport sticky, so pin only tables near the viewport.
  // IntersectionObserver keeps the nearby set; scroll only measures those tables.
  let pinQueued = 0;
  const nearbyWraps = new Set();
  const wrapHidden = (wrap) => {
    if (!wrap) return true;
    if (wrap.hidden) return true;
    const closed = wrap.closest("details:not([open])");
    if (closed) return true;
    const hiddenHost = wrap.closest("[hidden]");
    return !!hiddenHost;
  };
  const observeTableWraps = () => {
    const wraps = [...document.querySelectorAll(".table-wrap")];
    if (typeof IntersectionObserver === "undefined") {
      wraps.forEach(w => nearbyWraps.add(w));
      return;
    }
    const io = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (entry.isIntersecting) nearbyWraps.add(entry.target);
        else nearbyWraps.delete(entry.target);
      });
      queuePin();
    }, { root: null, rootMargin: "80px 0px", threshold: 0 });
    wraps.forEach(w => { nearbyWraps.add(w); io.observe(w); });
    document.addEventListener("toggle", ev => {
      if (ev.target && ev.target.matches && ev.target.matches("details")) queuePin();
    }, true);
  };
  const pinTableHeads = () => {
    pinQueued = 0;
    const mastEl = document.querySelector(".masthead");
    if (!mastEl) return;
    const mast = mastEl.getBoundingClientRect().bottom;
    const viewH = window.innerHeight || 0;
    const wraps = typeof IntersectionObserver === "undefined" ? [...document.querySelectorAll(".table-wrap")] : [...nearbyWraps];
    const reads = [];
    for (const wrap of wraps) {
      const thead = wrap.querySelector("table.stock thead");
      if (!thead) continue;
      if (wrapHidden(wrap)) {
        reads.push({ thead, shift: 0, skip: true });
        continue;
      }
      const wr = wrap.getBoundingClientRect();
      if (wr.bottom < -80 || wr.top > viewH + 80) {
        reads.push({ thead, shift: 0, skip: true });
        continue;
      }
      const hr = thead.getBoundingClientRect();
      const room = wr.bottom - hr.height;
      let shift = 0;
      if (hr.top < mast && room > mast) shift = Math.min(mast - hr.top, Math.max(0, room - hr.top));
      reads.push({ thead, shift, skip: false });
    }
    for (const item of reads) {
      if (item.skip && item.thead.dataset.pinSkip === "1" && !item.shift) continue;
      const cells = item.thead.querySelectorAll("th");
      const next = item.shift ? "translateY(" + item.shift + "px)" : "";
      cells.forEach(th => { if (th.style.transform !== next) th.style.transform = next; });
      item.thead.dataset.pinSkip = item.shift ? "0" : "1";
    }
  };
  const raf = window.requestAnimationFrame ? window.requestAnimationFrame.bind(window) : (fn => setTimeout(fn, 16));
  const queuePin = () => { if (!pinQueued) pinQueued = raf(pinTableHeads); };
  observeTableWraps();
  window.addEventListener("scroll", queuePin, { passive: true });
  window.addEventListener("resize", queuePin);
  queuePin();
  window.DropWatchPin = { nearbyCount: () => nearbyWraps.size, pinTableHeads };
  // Keep the hosted signup visible until the local form is ready to handle verification.
  const signupForms = document.querySelectorAll("form[data-turnstile]");
  if (signupForms.length) {
    let verificationScript;
    const loadVerification = () => {
      if (verificationScript || window.turnstile) return;
      const ts = document.createElement("script");
      ts.src = "https://challenges.cloudflare.com/turnstile/v0/api.js";
      ts.async = true; ts.defer = true;
      ts.onerror = () => { ts.remove(); verificationScript = null; };
      verificationScript = ts;
      document.head.appendChild(ts);
    };
    loadVerification();
    signupForms.forEach(form => {
      const status = form.querySelector(".signup-status");
      const btn = form.querySelector("button[type=submit]");
      const say = (msg, ok) => {
        status.textContent = msg;
        status.hidden = false;
        status.dataset.state = ok ? "ok" : "error";
        const disclosure = form.closest("details.signup-disclosure");
        if (disclosure) disclosure.open = true;
      };
      // Kit only lets people who unsubscribed rejoin through its own form. The link is built here from this fixed URL,
      // never from the server reply; the reply only says whether to show it (rejoin: true on every success).
      const KIT_REJOIN = "https://stationery-drop-watch.kit.com/ada05fa216";
      const addRejoin = () => {
        const a = document.createElement("a");
        a.href = KIT_REJOIN; a.target = "_blank"; a.rel = "noopener"; a.textContent = "Rejoin here";
        status.append(" Unsubscribed before? ", a, ".");
      };
      const tokenOf = () => (form.querySelector("[name=cf-turnstile-response]") || {}).value || "";
      const choices = payload => {
        const fields = [...payload].filter(([key]) => key !== "cf-turnstile-response");
        return JSON.stringify([draftScope, fields]);
      };
      form.addEventListener("input", () => { if (!btn.disabled) status.hidden = true; });
      form.addEventListener("submit", async e => {
        e.preventDefault();
        if (btn.disabled) return;
        const watchingItem = draftScope === "draft" && watchedItems.length > 0;
        if (draftScope === "ask" && watchedItems.length) {
          say(scopePrompt(), false);
          form.querySelector(".draft-scope-use").focus();
          return;
        }
        if (!watchingItem && ![...form.querySelectorAll("input[name='tags[]']")].some(c => c.checked)) { say("Pick at least one tracker so we know what to email you about.", false); return; }
        // Take one snapshot. The widget may add its hidden input after submission starts.
        const payload = new FormData(form);
        const submitted = choices(payload);
        const changed = () => choices(new FormData(form)) !== submitted;
        if (watchingItem) payload.delete("tags[]");
        else { payload.delete("item"); payload.delete("items[]"); }
        payload.set("cadence", watchingItem ? "instant" : (payload.get("cadence") === "daily" ? "daily" : "instant"));
        btn.disabled = true;
        status.hidden = true;
        try {
          if (!tokenOf()) {
            loadVerification();
            say("Waiting for verification...", true);
            for (let i = 0; i < 40 && !tokenOf() && !changed(); i++) await new Promise(r => setTimeout(r, 250));
          }
          if (changed()) {
            say("Your choices changed during verification. Nothing was sent. Review your choices and try again.", false);
            return;
          }
          const token = tokenOf();
          if (!token) {
            say("Verification didn't finish. Your choices are still here. Select Notify me to retry or ", false);
            const link = document.createElement("a");
            link.href = KIT_REJOIN; link.target = "_blank"; link.rel = "noopener";
            link.textContent = "sign up on Kit";
            status.append(link, " using the options there. Tracker, watchlist and delivery choices here won't transfer.");
            return;
          }
          payload.set("cf-turnstile-response", token);
          say("Sending your request...", true);
          const controller = new AbortController();
          const timer = setTimeout(() => controller.abort(), 35000);
          let data;
          try {
            const res = await fetch(form.action, { method: "POST", body: payload, headers: { Accept: "application/json" }, signal: controller.signal });
            data = await res.json();
          } catch (err) {
            if (!controller.signal.aborted) throw err;
            say("We couldn't confirm your request in time. Check your inbox before trying again. Your choices are still here.", false);
            return;
          } finally {
            clearTimeout(timer);
          }
          say(data.message || "Something went wrong. Please try again.", !!data.ok);
          if (data.ok) {
            // Existing addresses get the same response even when nothing was applied.
            const manage = document.createElement("a");
            manage.href = "/api/email-prefs";
            manage.textContent = "Manage existing alerts";
            status.append(" Already subscribed? ", manage, " to update your choices.");
            if (data.rejoin === true) addRejoin();
            if (watchedItems.length) status.append(" Your watchlist draft is still here.");
            if (changed()) {
              status.append(" Your later edits weren't sent.");
            } else {
              form.querySelector("input[type=email]").value = "";
              if (watchedItems.length) { draftScope = "ask"; renderWatch(); }
            }
          }
        } catch (_) {
          say("We couldn't reach the server. Please try again.", false);
        } finally {
          if (window.turnstile) { try { window.turnstile.reset(); } catch (_) {} }
          btn.disabled = false;
          const bounds = form.getBoundingClientRect();
          if (bounds.top < innerHeight && bounds.bottom > 0) status.scrollIntoView({ block: "nearest" });
        }
      });
      form.closest(".signup-strip").classList.add("signup-ready");
    });
    const signupForm = document.querySelector("form.kit-signup-form");
    const storageNotice = document.createElement("p");
    storageNotice.className = "draft-storage-notice";
    storageNotice.setAttribute("role", "status");
    storageNotice.hidden = true;
    if (signupForm) signupForm.prepend(storageNotice);
    const scopeUse = signupForm && signupForm.querySelector(".draft-scope-use");
    const scopeDiscard = signupForm && signupForm.querySelector(".draft-scope-discard");
    const useLabel = scopeUse && scopeUse.textContent;
    const discardLabel = scopeDiscard && scopeDiscard.textContent;
    const writeItemFields = () => {
      if (!signupForm) return;
      const itemInput = signupForm.querySelector("input[name=item]");
      const fields = signupForm.querySelector(".item-watch-fields");
      const submitDraft = draftScope === "draft" && watchedItems.length;
      if (itemInput) itemInput.value = submitDraft && watchedItems[0] ? watchedItems[0].id : "";
      if (!fields) return;
      fields.replaceChildren();
      if (!submitDraft) return;
      watchedItems.forEach(it => {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = "items[]";
        input.value = it.id;
        fields.appendChild(input);
      });
    };
    const renderWatch = (opts) => {
      if (!signupForm) return;
      if (!signupForm.querySelector("button[type=submit]").disabled) signupForm.querySelector(".signup-status").hidden = true;
      const watch = signupForm.querySelector(".item-watch");
      const count = signupForm.querySelector(".item-watch-count");
      const chips = signupForm.querySelector(".item-watch-chips");
      const limitNote = signupForm.querySelector(".item-watch-limit");
      if (!watch || !count || !chips) return;
      const n = watchedItems.length;
      storageNotice.hidden = !draftUnsaved;
      storageNotice.textContent = !draftUnsaved ? "" : n ? pageDraftNotice :
        "We couldn't save the removal. An earlier draft may return when you reload.";
      if (n && !draftScope) draftScope = "ask";
      if (!n) draftScope = "";
      const asking = n > 0 && draftScope === "ask";
      const watching = n > 0 && draftScope === "draft";
      const scopeBox = signupForm.querySelector(".draft-scope");
      if (scopeBox) {
        scopeBox.hidden = !n;
        scopeUse.textContent = draftUnsaved ? "Use this draft" : useLabel;
        scopeDiscard.textContent = draftUnsaved ? "Discard this draft" : discardLabel;
        scopeUse.setAttribute("aria-pressed", String(watching));
        scopeBox.querySelector(".draft-scope-tracker").setAttribute("aria-pressed", String(draftScope === "tracker"));
        scopeDiscard.hidden = watching;
        const detail = scopeBox.querySelector(".draft-scope-detail");
        if (detail && asking && draftUnsaved) {
          detail.hidden = false;
          detail.textContent = "Use this temporary draft for instant item alerts or choose whole trackers below.";
        } else if (detail) {
          detail.hidden = !asking;
          const names = watchedItems.map(it => it.label).join(", ");
          detail.textContent = asking
            ? ("Choose instant alerts for your saved watchlist (" + names + ") or alerts for the trackers below.")
            : "";
        }
      }
      watch.hidden = !watching;
      signupForm.classList.toggle("item-mode", watching);
      count.textContent = `${n} of ${ITEM_WATCH_LIMIT} selected \u00b7 Alerts still need setup`;
      count.setAttribute("aria-live", "polite");
      chips.replaceChildren();
      watchedItems.forEach(it => {
        const li = document.createElement("li");
        li.className = "item-watch-chip";
        const label = document.createElement("span");
        label.className = "item-watch-chip-label";
        label.textContent = it.label;
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "item-watch-remove";
        remove.setAttribute("data-remove-item", it.id);
        remove.setAttribute("aria-label", "Remove " + it.label);
        remove.textContent = "\u00d7";
        li.append(label, remove);
        chips.appendChild(li);
      });
      if (limitNote && !(opts && opts.keepLimit)) limitNote.hidden = true;
      const instant = signupForm.querySelector('input[name=cadence][value=instant]');
      const daily = signupForm.querySelector('input[name=cadence][value=daily]');
      const cadenceNote = signupForm.querySelector(".item-cadence-note");
      if (watching) {
        if (!pageCadence) pageCadence = daily && daily.checked ? "daily" : "instant";
        try {
          if (!localStorage.getItem(CADENCE_KEY)) {
            localStorage.setItem(CADENCE_KEY, pageCadence);
          }
        } catch (e) {}
        if (instant) instant.checked = true;
        if (daily) { daily.checked = false; daily.disabled = true; }
        if (cadenceNote) cadenceNote.hidden = false;
      } else {
        if (daily) daily.disabled = false;
        if (cadenceNote) cadenceNote.hidden = true;
        let prev = pageCadence;
        try {
          prev = localStorage.getItem(CADENCE_KEY) || prev;
          if (!n) localStorage.removeItem(CADENCE_KEY);
        } catch (e) {}
        if (prev === "daily" && daily) { daily.checked = true; if (instant) instant.checked = false; }
        if (prev === "instant" && instant) { instant.checked = true; if (daily) daily.checked = false; }
        if (!n) pageCadence = "";
      }
      writeItemFields();
      syncAlertButtons();
      syncDraftBar();
      updateSignupSummary();
      const badge = document.querySelector("#alerts .signup-draft-badge");
      if (badge) {
        if (n) {
          badge.hidden = false;
          badge.textContent = n + " item" + (n === 1 ? "" : "s") + " in draft";
        } else {
          badge.hidden = true;
          badge.textContent = "";
        }
      }
      if (asking) {
        const box = document.getElementById("alerts");
        const disclosure = box && box.querySelector("details.signup-disclosure");
        if (disclosure) disclosure.open = true;
      }
    };
    const updateSignupSummary = () => {
      if (!signupForm) return;
      const summary = signupForm.querySelector(".signup-summary");
      if (!summary) return;
      if (draftScope === "draft" && watchedItems.length) {
        summary.textContent = watchedItems.length + " item" + (watchedItems.length === 1 ? "" : "s") + " \u00b7 Instant alerts";
        return;
      }
      if (draftScope === "ask" && watchedItems.length) {
        summary.textContent = scopePrompt();
        return;
      }
      const names = [...signupForm.querySelectorAll("input[name='tags[]']:checked")].map(box => (box.parentElement && box.parentElement.textContent || "").trim()).filter(Boolean);
      const picked = signupForm.querySelector("input[name=cadence]:checked");
      const cadence = picked && picked.value === "daily" ? "Daily roundup" : "Instant alerts";
      summary.textContent = (names.length ? names.join(", ") : "No trackers picked") + " \u00b7 " + cadence;
    };
    const confirmNear = (btn, msg) => {
      if (!btn) return;
      let note = btn.parentElement && btn.parentElement.querySelector(".watch-confirm");
      if (!note) {
        note = document.createElement("span");
        note.className = "watch-confirm";
        note.setAttribute("role", "status");
        btn.after(note);
      }
      note.textContent = msg;
    };
    const addWatchedItem = (item, label, btn) => {
      if (!signupForm || !item) return;
      const limitNote = signupForm.querySelector(".item-watch-limit");
      if (watchedItems.some(it => it.id === item)) {
        renderWatch();
        confirmNear(btn, "Already on your draft watchlist.");
        return;
      }
      if (watchedItems.length >= ITEM_WATCH_LIMIT) {
        if (limitNote) limitNote.hidden = false;
        renderWatch({ keepLimit: true });
        if (limitNote) limitNote.hidden = false;
        confirmNear(btn, "Draft list is full (10).");
        return;
      }
      watchedItems.push({ id: item, label: label || item });
      saveDraftWatch();
      draftScope = "draft";
      renderWatch();
      confirmNear(btn, draftUnsaved ? pageDraftNotice : "Added to draft watchlist.");
      const box = document.getElementById("alerts");
      const disclosure = box && box.querySelector("details.signup-disclosure");
      if (disclosure) disclosure.open = true;
    };
    const removeWatchedItem = (item, fromEl) => {
      const idx = watchedItems.findIndex(it => it.id === item);
      if (idx < 0) return;
      const original = fromEl && fromEl.parentElement &&
        Array.from(fromEl.parentElement.querySelectorAll("[data-alert-item]"))
          .find(el => el.getAttribute("data-alert-item") === item);
      watchedItems.splice(idx, 1);
      saveDraftWatch();
      document.querySelectorAll("[data-alert-item]").forEach(btn => {
        if ((btn.getAttribute("data-alert-item") || "") !== item) return;
        const note = btn.parentElement && btn.parentElement.querySelector(".watch-confirm");
        if (note) note.remove();
      });
      renderWatch();
      if (draftUnsaved && original) confirmNear(original, storageNotice.textContent);
      const next = (original && original.isConnected && original)
        || Array.from(document.querySelectorAll("[data-alert-item]")).find(el => el.getAttribute("data-alert-item") === item)
        || (fromEl && fromEl.parentElement && fromEl.parentElement.querySelector("button"))
        || document.querySelector(".item-watch-chip button, [data-alert-item]");
      if (next) next.focus({ preventScroll: true });
    };
    const clearWatchedItems = () => {
      watchedItems.splice(0, watchedItems.length);
      saveDraftWatch();
      draftScope = "";
      document.querySelectorAll(".watch-confirm").forEach(note => note.remove());
      renderWatch();
    };
    document.addEventListener("click", ev => {
      const trigger = ev.target.closest && ev.target.closest("[data-alert-item]");
      if (trigger) {
        ev.preventDefault();
        if (trigger.getAttribute("aria-disabled") === "true") return;
        addWatchedItem(trigger.getAttribute("data-alert-item") || "", trigger.getAttribute("data-alert-label") || "", trigger);
        return;
      }
      const remove = ev.target.closest && ev.target.closest("[data-remove-item]");
      if (remove) {
        ev.preventDefault();
        removeWatchedItem(remove.getAttribute("data-remove-item") || "", remove);
        return;
      }
      const clear = ev.target.closest && ev.target.closest(".item-watch-clear");
      if (clear) {
        ev.preventDefault();
        clearWatchedItems();
        return;
      }
      const choice = ev.target.closest && ev.target.closest(".draft-scope-use, .draft-scope-tracker");
      if (choice) {
        ev.preventDefault();
        draftScope = choice.classList.contains("draft-scope-use") ? "draft" : "tracker";
        renderWatch();
        return;
      }
      const discardDraft = ev.target.closest && ev.target.closest(".draft-scope-discard");
      if (discardDraft) {
        ev.preventDefault();
        clearWatchedItems();
      }
    });
    if (signupForm) {
      signupForm.addEventListener("change", ev => {
        const t = ev.target;
        if (t && t.name === "cadence" && watchedItems.length && draftScope !== "draft") {
          pageCadence = t.value;
          try { localStorage.setItem(CADENCE_KEY, t.value); } catch (_) {}
        }
        if (t && (t.name === "cadence" || t.name === "tags[]")) updateSignupSummary();
      });
    }
    document.addEventListener("click", ev => {
      const link = ev.target.closest && ev.target.closest('a[href="#alerts"], a[href="/#alerts"], a[href$="#alerts"]');
      if (!link || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      const href = link.getAttribute("href") || "";
      const here = location.pathname.replace(/index\.html$/, "") || "/";
      const targetPath = href.charAt(0) === "/" ? (href.split("#")[0] || "/") : here;
      const samePage = href.charAt(0) === "#" || targetPath === here || (targetPath === "/" && (here === "/" || here === ""));
      if (!samePage) return;
      const box = document.getElementById("alerts");
      if (!box) return;
      ev.preventDefault();
      const menu = link.closest("details.nav-menu");
      if (menu) menu.open = false;
      const disclosure = box.querySelector("details.signup-disclosure");
      if (disclosure) {
        disclosure.open = true;
        disclosure.querySelector("summary").focus({ preventScroll: true });
      }
      if (location.hash !== "#alerts") history.pushState(null, "", location.pathname + location.search + "#alerts");
      if (window.DropWatchRevealHash) window.DropWatchRevealHash(box);
      else box.scrollIntoView({ block: "start" });
    });
    if ((location.hash || "") === "#alerts" || (location.hash || "") === "#signup") {
      const box = document.getElementById("alerts");
      const disclosure = box && box.querySelector("details.signup-disclosure");
      if (disclosure) disclosure.open = true;
      if (box && window.DropWatchRevealHash) window.DropWatchRevealHash(box);
    }
    // A verified save in another tab or while this page was cached can remove draft items.
    const refreshDraft = () => {
      if (draftUnsaved) return;
      const before = JSON.stringify(watchedItems);
      loadDraftWatch();
      if (JSON.stringify(watchedItems) === before) return;
      draftScope = "";
      document.querySelectorAll(".watch-confirm").forEach(note => note.remove());
      renderWatch();
    };
    window.addEventListener("storage", e => { if (e.key === WATCH_KEY || e.key === null) refreshDraft(); });
    window.addEventListener("pageshow", e => { if (e.persisted) refreshDraft(); });
    renderWatch();
  }
  // Homepage Just restocked: All shows the first 3 rows; In stock now shows up to 3 matching
  // in-stock rows even when they sit below sold-out rows; See all reveals every matching row.
  const justFeed = document.querySelector(".just-restocks");
  if (justFeed) {
    const applyJustPreview = () => {
      const inOnly = !!(justFeed.querySelector(".restock-in") && justFeed.querySelector(".restock-in").checked);
      const expanded = justFeed.classList.contains("just-expanded") || location.hash === "#restocked-all" || location.hash === "#restocked";
      justFeed.classList.add("just-ready");
      justFeed.classList.toggle("just-expanded", expanded);
      let shown = 0;
      [...justFeed.querySelectorAll(".feed-item")].forEach(item => {
        const match = !inOnly || item.getAttribute("data-now") === "in_stock";
        const preview = match && (expanded || shown < 3);
        item.classList.toggle("just-over", !preview);
        if (match && preview) shown += 1;
      });
    };
    justFeed.querySelectorAll("input[name='hub-restocks-view']").forEach(el => el.addEventListener("change", () => {
      justFeed.classList.remove("just-expanded");
      if (location.hash === "#restocked-all" || location.hash === "#restocked") history.replaceState(null, "", location.pathname + location.search);
      applyJustPreview();
    }));
    window.addEventListener("hashchange", applyJustPreview);
    applyJustPreview();
  }
  // Brand jump links (dot grid, everyday notebooks, Field Notes, limited inks): open that block and scroll to it.
  // Instantly when the reader prefers reduced motion. A block hidden by a filter does not move.
  document.querySelectorAll("a[data-brand-jump]").forEach(a => a.addEventListener("click", ev => {
    const b = document.getElementById(a.dataset.brandJump);
    if (!b || ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
    ev.preventDefault();
    if (b.hidden) return;
    b.open = true;
    const calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    b.scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" });
    history.replaceState(null, "", location.pathname + location.search + "#" + b.id);
    const sum = b.querySelector("summary"); if (sum) sum.focus({ preventScroll: true });
  }));
  // find-item: homepage search. The index is fetched only from focus or input, never on load.
  const findInput = document.getElementById("find-q");
  if (findInput) {
    const findForm = document.getElementById("find-form");
    const findList = document.getElementById("find-list");
    const findCount = document.getElementById("find-count");
    const findActions = document.getElementById("find-actions");
    const findClear = document.getElementById("find-clear");
    let findData = null;
    let findIndexP = null;
    let active = -1;
    const fold = foldSearch;
    const loadFindIndex = () => {
      if (!findIndexP) {
        findIndexP = fetch("/data/search-index.json").then(r => {
          if (!r.ok) throw new Error("search index");
          return r.json();
        }).then(data => {
          if (!data || !Array.isArray(data.shops) || !Array.isArray(data.items) || !data.trackers) {
            throw new Error("Invalid search index");
          }
          findData = data;
          return data;
        }).catch(err => {
          findIndexP = null;
          findData = null;
          throw err;
        });
      }
      return findIndexP;
    };
    const say = (msg, showActions = false) => {
      if (findCount.textContent !== msg) findCount.textContent = msg;
      if (findActions) findActions.hidden = !showActions;
    };
    const options = () => [...findList.querySelectorAll('[role="option"]')];
    const closeList = () => {
      if (!findList.hidden) say("");
      findList.hidden = true;
      findInput.setAttribute("aria-expanded", "false");
      findInput.removeAttribute("aria-activedescendant");
      active = -1;
      options().forEach(el => el.setAttribute("aria-selected", "false"));
    };
    const noResults = () => {
      closeList();
      say("No matches. Try a different product or shop name.", true);
    };
    const fail = () => {
      closeList();
      say("Search is temporarily unavailable. Press Search to try again.", true);
    };
    if (findClear) findClear.addEventListener("click", () => {
      findInput.value = "";
      closeList();
      say("");
      findInput.focus();
    });
    const setActive = i => {
      const opts = options();
      if (!opts.length) return;
      if (i < 0) i = opts.length - 1;
      if (i >= opts.length) i = 0;
      opts.forEach((el, n) => el.setAttribute("aria-selected", n === i ? "true" : "false"));
      active = i;
      findInput.setAttribute("aria-activedescendant", opts[i].id);
      if (opts[i].scrollIntoView) opts[i].scrollIntoView({ block: "nearest" });
    };
    const activeLink = () => {
      if (active < 0 || findList.hidden) return "";
      const el = document.getElementById("find-opt-" + active);
      return el ? el.href : "";
    };
    // Result order when scores tie: trackers first, then Lamy releases, then guides.
    const TYPE_RANK = SEARCH_RANK;
    const tokensOf = searchTokens;
    const hayOf = item => itemHay(findData, item);
    const generalUrl = raw => destinationFromIndex(findData, raw);
    const render = () => {
      if (!findData) return;
      const raw = findInput.value.trim();
      const query = fold(raw);
      const tokens = tokensOf(raw);
      findList.replaceChildren();
      active = -1;
      findInput.removeAttribute("aria-activedescendant");
      if (!raw) { closeList(); say(""); return; }
      if (!tokens.length) { noResults(); return; }
      if (query.length < 2) { closeList(); say(""); return; }
      const category = categoryMatch(findData, tokens);
      const shopRows = [];
      if (!category) findData.shops.forEach(shop => {
        const name = fold(shop.n);
        if (!tokens.every(t => name.includes(t))) return;
        shop.p.forEach(page => shopRows.push({ n: shop.n, t: page.t, s: page.s, u: page.u + "#tracker" }));
      });
      shopRows.sort((a, b) => (fold(a.n).startsWith(query) ? 0 : 1) - (fold(b.n).startsWith(query) ? 0 : 1)
        || fold(a.n).localeCompare(fold(b.n)) || ((TYPE_RANK[a.t] ?? 9) - (TYPE_RANK[b.t] ?? 9)));
      const itemRows = findData.items.map(item => {
        if (category && item.t !== category) return null;
        const name = fold(item.n);
        const hay = hayOf(item);
        if (!tokens.every(t => hay.includes(t))) return null;
        let score = 30;
        if (name === query) score = 100;
        else if (name.startsWith(query)) score = 80;
        else if (tokens.every(t => name.includes(t))) score = 60;
        return { n: item.n, t: item.t, s: item.s, u: item.u, score };
      }).filter(Boolean).sort((a, b) => b.score - a.score || ((TYPE_RANK[a.t] ?? 9) - (TYPE_RANK[b.t] ?? 9)) || a.n.localeCompare(b.n));
      // Variants can share a destination. Keep the highest ranked suggestion.
      const rows = shopRows.slice(0, 3);
      const seen = new Set(rows.map(row => row.u));
      for (const row of itemRows) {
        if (seen.has(row.u)) continue;
        rows.push(row);
        seen.add(row.u);
        if (rows.length === 8) break;
      }
      if (!rows.length) { noResults(); return; }
      rows.forEach((row, i) => {
        const link = document.createElement("a");
        link.href = safeHref(row.u);
        link.id = "find-opt-" + i;
        link.setAttribute("role", "option");
        link.setAttribute("aria-selected", "false");
        const name = document.createElement("span");
        name.className = "find-name";
        name.textContent = row.n;
        const tag = document.createElement("span");
        tag.className = "find-tag";
        tag.textContent = findData.trackers[row.t].l;
        const sum = document.createElement("span");
        sum.className = "find-sum";
        sum.textContent = row.s;
        link.append(name, tag, sum);
        findList.append(link);
      });
      findList.hidden = false;
      findInput.setAttribute("aria-expanded", "true");
      say("Showing " + rows.length + (rows.length === 1 ? " suggestion" : " suggestions"));
    };
    findInput.addEventListener("focus", () => { loadFindIndex().then(render).catch(fail); });
    findInput.addEventListener("input", () => { loadFindIndex().then(render).catch(fail); });
    findInput.addEventListener("keydown", e => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (findList.hidden || !options().length) return;
        e.preventDefault();
        setActive(active + (e.key === "ArrowDown" ? 1 : -1));
      } else if (e.key === "Escape") {
        if (!findList.hidden) { e.preventDefault(); closeList(); }
        else if (findInput.value) { findInput.value = ""; say(""); }
      } else if (e.key === "Enter" && activeLink()) {
        e.preventDefault();
        location.href = activeLink();
      }
    });
    // Clicking an option follows its link. Only keyboard selection overrides
    // Enter, so moving the pointer over the menu never changes a submission.
    findForm.addEventListener("submit", e => {
      e.preventDefault();
      const raw = findInput.value.trim();
      if (raw.length < 2) {
        closeList();
        say("Enter at least two characters to search.", !!raw);
        return;
      }
      loadFindIndex().then(() => {
        if (findInput.value.trim() !== raw) return;
        const destination = generalUrl(raw);
        if (destination) location.href = destination;
        else noResults();
      }).catch(fail);
    });
    document.addEventListener("pointerdown", e => { if (!findForm.contains(e.target)) closeList(); });
    document.addEventListener("keydown", e => {
      const typing = e.target && e.target.closest && e.target.closest("input, textarea, select, [contenteditable='true']");
      if (typing) return;
      const slash = e.key === "/" && !e.metaKey && !e.ctrlKey && !e.altKey;
      const palette = (e.metaKey || e.ctrlKey) && !e.altKey && (e.key === "k" || e.key === "K");
      if (!slash && !palette) return;
      e.preventDefault();
      findInput.focus();
    });
  }
})();

// Lamy release calendar: search, line, shop and in-stock filters over every list. A shop or in-stock filter opens the
// matching cards' shop lists and highlights the matching shop; any match in Older releases opens that fold.
(function () {
  const root = document.getElementById("lamy-cal");
  if (!root) return;
  const panel = document.getElementById("lamy-filters");
  const q = document.getElementById("lamy-q"), line = document.getElementById("lamy-line");
  const shop = document.getElementById("lamy-shop"), inst = document.getElementById("lamy-instock");
  const older = document.getElementById("lamy-older"), count = document.getElementById("lamy-count");
  const lists = ["lamy-up-list", "lamy-rel-list", "lamy-older-list"].map(id => document.getElementById(id)).filter(Boolean);
  const all = [].slice.call(root.querySelectorAll(".lamy-entry"));
  if (!panel || !q) return;
  panel.hidden = false;
  const P = new URLSearchParams(location.search);
  if (P.get("q")) q.value = P.get("q");
  if (P.get("shop") && shop.querySelector('option[value="' + CSS.escape(P.get("shop")) + '"]')) shop.value = P.get("shop");
  if (inst && P.get("instock")) inst.checked = true;
  let wasActive = false;
  function matches(el, words, ln, sh, st) {
    if (ln && el.dataset.line !== ln) return false;
    const shops = (el.dataset.shops || "").split(" ").filter(Boolean);
    const inStock = (el.dataset.instock || "").split(" ").filter(Boolean);
    if (sh === "lamy-us") { if (!el.querySelector(".lamy-shop.maker")) return false; if (st && !inStock.length) return false; }
    else if (sh && st) { if (inStock.indexOf(sh) < 0) return false; }
    else if (sh) { if (shops.indexOf(sh) < 0) return false; }
    else if (st && !inStock.length) return false;
    const hay = el.dataset.q || "";
    return words.every(w => hay.indexOf(w) >= 0);
  }
  function render() {
    const words = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const ln = line.value, sh = shop.value, st = !!(inst && inst.checked);
    const active = !!(words.length || ln || sh || st);
    let shown = 0, olderHits = 0;
    all.forEach(el => {
      const ok = matches(el, words, ln, sh, st);
      el.hidden = !ok;
      if (ok) { shown++; if (older && older.contains(el)) olderHits++; }
      const det = el.querySelector(".lamy-shops");
      if (det && (sh || st)) det.open = ok;
      else if (det && wasActive && !active) det.open = false;
      el.querySelectorAll(".lamy-shoplist li").forEach(li => {
        const a = li.querySelector(".lamy-shop");
        const hit = ok && ((sh && li.dataset.store === sh) || (!sh && st && li.dataset.status === "in_stock")) && (!st || li.dataset.status === "in_stock");
        if (a) a.classList.toggle("hit", !!hit);
      });
      const mk = el.querySelector(".lamy-shop.maker");
      if (mk) mk.classList.toggle("hit", ok && sh === "lamy-us");
    });
    lists.forEach(list => {
      const sec = list.parentElement;
      const none = sec.querySelector(":scope > .lamy-nomatch");
      const items = list.querySelectorAll(".lamy-entry");
      const vis = [].filter.call(items, el => !el.hidden).length;
      if (none) none.hidden = !(active && items.length && !vis);
    });
    if (older) {
      if (active && olderHits) older.open = true;
      else if (wasActive && !active) older.open = false;
    }
    wasActive = active;
    count.textContent = active ? shown + " of " + all.length + " releases shown" : all.length + " releases";
  }
  [q, line, shop, inst].filter(Boolean).forEach(el => el.addEventListener("input", render));
  [line, shop, inst].filter(Boolean).forEach(el => el.addEventListener("change", render));
  render();
  // Search results link to a pen's card (#pen-<id>). A card in Older releases is inside a closed fold: open it, then scroll.
  const openPenHash = () => {
    let id = "";
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (_) { return; }
    const el = id && document.getElementById(id);
    if (!el || !root.contains(el)) return;
    if (older && older.contains(el) && !older.open) older.open = true;
    if (el.hidden) { q.value = ""; render(); }
    el.scrollIntoView({ block: "start" });
  };
  openPenHash();
  // Some browsers (WebKit) scroll to the fragment again once the page has loaded, before the fold opened; scroll once more.
  if (document.readyState !== "complete") window.addEventListener("load", openPenHash, { once: true });
  window.addEventListener("hashchange", openPenHash);
})();

// DMCA designated-agent phone and email on /terms/. The page stores character codes, not the address.
(function () {
  document.querySelectorAll("button.dmca-reveal").forEach(btn => {
    btn.addEventListener("click", () => {
      if (btn.getAttribute("aria-expanded") === "true") return;
      const value = (btn.getAttribute("data-chars") || "").split(",").filter(Boolean).map(n => String.fromCharCode(Number(n))).join("");
      if (!value) return;
      const link = document.createElement("a");
      link.className = "dmca-revealed";
      link.href = (btn.getAttribute("data-dmca") === "phone" ? "tel:" : "mailto:") + value;
      link.textContent = value;
      btn.setAttribute("aria-expanded", "true");
      btn.hidden = true;
      btn.after(link);
      link.focus();
    });
  });
})();

// Header disclosures (Trackers dropdown, mobile Menu): close on an outside click or tap, and on Escape
// (focus goes back to the summary). Both still open and close without JavaScript.
(function () {
  const sel = "details.nav-dropdown, details.nav-menu";
  const menu = document.querySelector("details.nav-menu");
  const rootEl = document.documentElement;
  const lockNav = () => {
    if (!menu || !menu.open || !rootEl || !rootEl.classList || rootEl.classList.contains("nav-locked")) return;
    rootEl.classList.add("nav-locked");
  };
  const unlockNav = () => {
    if (rootEl && rootEl.classList) rootEl.classList.remove("nav-locked");
  };
  const blockBackgroundScroll = (e) => {
    if (!rootEl || !rootEl.classList || !rootEl.classList.contains("nav-locked")) return;
    const panel = menu && menu.querySelector(".site-nav-panel");
    if (panel && panel.contains(e.target)) return;
    e.preventDefault();
  };
  document.addEventListener("wheel", blockBackgroundScroll, { passive: false });
  document.addEventListener("touchmove", blockBackgroundScroll, { passive: false });
  const syncNavLock = () => {
    if (menu && menu.open && window.matchMedia && window.matchMedia("(max-width: 900px)").matches) {
      const panel = menu.querySelector(".site-nav-panel");
      if (panel) panel.scrollTop = 0;
      lockNav();
    } else unlockNav();
  };
  if (menu) menu.addEventListener("toggle", syncNavLock);
  window.addEventListener("resize", () => {
    if (menu && window.matchMedia && !window.matchMedia("(max-width: 900px)").matches && menu.open) menu.open = false;
    syncNavLock();
  });
  document.addEventListener("focusin", e => {
    document.querySelectorAll(sel).forEach(d => {
      if (d.open && !d.contains(e.target)) d.open = false;
    });
    if (!menu?.open) unlockNav();
  });
  document.addEventListener("pointerdown", e => {
    document.querySelectorAll(sel + "[open]").forEach(d => { if (!d.contains(e.target)) d.open = false; });
  });
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape") return;
    document.querySelectorAll(sel + "[open]").forEach(d => {
      const had = d.contains(document.activeElement);
      d.open = false;
      if (had) { const s = d.querySelector("summary"); if (s) s.focus(); }
    });
    unlockNav();
  });
})();

