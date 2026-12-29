/* Management-page helpers for /api/email-prefs. Search stays on the page so unsaved choices survive. */
(function () {
  const WATCH_KEY = "sdw-draft-watchlist";
  const receipt = document.getElementById("confirmed-watch-items");
  if (receipt) {
    try {
      const confirmed = new Set(JSON.parse(receipt.dataset.items));
      const draft = JSON.parse(localStorage.getItem(WATCH_KEY) || "[]");
      if (!Array.isArray(draft)) return;
      const remaining = draft.filter(row => !row || !confirmed.has(row.id));
      if (remaining.length === draft.length) return;
      if (remaining.length) {
        localStorage.setItem(WATCH_KEY, JSON.stringify(remaining));
      } else {
        localStorage.removeItem(WATCH_KEY);
        localStorage.removeItem("sdw-draft-cadence");
      }
      receipt.textContent = "Saved items were removed from the watchlist draft on this device.";
      receipt.hidden = false;
    } catch (_) { /* Storage may be unavailable. The verified save still succeeded. */ }
    return;
  }
  const form = document.getElementById("prefs-manage");
  if (!form) return;

  const MAX_ITEMS = Number(form.getAttribute("data-max-items") || "10") || 10;
  const ADD_MATCH_LIMIT = 25;
  const addList = document.getElementById("add-item-list");
  const addNote = document.getElementById("add-item-note");
  const selectedList = document.getElementById("selected-item-list");
  const draftBox = document.getElementById("draft-import");
  const draftList = document.getElementById("draft-import-list");
  const searchForm = document.getElementById("item-search");
  const searchInput = document.getElementById("item-search-q");
  const clearSearch = document.getElementById("item-search-clear");
  const catalogRoot = document.getElementById("eligible-catalog");
  const trackerFieldset = document.getElementById("tracker-fieldset");
  const trackerNote = document.getElementById("tracker-scope-note");
  const cadenceNote = document.getElementById("item-cadence-note");
  const daily = document.getElementById("prefs-cadence-daily") || form.querySelector('input[name="mode"][value="daily"]');
  const instant = form.querySelector('input[name="mode"][value="instant"]');
  const summary = document.getElementById("prefs-summary");
  const limitNote = document.getElementById("item-limit-note");
  const trackerBoxes = () => [...form.querySelectorAll('input[name="tags[]"]')];

  let previousCadence = null;
  let previousTrackers = null;
  let itemModeOn = selectedIds().length > 0;

  function catalogRows() {
    if (!catalogRoot) return [];
    return [...catalogRoot.querySelectorAll("li[data-id]")].map((row) => ({
      id: String(row.getAttribute("data-id") || "").trim(),
      label: String(row.getAttribute("data-label") || row.getAttribute("data-id") || "").trim(),
    })).filter((row) => row.id);
  }

  const catalog = catalogRows();
  const labels = new Map(catalog.map((row) => [row.id, row.label || row.id]));

  function searchTokens(value) {
    return String(value || "")
      .toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, " ")
      .trim()
      .split(/\s+/)
      .filter(Boolean);
  }

  function selectedBoxes() {
    return [...form.querySelectorAll('input[name="items[]"]:checked')];
  }

  function selectedIds() {
    const seen = new Set();
    const ids = [];
    selectedBoxes().forEach((el) => {
      if (!el.value || seen.has(el.value)) return;
      seen.add(el.value);
      ids.push(el.value);
    });
    return ids;
  }

  function itemLabel(id) {
    if (labels.has(id)) return labels.get(id);
    const held = form.querySelector('[data-held-item="' + CSS.escape(id) + '"]');
    if (held) return (held.textContent || id).trim();
    return id;
  }

  function currentQuery() {
    return searchInput ? String(searchInput.value || "") : "";
  }

  function matchingRows(query, held) {
    const q = String(query || "").trim().toLowerCase();
    const tokens = searchTokens(q);
    const heldSet = new Set(held);
    const rows = catalog.filter((row) => !heldSet.has(row.id));
    const matched = !q
      ? rows
      : tokens.length
        ? rows.filter((row) => {
          const hay = searchTokens(String(row.label || "") + " " + String(row.id || "")).join(" ");
          return tokens.every((tok) => hay.includes(tok));
        })
        : [];
    return { q, total: matched.length, rows: matched.slice(0, ADD_MATCH_LIMIT) };
  }

  function renderSelected() {
    if (!selectedList) return;
    const ids = selectedIds();
    selectedList.replaceChildren();
    if (!ids.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.id = "selected-empty";
      empty.textContent = "No currently monitored individual items are selected.";
      selectedList.appendChild(empty);
      return;
    }
    ids.forEach((id) => {
      const wrap = document.createElement("label");
      wrap.setAttribute("data-held-item", id);
      const input = document.createElement("input");
      input.type = "checkbox";
      input.name = "items[]";
      input.value = id;
      input.checked = true;
      wrap.appendChild(input);
      wrap.appendChild(document.createTextNode(" " + itemLabel(id)));
      selectedList.appendChild(wrap);
    });
  }

  function renderAddList() {
    if (!addList) return;
    const held = selectedIds();
    const add = matchingRows(currentQuery(), held);
    addList.replaceChildren();
    if (!add.rows.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = add.q ? "No eligible items match that search." : "No eligible items to show.";
      addList.appendChild(empty);
    } else {
      add.rows.forEach((row) => {
        const wrap = document.createElement("label");
        wrap.setAttribute("data-add-item", row.id);
        wrap.setAttribute("data-add-label", row.label);
        const input = document.createElement("input");
        input.type = "checkbox";
        input.name = "items[]";
        input.value = row.id;
        if (held.length >= MAX_ITEMS) input.disabled = true;
        wrap.appendChild(input);
        wrap.appendChild(document.createTextNode(" " + row.label));
        addList.appendChild(wrap);
      });
    }
    if (addNote) {
      const note = add.q
        ? (add.total ? `Showing ${add.rows.length} of ${add.total} matching eligible items.` : "No eligible items match that search.")
        : `Search by product name to add an eligible item. Showing ${add.rows.length} of ${add.total} items you can still add.`;
      addNote.textContent = note + " Only currently monitored products can be added.";
    }
    if (limitNote) limitNote.hidden = held.length < MAX_ITEMS;
  }

  function trackerNames() {
    return trackerBoxes()
      .filter((box) => box.checked)
      .map((box) => ((box.parentNode && box.parentNode.textContent) || "").trim())
      .filter(Boolean);
  }

  function updateSummary() {
    if (!summary) return;
    const ids = selectedIds();
    if (ids.length) {
      summary.textContent = ids.map(itemLabel).join(", ") + " · Instant alerts";
      return;
    }
    const names = trackerNames();
    const cadence = daily && daily.checked ? "Daily roundup" : "Instant alerts";
    summary.textContent = (names.length ? names.join(", ") : "No trackers picked") + " · " + cadence;
  }

  function setTrackersDisabled(disabled) {
    if (trackerFieldset) trackerFieldset.disabled = !!disabled;
    trackerBoxes().forEach((box) => { box.disabled = !!disabled; });
  }

  function syncItemMode() {
    const ids = selectedIds();
    const watching = ids.length > 0;
    if (watching) {
      if (!itemModeOn) {
        previousCadence = daily && daily.checked ? "daily" : "instant";
        previousTrackers = trackerBoxes().map((box) => ({ value: box.value, checked: box.checked }));
      }
      if (instant) instant.checked = true;
      if (daily) {
        daily.checked = false;
        daily.disabled = true;
      }
      trackerBoxes().forEach((box) => { box.checked = false; });
      setTrackersDisabled(true);
      if (trackerNote) trackerNote.hidden = false;
      if (cadenceNote) cadenceNote.hidden = false;
    } else {
      if (daily) daily.disabled = false;
      setTrackersDisabled(false);
      if (itemModeOn && previousTrackers) {
        previousTrackers.forEach((row) => {
          const box = form.querySelector('input[name="tags[]"][value="' + CSS.escape(row.value) + '"]');
          if (box) box.checked = !!row.checked;
        });
      }
      if (itemModeOn && previousCadence === "daily" && daily) {
        daily.checked = true;
        if (instant) instant.checked = false;
      } else if (itemModeOn && previousCadence === "instant" && instant) {
        instant.checked = true;
        if (daily) daily.checked = false;
      }
      if (trackerNote) trackerNote.hidden = true;
      if (cadenceNote) cadenceNote.hidden = true;
      previousCadence = null;
      previousTrackers = null;
    }
    itemModeOn = watching;
    updateSummary();
  }

  function refresh() {
    renderSelected();
    renderAddList();
    syncItemMode();
  }

  function ensureSelected(id, label) {
    if (!id) return false;
    if (selectedIds().includes(id)) return true;
    if (selectedIds().length >= MAX_ITEMS) {
      if (limitNote) limitNote.hidden = false;
      return false;
    }
    if (label) labels.set(id, label);
    if (selectedList && selectedList.querySelector("#selected-empty")) selectedList.replaceChildren();
    const wrap = document.createElement("label");
    wrap.setAttribute("data-held-item", id);
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = "items[]";
    input.value = id;
    input.checked = true;
    wrap.appendChild(input);
    wrap.appendChild(document.createTextNode(" " + (label || itemLabel(id))));
    if (selectedList) selectedList.appendChild(wrap);
    return true;
  }

  form.addEventListener("change", function (event) {
    const target = event.target;
    if (!target || target.name !== "items[]") {
      if (target && (target.name === "tags[]" || target.name === "mode")) updateSummary();
      return;
    }
    if (target.checked) {
      const already = selectedIds().filter((id) => id !== target.value);
      if (already.length >= MAX_ITEMS) {
        target.checked = false;
        if (limitNote) limitNote.hidden = false;
        renderAddList();
        return;
      }
      const label = (target.parentNode && target.parentNode.getAttribute("data-add-label"))
        || ((target.parentNode && target.parentNode.textContent) || "").trim()
        || target.value;
      ensureSelected(target.value, label);
    }
    refresh();
  });

  if (searchForm) {
    searchForm.addEventListener("submit", function (event) {
      event.preventDefault();
      renderAddList();
      updateSummary();
    });
  }
  if (searchInput) {
    searchInput.addEventListener("input", function () {
      renderAddList();
    });
  }
  if (clearSearch) {
    clearSearch.addEventListener("click", function () {
      if (searchInput) searchInput.value = "";
      renderAddList();
    });
  }

  function readDraft() {
    try {
      const raw = JSON.parse(localStorage.getItem(WATCH_KEY) || "[]");
      if (!Array.isArray(raw)) return [];
      return raw
        .map((row) => ({
          id: String((row && row.id) || "").trim(),
          label: String((row && row.label) || "").trim(),
        }))
        .filter((row) => row.id);
    } catch (_) {
      return [];
    }
  }

  const held = new Set(selectedIds());
  const draft = readDraft().filter((row) => !held.has(row.id));
  if (draftBox && draftList && draft.length) {
    draftBox.hidden = false;
    draft.forEach((row) => {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = row.id;
      input.setAttribute("data-draft-item", row.id);
      label.appendChild(input);
      label.appendChild(document.createTextNode(" " + (row.label || row.id)));
      draftList.appendChild(label);
    });
    const apply = document.createElement("button");
    apply.type = "button";
    apply.className = "btn";
    apply.id = "draft-import-apply";
    apply.textContent = "Add reviewed draft items";
    apply.addEventListener("click", function () {
      draftList.querySelectorAll("input[data-draft-item]:checked").forEach((el) => {
        const id = el.value;
        const text = (el.parentNode && el.parentNode.textContent) || id;
        ensureSelected(id, text.trim());
      });
      refresh();
    });
    draftBox.appendChild(apply);
  }

  refresh();
})();
