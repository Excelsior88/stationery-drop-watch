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
  const r = await fetch(`https://api.kit.com/v4${path}`, init);
  let data = null;
  try { data = await r.json(); } catch (_) { /* empty body, including 204 */ }
  return { status: r.status, data };
}

export async function listSubscriberTags(env, subId) {
  const tags = [];
  let after = "";
  for (let pageNum = 0; pageNum < 20; pageNum++) {
    const qs = after ? `?per_page=1000&after=${encodeURIComponent(after)}` : "?per_page=1000";
    const listed = await kitRequest(env, "GET", `/subscribers/${subId}/tags${qs}`);
    if (listed.status !== 200) return null;
    const pageTags = Array.isArray(listed.data && listed.data.tags) ? listed.data.tags : [];
    tags.push(...pageTags);
    const pag = listed.data && listed.data.pagination;
    if (!pag || !pag.has_next_page || !pag.end_cursor) return tags;
    after = String(pag.end_cursor);
  }
  return null;
}

async function ensureNamedTag(env, name) {
  const ensured = await kitRequest(env, "POST", "/tags", { name });
  if (ensured.status !== 200 && ensured.status !== 201) return "";
  const id = ensured.data && ensured.data.tag && ensured.data.tag.id;
  return id ? String(id) : "";
}

async function addTag(env, tagId, subId) {
  const tagged = await kitRequest(env, "POST", `/tags/${tagId}/subscribers/${subId}`, {});
  return tagged.status === 200 || tagged.status === 201;
}

async function removeTag(env, tagId, subId) {
  const removed = await kitRequest(env, "DELETE", `/tags/${tagId}/subscribers/${subId}`);
  return removed.status === 204 || removed.status === 200 || removed.status === 404;
}

// Apply the latest intended tracker / item / cadence selection. Adds missing managed tags and
// removes stale managed tags. Tags outside the SDW set stay untouched. Item watches force instant.
export async function reconcileManagedTags(env, subId, { tags = [], items = [], cadence = "instant" } = {}) {
  const current = await listSubscriberTags(env, subId);
  if (!current) return false;
  const wantedItems = items.slice(0, MAX_WATCH_ITEMS);
  const itemMode = wantedItems.length > 0;
  const wantedCadence = itemMode ? "instant" : (cadence === "daily" ? "daily" : "instant");
  const wantedIds = new Set();
  const wantedNames = new Map();

  if (itemMode) {
    for (const item of wantedItems) {
      const name = `item:${item}`;
      const id = await ensureNamedTag(env, name);
      if (!id) return false;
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
        const id = await ensureNamedTag(env, name);
        if (!id) return false;
        wantedIds.add(id);
        wantedNames.set(id, name);
      }
    }
  }
  wantedIds.add(CADENCE_TAGS[wantedCadence]);

  const held = new Map(current.map((tag) => [String(tag.id), tag]));
  for (const id of wantedIds) {
    if (held.has(id)) continue;
    if (!(await addTag(env, id, subId))) return false;
  }
  for (const tag of current) {
    if (!isManagedTag(tag)) continue;
    const id = String(tag.id);
    if (wantedIds.has(id)) continue;
    if (!(await removeTag(env, id, subId))) return false;
  }
  return true;
}

export async function findSubscriberByEmail(env, email) {
  const listed = await kitRequest(env, "GET", `/subscribers?email_address=${encodeURIComponent(email)}&status=all`);
  if (listed.status !== 200) return { error: true };
  const subs = Array.isArray(listed.data && listed.data.subscribers) ? listed.data.subscribers : [];
  const sub = subs.find((s) => String(s.email_address || "").trim().toLowerCase() === email) || null;
  return { sub };
}

export function selectionFromTags(tags) {
  const held = Array.isArray(tags) ? tags : [];
  const trackers = [];
  const items = [];
  let cadence = "instant";
  for (const tag of held) {
    const id = String(tag.id || "");
    const name = String(tag.name || "");
    if (TRACKER_IDS.has(id)) trackers.push(id);
    if (name.startsWith("item:")) items.push(name.slice(5));
    if (id === DAILY_TAG) cadence = "daily";
  }
  if (held.some((tag) => String(tag.id) === INSTANT_TAG)) cadence = "instant";
  return { trackers, items: items.slice(0, MAX_WATCH_ITEMS), cadence };
}
