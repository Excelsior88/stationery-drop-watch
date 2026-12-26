/* Management-page helpers for /api/email-prefs. Reads a local draft watchlist only after review. */
(function () {
  const WATCH_KEY = "sdw-draft-watchlist";
  const form = document.getElementById("prefs-manage");
  if (!form) return;

  const held = new Set([...form.querySelectorAll('input[name="items[]"]:checked')].map((el) => el.value));
  const addList = document.getElementById("add-item-list");
  const draftBox = document.getElementById("draft-import");
  const draftList = document.getElementById("draft-import-list");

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

  function ensureAddCheckbox(id, label) {
    if (!addList || !id) return;
    if (form.querySelector('input[name="items[]"][value="' + CSS.escape(id) + '"]')) return;
    const wrap = document.createElement("label");
    wrap.setAttribute("data-add-item", id);
    wrap.setAttribute("data-add-label", label || id);
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = "items[]";
    input.value = id;
    wrap.appendChild(input);
    wrap.appendChild(document.createTextNode(" " + (label || id)));
    if (addList.querySelector(".muted")) addList.innerHTML = "";
    addList.appendChild(wrap);
  }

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
    apply.textContent = "Add reviewed draft items";
    apply.addEventListener("click", function () {
      draftList.querySelectorAll("input[data-draft-item]:checked").forEach((el) => {
        const id = el.value;
        const text = (el.parentNode && el.parentNode.textContent) || id;
        ensureAddCheckbox(id, text.trim());
        const box = form.querySelector('input[name="items[]"][value="' + CSS.escape(id) + '"]');
        if (box) box.checked = true;
      });
    });
    draftBox.appendChild(apply);
  }
})();
