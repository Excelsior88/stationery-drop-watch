/* Restock and last-check instants. The HTML text is Eastern Time. This rewrites
   time.time-instant elements into the visitor's zone, and time.time-elapsed
   elements into a live relative age. Editorial dates are not marked and stay put.
   A missing zone, a bad timestamp, or any thrown error leaves the Eastern Time text. */
(function (root) {
  // A timestamp with no Z or numeric offset is not a known instant. Date() would
  // read it as the visitor's zone and silently move it. Leave the Eastern Time text.
  function hasExplicitZone(iso) {
    return /(?:Z|[+-]\d{2}:\d{2})$/i.test(iso);
  }

  // A tracker can contain thousands of times. Keep the formatters within
  // one render so changing zone, locale or calendar year cannot reuse them.
  function instantFormatter(timeZone, locale, now) {
    var nowDate = now ? new Date(now) : new Date();
    if (isNaN(nowDate.getTime())) nowDate = new Date();
    var yearFmt = new Intl.DateTimeFormat("en-US", { timeZone: timeZone, year: "numeric" });
    var currentYear = yearFmt.format(nowDate);
    var formats = {};
    return function (iso) {
      if (typeof iso !== "string" || iso.indexOf("T") < 0 || !hasExplicitZone(iso)) return null;
      var date = new Date(iso);
      if (isNaN(date.getTime())) return null;
      try {
        var showYear = yearFmt.format(date) !== currentYear;
        if (!formats[showYear]) {
          var opt = {
            timeZone: timeZone, month: "short", day: "numeric",
            hour: "numeric", minute: "2-digit", hour12: true, timeZoneName: "short"
          };
          if (showYear) opt.year = "numeric";
          formats[showYear] = new Intl.DateTimeFormat(locale || "en-US", opt);
        }
        return instantText(formats[showYear].formatToParts(date));
      } catch (e) {
        return null;
      }
    };
  }

  function formatInstant(iso, timeZone, locale, now) {
    if (!timeZone) return null;
    try {
      return instantFormatter(timeZone, locale, now)(iso);
    } catch (e) {
      return null;
    }
  }

  function instantText(parts) {
    function val(type) {
      var out = "";
      for (var i = 0; i < parts.length; i++) if (parts[i].type === type) out += parts[i].value;
      return out;
    }
    var month = val("month"), day = val("day"), year = val("year");
    var hour = val("hour"), minute = val("minute"), period = val("dayPeriod"), zone = val("timeZoneName");
    if (!month || !day || !hour || !minute || !zone) return null;
    var datePart = year ? month + " " + day + ", " + year : month + " " + day;
    var clock = period ? hour + ":" + minute + " " + period : hour + ":" + minute;
    return datePart + ", " + clock + " " + zone;
  }

  function formatElapsed(iso, now) {
    if (typeof iso !== "string" || iso.indexOf("T") < 0 || !hasExplicitZone(iso)) return null;
    var date = new Date(iso);
    if (isNaN(date.getTime())) return null;
    var nowDate = now ? new Date(now) : new Date();
    if (isNaN(nowDate.getTime())) nowDate = new Date();
    var secs = Math.max(0, Math.floor((nowDate.getTime() - date.getTime()) / 1000));
    var mins = Math.floor(secs / 60);
    if (mins < 1) return "just now";
    if (mins < 60) return mins + " min ago";
    var hours = Math.floor(mins / 60);
    if (hours < 24) return hours === 1 ? "1 hr ago" : hours + " hr ago";
    var days = Math.floor(hours / 24);
    return days === 1 ? "1 day ago" : days + " days ago";
  }

  function applyLocalTimes(doc, timeZone, locale, now) {
    if (!doc || !doc.querySelectorAll || !timeZone) return 0;
    var nodes = doc.querySelectorAll("time.time-instant[datetime]");
    if (!nodes.length) return 0;
    var format;
    try {
      format = instantFormatter(timeZone, locale, now);
    } catch (e) {
      return 0;
    }
    var n = 0;
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      var text = format(el.getAttribute("datetime"));
      if (!text) continue;
      el.textContent = text;
      n++;
    }
    return n;
  }

  function applyElapsedTimes(doc, now) {
    if (!doc || !doc.querySelectorAll) return 0;
    var nodes = doc.querySelectorAll("time.time-elapsed[datetime]");
    var n = 0;
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      var text = formatElapsed(el.getAttribute("datetime"), now);
      if (!text) continue;
      el.textContent = text;
      n++;
    }
    return n;
  }

  function zoneNote(converted, total) {
    if (!total || !converted) return null;
    if (converted === total) return "Times are labeled in your time zone.";
    return "Each time names its zone. Eastern Time was not switched.";
  }

  var elapsedTimer = 0;
  function stopElapsedClock() {
    if (elapsedTimer) {
      clearInterval(elapsedTimer);
      elapsedTimer = 0;
    }
  }
  function tickElapsed(doc) {
    try { applyElapsedTimes(doc || root.document); } catch (e) {}
  }
  function startElapsedClock(doc) {
    var page = doc || root.document;
    if (!page) return;
    tickElapsed(page);
    stopElapsedClock();
    if (page.hidden) return;
    elapsedTimer = setInterval(function () {
      if (page.hidden) return;
      tickElapsed(page);
    }, 45000);
  }

  function showLocalTimes(doc) {
    try {
      var page = doc || root.document;
      var zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (!page || !page.querySelectorAll) return;
      if (zone) {
        var nodes = page.querySelectorAll("time.time-instant[datetime]");
        var converted = applyLocalTimes(page, zone, (root.navigator && root.navigator.language) || "en-US");
        var note = zoneNote(converted, nodes.length);
        if (note) {
          var labels = page.querySelectorAll(".time-zone-note");
          for (var i = 0; i < labels.length; i++) labels[i].textContent = note;
        }
      }
      if (page === root.document || !doc) startElapsedClock(page);
      else applyElapsedTimes(page);
    } catch (e) {}
  }

  if (root.document && root.document.addEventListener) {
    root.document.addEventListener("visibilitychange", function () {
      if (root.document.hidden) stopElapsedClock();
      else startElapsedClock(root.document);
    });
  }

  var api = {
    formatInstant: formatInstant, formatElapsed: formatElapsed,
    applyLocalTimes: applyLocalTimes, applyElapsedTimes: applyElapsedTimes,
    showLocalTimes: showLocalTimes, zoneNote: zoneNote, hasExplicitZone: hasExplicitZone,
    startElapsedClock: startElapsedClock, stopElapsedClock: stopElapsedClock
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.DropWatchTime = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
