"use strict";
const assert = require("assert");
const { formatInstant, applyLocalTimes, formatElapsed, applyElapsedTimes } = require("../site/assets/local-time.js");

const NOW = "2026-06-15T15:00:00Z";

function at(iso, zone) {
  return formatInstant(iso, zone, "en-US", NOW);
}

assert.equal(at("2026-11-08T08:14:52Z", "America/New_York"), "Nov 8, 3:14 AM EST");
assert.equal(at("2026-11-08T08:14:52Z", "America/Los_Angeles"), "Nov 8, 12:14 AM PST");
assert.equal(at("2026-11-08T08:14:52Z", "Europe/London"), "Nov 8, 8:14 AM GMT");
assert.equal(at("2026-11-08T08:14:52Z", "Asia/Tokyo"), "Nov 8, 5:14 PM GMT+9");

// US spring-forward, 2026-03-08. 06:30Z is still EST. 07:30Z is EDT.
assert.equal(at("2026-03-08T06:30:00Z", "America/New_York"), "Mar 8, 1:30 AM EST");
assert.equal(at("2026-03-08T07:30:00Z", "America/New_York"), "Mar 8, 3:30 AM EDT");
// US fall-back, 2026-11-01. 05:30Z is still EDT. 06:30Z is EST.
assert.equal(at("2026-11-01T05:30:00Z", "America/New_York"), "Nov 1, 1:30 AM EDT");
assert.equal(at("2026-11-01T06:30:00Z", "America/New_York"), "Nov 1, 1:30 AM EST");

// Same instant, previous local date in New York and the same calendar day in Tokyo.
assert.equal(at("2026-11-08T04:30:00Z", "America/New_York"), "Nov 7, 11:30 PM EST");
assert.equal(at("2026-11-08T04:30:00Z", "Asia/Tokyo"), "Nov 8, 1:30 PM GMT+9");

// Year boundary. The frozen "now" is 2026, so 2025 is shown.
assert.equal(at("2026-01-01T04:30:00Z", "America/New_York"), "Dec 31, 2025, 11:30 PM EST");
assert.equal(at("2026-01-01T04:30:00Z", "Asia/Tokyo"), "Jan 1, 1:30 PM GMT+9");

for (const bad of ["", "2026-11-08", "not-a-time", "2026-13-40T00:00:00Z", null, undefined,
                   "2026-11-08T08:14:52", "2026-11-08T08:14:52.5", "2026-11-08T08:14:52+0000"]) {
  assert.equal(formatInstant(bad, "America/New_York", "en-US", NOW), null);
}
assert.equal(at("2026-11-08T08:14:52+00:00", "America/New_York"), "Nov 8, 3:14 AM EST");
const { zoneNote } = require("../site/assets/local-time.js");
assert.equal(zoneNote(0, 3), null);
assert.equal(zoneNote(3, 3), "Times are labeled in your time zone.");
assert.equal(zoneNote(1, 3), "Each time names its zone. Eastern Time was not switched.");
assert.equal(formatInstant("2026-11-08T08:14:52Z", "", "en-US", NOW), null);
assert.equal(formatInstant("2026-11-08T08:14:52Z", "Not/AZone", "en-US", NOW), null);

function el(attrs, text) {
  const attributes = Object.assign({}, attrs);
  return {
    getAttribute(name) { return attributes[name] || null; },
    textContent: text
  };
}
const editorial = el({}, "Aug 25, 2026");
const instant = el({ class: "time-instant", datetime: "2026-11-08T08:14:52Z" }, "Nov 8, 3:14 AM ET");
const broken = el({ class: "time-instant", datetime: "nope" }, "Nov 8, 3:14 AM ET");
const unzoned = el({ class: "time-instant", datetime: "2026-11-08T08:14:52" }, "Nov 8, 3:14 AM ET");
const root = {
  querySelectorAll(sel) {
    assert.equal(sel, "time.time-instant[datetime]");
    return [instant, broken, unzoned];
  }
};
assert.equal(applyLocalTimes(root, "Asia/Tokyo", "en-US", NOW), 1);
assert.equal(instant.textContent, "Nov 8, 5:14 PM GMT+9");
assert.equal(instant.getAttribute("datetime"), "2026-11-08T08:14:52Z");
assert.equal(broken.textContent, "Nov 8, 3:14 AM ET");
assert.equal(unzoned.textContent, "Nov 8, 3:14 AM ET");
assert.equal(editorial.textContent, "Aug 25, 2026");
assert.equal(applyLocalTimes(root, "", "en-US", NOW), 0);

assert.equal(formatElapsed("2026-06-15T14:56:00Z", NOW), "4 min ago");
assert.equal(formatElapsed("2026-06-15T14:20:00Z", NOW), "40 min ago");
assert.equal(formatElapsed("2026-06-15T13:50:00Z", NOW), "1 hr ago");
assert.equal(formatElapsed("2026-06-15T14:59:30Z", NOW), "just now");
assert.equal(formatElapsed("2026-06-14T15:00:00Z", NOW), "1 day ago");
assert.equal(formatElapsed("2026-11-08T08:14:52", NOW), null);

const elapsed = el({ class: "time-elapsed", datetime: "2026-06-15T14:56:00Z" }, "Jun 15, 10:56 AM ET");
const elapsedRoot = {
  querySelectorAll(sel) {
    assert.equal(sel, "time.time-elapsed[datetime]");
    return [elapsed];
  }
};
assert.equal(applyElapsedTimes(elapsedRoot, NOW), 1);
assert.equal(elapsed.textContent, "4 min ago");
assert.equal(applyElapsedTimes(elapsedRoot, "2026-06-15T15:40:00Z"), 1);
assert.equal(elapsed.textContent, "44 min ago");
assert.equal(applyElapsedTimes(elapsedRoot, "2026-06-15T16:00:00Z"), 1);
assert.equal(elapsed.textContent, "1 hr ago");

// Rendering a tracker with many listings should allocate a fixed number of
// formatters per pass, even across a year boundary or DST change.
const batch = Array.from({length: 1404}, (_, i) => el({datetime: [
  "2026-11-01T05:30:00Z", "2026-11-01T06:30:00Z", "2026-01-01T04:30:00Z"
][i % 3]}, "unchanged"));
const batchRoot = {querySelectorAll: () => batch};
const nativeFormat = Intl.DateTimeFormat;
let allocated = 0;
try {
  Intl.DateTimeFormat = new Proxy(nativeFormat, {
    construct(target, args) {
      allocated++;
      return Reflect.construct(target, args);
    }
  });
  assert.equal(applyLocalTimes(batchRoot, "America/New_York", "en-US", NOW), batch.length);
  assert.ok(allocated <= 3, `Created ${allocated} formatters for a single tracker`);
  assert.deepEqual(batch.slice(0, 3).map(n => n.textContent), [
    "Nov 1, 1:30 AM EDT", "Nov 1, 1:30 AM EST", "Dec 31, 2025, 11:30 PM EST"
  ]);
  assert.equal(applyLocalTimes(batchRoot, "Asia/Tokyo", "en-US", NOW), batch.length);
  assert.equal(batch[2].textContent, "Jan 1, 1:30 PM GMT+9");
  assert.equal(applyLocalTimes(batchRoot, "Asia/Tokyo", "en-US", "2027-01-01T00:00:00Z"), batch.length);
  assert.equal(batch[2].textContent, "Jan 1, 2026, 1:30 PM GMT+9");
} finally {
  Intl.DateTimeFormat = nativeFormat;
}

console.log("local-time tests ok");
