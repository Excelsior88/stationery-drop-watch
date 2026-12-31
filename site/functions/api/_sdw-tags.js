import { boundedFetch } from "../_deadline.js";
// Managed Kit tags for Stationery Drop Watch alerts. Unrelated Kit tags are never added or removed here.
export const TRACKER_TAGS = {
  "26280763": "Hobonichi",
  "26280764": "Dot grid journals",
  "26280765": "Limited-edition inks",
  "27283429": "Everyday notebooks",
  "27299974": "Field Notes",
  "27864106": "Tomoe River planners",
};
export const TAG_SLUGS = {
  "26280763": "hobonichi",
  "26280764": "dot-grid",
  "26280765": "inks",
  "27283429": "everyday-notebooks",
  "27299974": "field-notes",
  "27864106": "tomoe-river-planners",
};
export const CADENCE_TAGS = { instant: "27596425", daily: "27596334" };
export const INSTANT_TAG = CADENCE_TAGS.instant;
export const DAILY_TAG = CADENCE_TAGS.daily;
export const TRACKER_IDS = new Set(Object.keys(TRACKER_TAGS));
export const MIRROR_NAMES = new Set(Object.values(TAG_SLUGS).map((slug) => `instant:${slug}`));
export const MAX_WATCH_ITEMS = 10;

export function isManagedTag(tag) {
  const id = String(tag && tag.id || "");
  const name = String(tag && tag.name || "");
  if (TRACKER_IDS.has(id)) return true;
  if (id === INSTANT_TAG || id === DAILY_TAG) return true;
  if (MIRROR_NAMES.has(name)) return true;
  if (name.startsWith("item:")) return true;
  return false;
}

export async function kitRequest(env, method, path, body) {
  const headers = { "X-Kit-Api-Key": env.KIT_API_KEY, Accept: "application/json" };
  const init = { method, headers };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const { status, text } = await boundedFetch(env, `https://api.kit.com/v4${path}`, init,
    async (r) => ({ status: r.status, text: await r.text() }));
  if (!text) return { status, data: null, jsonOk: false, empty: true };
  try {
    return { status, data: JSON.parse(text), jsonOk: true, empty: false };
  } catch (_) {
    return { status, data: null, jsonOk: false, empty: false };
  }
}

function kitReadOk(listed) {
  return !!(listed && listed.status === 200 && listed.jsonOk && listed.data && typeof listed.data === "object");
}

function kitWriteOk(result) {
  if (!result) return false;
  // A provider error can arrive while the write is still being applied.
  // Follow the existing timeout path so a second save waits for lease expiry.
  if (result.status >= 500) throw new Error("Kit write outcome unknown");
  if (result.status === 204) return true;
  return (result.status === 200 || result.status === 201) && result.jsonOk;
}

function paginationStep(pag) {
  if (!pag || !pag.has_next_page) return { done: true };
  const cursor = pag.end_cursor;
  if (cursor == null || String(cursor).trim() === "") return { error: true };
  return { after: String(cursor) };
}

function validKitId(id) {
  if (id == null) return false;
  const value = String(id).trim();
  return !!value && value !== "undefined" && value !== "null";
}

export async function listSubscriberTags(env, subId) {
  const tags = [];
  let after = "";
  for (let pageNum = 0; pageNum < 20; pageNum++) {
    const qs = after ? `?per_page=1000&after=${encodeURIComponent(after)}` : "?per_page=1000";
    const listed = await kitRequest(env, "GET", `/subscribers/${subId}/tags${qs}`);
    if (!kitReadOk(listed) || !Array.isArray(listed.data.tags)) return null;
    tags.push(...listed.data.tags);
    const step = paginationStep(listed.data.pagination);
    if (step.error) return null;
    if (step.done) return tags;
    after = step.after;
  }
  return null;
}

async function ensureNamedTag(env, name, current) {
  // Reuse only a unique exact match from this subscriber's fresh tag read.
  // Do not cache tags between requests or infer an ID from a similar label.
  const matches = current.filter(tag => tag.name === name);
  if (matches.length === 1 && /^[1-9][0-9]*$/.test(String(matches[0].id))) {
    return String(matches[0].id);
  }
  const ensured = await kitRequest(env, "POST", "/tags", { name });
  if (!kitWriteOk(ensured) || ensured.status === 204) return "";
  const id = ensured.data && ensured.data.tag && ensured.data.tag.id;
  return validKitId(id) ? String(id) : "";
}

async function addTag(env, tagId, subId) {
  const tagged = await kitRequest(env, "POST", `/tags/${tagId}/subscribers/${subId}`, {});
  return kitWriteOk(tagged) && tagged.status !== 204;
}

async function removeTag(env, tagId, subId) {
  const removed = await kitRequest(env, "DELETE", `/tags/${tagId}/subscribers/${subId}`);
  if (removed.status === 404) return true;
  if (removed.status === 204) return true;
  return kitWriteOk(removed);
}

function failResult({ reason, added = [], removed = [], failed = null, partial = false } = {}) {
  return { ok: false, reason: reason || "kit", added, removed, failed, partial: !!partial };
}

// Apply the latest intended tracker / item / cadence selection. Adds missing managed tags
// before removing stale ones, so a mid-save Kit failure never leaves a subscriber with
// zero alerts when they still had active alerts. Tags outside the SDW set stay untouched.
// Item watches force instant. More than MAX_WATCH_ITEMS is refused instead of truncated.
export async function reconcileManagedTags(env, subId, { tags = [], items = [], cadence = "instant" } = {}) {
  const current = await listSubscriberTags(env, subId);
  if (!current) return failResult({ reason: "load" });
  const wantedItems = [];
  const seenItems = new Set();
  for (const item of items) {
    const id = String(item || "").trim();
    if (!id || seenItems.has(id)) continue;
    seenItems.add(id);
    wantedItems.push(id);
  }
  if (wantedItems.length > MAX_WATCH_ITEMS) {
    return failResult({ reason: "limit" });
  }
  const itemMode = wantedItems.length > 0;
  const wantedCadence = itemMode ? "instant" : (cadence === "daily" ? "daily" : "instant");
  const wantedIds = new Set();
  const wantedNames = new Map();

  if (itemMode) {
    for (const item of wantedItems) {
      const name = `item:${item}`;
      const id = await ensureNamedTag(env, name, current);
      if (!id) return failResult({ reason: "ensure", failed: { op: "ensure", name } });
      wantedIds.add(id);
      wantedNames.set(id, name);
    }
  } else {
    for (const tid of tags) {
      if (!TRACKER_IDS.has(String(tid))) continue;
      wantedIds.add(String(tid));
    }
    if (wantedCadence === "instant") {
      for (const tid of tags) {
        const slug = TAG_SLUGS[String(tid)];
        if (!slug) continue;
        const name = `instant:${slug}`;
        const id = await ensureNamedTag(env, name, current);
        if (!id) return failResult({ reason: "ensure", failed: { op: "ensure", name } });
        wantedIds.add(id);
        wantedNames.set(id, name);
      }
    }
  }
  wantedIds.add(CADENCE_TAGS[wantedCadence]);

  const added = [];
  const removed = [];
  const held = new Map(current.map((tag) => [String(tag.id), tag]));
  for (const id of wantedIds) {
    if (held.has(id)) continue;
    if (!(await addTag(env, id, subId))) {
      return failResult({
        reason: "add",
        added,
        removed,
        failed: { op: "add", id },
        partial: added.length > 0,
      });
    }
    added.push(id);
  }
  for (const tag of current) {
    if (!isManagedTag(tag)) continue;
    const id = String(tag.id);
    if (wantedIds.has(id)) continue;
    if (!(await removeTag(env, id, subId))) {
      return failResult({
        reason: "remove",
        added,
        removed,
        failed: { op: "remove", id },
        partial: true,
      });
    }
    removed.push(id);
  }
  return { ok: true, added, removed, failed: null, partial: false };
}

export function reconcileSucceeded(result) {
  return result === true || !!(result && result.ok);
}

function uniqueWantedItems(items) {
  const wantedItems = [];
  const seenItems = new Set();
  for (const item of items || []) {
    const id = String(item || "").trim();
    if (!id || seenItems.has(id)) continue;
    seenItems.add(id);
    wantedItems.push(id);
  }
  return wantedItems;
}

function uniqueWantedTrackers(tags) {
  const wanted = [];
  const seen = new Set();
  for (const tid of tags || []) {
    const id = String(tid);
    if (!TRACKER_IDS.has(id) || seen.has(id)) continue;
    seen.add(id);
    wanted.push(id);
  }
  return wanted;
}

// Read back the subscriber's Kit tags and confirm the intended SDW selection is
// fully present (and stale managed tags are gone) before a confirmation email
// is allowed to go out. Unrelated Kit tags are ignored.
export async function verifyManagedTags(env, subId, intent) {
  return managedTagsMatch(await listSubscriberTags(env, subId), intent);
}

export function managedTagsMatch(current, { tags = [], items = [], cadence = "instant" } = {}) {
  if (!current) return false;
  const wantedItems = uniqueWantedItems(items);
  if (wantedItems.length > MAX_WATCH_ITEMS) return false;
  const itemMode = wantedItems.length > 0;
  const wantedCadence = itemMode ? "instant" : (cadence === "daily" ? "daily" : "instant");
  const heldIds = new Set(current.map((tag) => String(tag.id)));
  const heldNames = new Set(current.map((tag) => String(tag.name || "")));

  if (itemMode) {
    for (const item of wantedItems) {
      if (!heldNames.has(`item:${item}`)) return false;
    }
    for (const tag of current) {
      const name = String(tag.name || "");
      if (name.startsWith("item:") && !wantedItems.includes(name.slice(5))) return false;
    }
    if (!heldIds.has(INSTANT_TAG) || heldIds.has(DAILY_TAG)) return false;
    for (const tid of TRACKER_IDS) {
      if (heldIds.has(tid)) return false;
    }
    for (const name of MIRROR_NAMES) {
      if (heldNames.has(name)) return false;
    }
    return true;
  }

  const wantedTrackers = uniqueWantedTrackers(tags);
  if (!wantedTrackers.length) return false;
  for (const tid of wantedTrackers) {
    if (!heldIds.has(tid)) return false;
  }
  for (const tid of TRACKER_IDS) {
    if (!wantedTrackers.includes(tid) && heldIds.has(tid)) return false;
  }
  if (!heldIds.has(CADENCE_TAGS[wantedCadence])) return false;
  const otherCadence = wantedCadence === "daily" ? INSTANT_TAG : DAILY_TAG;
  if (heldIds.has(otherCadence)) return false;
  if (wantedCadence === "instant") {
    for (const tid of wantedTrackers) {
      const slug = TAG_SLUGS[tid];
      if (!slug || !heldNames.has(`instant:${slug}`)) return false;
    }
    for (const [tid, slug] of Object.entries(TAG_SLUGS)) {
      if (!wantedTrackers.includes(tid) && heldNames.has(`instant:${slug}`)) return false;
    }
  } else {
    for (const name of MIRROR_NAMES) {
      if (heldNames.has(name)) return false;
    }
  }
  for (const tag of current) {
    if (String(tag.name || "").startsWith("item:")) return false;
  }
  return true;
}

export async function findSubscriberByEmail(env, email) {
  let after = "";
  let match = null;
  for (let pageNum = 0; pageNum < 20; pageNum++) {
    const qs = `?email_address=${encodeURIComponent(email)}&status=all${after ? `&after=${encodeURIComponent(after)}` : ""}`;
    const listed = await kitRequest(env, "GET", `/subscribers${qs}`);
    if (!kitReadOk(listed) || !Array.isArray(listed.data.subscribers)) return { error: true };
    for (const row of listed.data.subscribers) {
      if (!row || typeof row !== "object") return { error: true };
      if (String(row.email_address || "").trim().toLowerCase() !== email) continue;
      if (String(row.state || "") === "active" && !validKitId(row.id)) return { error: true };
      match = row;
    }
    const step = paginationStep(listed.data.pagination);
    if (step.error) return { error: true };
    if (step.done) return { sub: match };
    after = step.after;
  }
  return { error: true };
}

export function selectionFromTags(tags) {
  const held = Array.isArray(tags) ? tags : [];
  const trackers = [];
  const items = [];
  const seen = new Set();
  let cadence = "instant";
  for (const tag of held) {
    const id = String(tag.id || "");
    const name = String(tag.name || "");
    if (TRACKER_IDS.has(id)) trackers.push(id);
    if (name.startsWith("item:")) {
      const item = name.slice(5);
      if (item && !seen.has(item)) {
        seen.add(item);
        items.push(item);
      }
    }
    if (id === DAILY_TAG) cadence = "daily";
  }
  if (held.some((tag) => String(tag.id) === INSTANT_TAG)) cadence = "instant";
  return { trackers, items, cadence, overLimit: items.length > MAX_WATCH_ITEMS };
}
