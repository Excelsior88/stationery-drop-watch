#!/usr/bin/env python3
"""Write this run's NEW restock changes (in data/changes.json but not in HEAD's copy).

Every new restock per restock_rule.is_restock_event is included (sold_out/coming_soon ->
in_stock or preorder; limited-edition inks too, from data/inks/changes.json, tagged
tracker=inks), except Traveler's Company and MIDORI (removed Nov 19, 2026).
There is no product, cover, or Weeks filter, and no cooldown: two restocks are two alerts.
The webhook body is that list plus the run clock.

--only stock|ink limits the list to that checker. --exclude FILE drops changes already pinged
this run (same at/store/label/to key). --pending FILE adds unresolved webhook events from a
previous run. --mark-pinged FRESH PINGED records them after a ping succeeds. --live-ready
stock|ink FRESH exits 0 only when the live site already shows each change: the change is in
the live changes file, and the stock row matches the change's `to` status with status_since
equal to the change time. The checker workflow deploys that section, waits for this check,
and only then pings. The end-of-run ping passes --exclude so it does not send a change that
this check already released.
"""
import datetime
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import catalog  # noqa: E402
from restock_rule import is_restock_event  # noqa: E402  # SDW-11 shared with build_site


def key(change):
    return "|".join(str(change.get(k, "")) for k in ("at", "store_id", "label", "to"))


def event_id(change):
    """Stable identifier for webhook dedupe. Includes the listing URL."""
    return "|".join(str(change.get(k, "")) for k in ("at", "store_id", "url", "label", "to"))


# Removed at TRAVELER'S COMPANY USA's request on Nov 19, 2026: never alert or email for these, even if a row comes back.
TAKEDOWN_SECTIONS = ("travelers", "midori")
TAKEDOWN_STORES = {"travelerscompanyusa", "mdproductusa"}  # the two brands' own stores


def _link_only_ids():
    """Shops flagged "link_only" in stores.json: no checks, so never an alert, even if a stray event exists."""
    try:
        return {s["id"] for s in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "stores.json")))["stores"] if s.get("link_only")}
    except (OSError, ValueError, KeyError):
        return set()


LINK_ONLY_STORES = _link_only_ids()


# Sections held back from the drop-alert webhook because the box-side alert code does not know them yet. Field Notes was held
# on Dec 12, 2026 until facts.py, send_email.py and a Kit tag handled "fieldnotes"; all three do now (Kit tag field-notes,
# 27299974, owner t3046u), so Field Notes restocks go to that tag only and the hold is empty. Indie Tomoe River planners
# were held on Dec 26, 2026 until Kit tag tomoe-river-planners (27864106) existed; that tag is live, so the hold is empty.
# Add a section here again if a new tracker lands before its Kit tag and alert routing exist.
ALERT_HOLD_SECTIONS = ()


def held(change):
    return change.get("section") in ALERT_HOLD_SECTIONS


def taken_down(change):
    return (change.get("section") in TAKEDOWN_SECTIONS or change.get("store_id") in TAKEDOWN_STORES
            or change.get("store_id") in LINK_ONLY_STORES)


def _cwd_catalog():
    """Catalog files in the working tree. Fixture repos without stores.json skip the URL filter."""
    stores_path = Path("stores.json") if os.path.exists("stores.json") else None
    inks_path = Path("inks.json") if os.path.exists("inks.json") else None
    return stores_path, inks_path


def catalog_allows_stock(change):
    """Active notification rows must still be in the current catalog when stores.json is present."""
    stores_path, _ = _cwd_catalog()
    if stores_path is None:
        return True
    try:
        return catalog.notification_stock_change(change, catalog.load_stores(stores_path))
    except (OSError, ValueError, KeyError, TypeError):
        return True


def catalog_allows_ink(change):
    stores_path, inks_path = _cwd_catalog()
    if stores_path is None or inks_path is None:
        return not change.get("hidden")
    try:
        stores = catalog.load_stores(stores_path)
        inks = catalog.load_inks(inks_path)
        if not inks.get("inks"):
            return not change.get("hidden")
        return catalog.notification_ink_change(change, stores, inks)
    except (OSError, ValueError, KeyError, TypeError):
        return not change.get("hidden")


def fresh_in_stock(old, new):
    """New restocks not already in HEAD's copy (shared rule with the site counter)."""
    seen = {key(change) for change in old}
    return [change for change in new
            if is_restock_event(change) and key(change) not in seen
            and not taken_down(change) and not held(change)]


def fresh_ink_in_stock(old, new):
    """New ink restocks, tagged tracker=inks (and section=inks so the email step picks the inks tag).

    Same rule as fresh_in_stock (restock_rule.is_restock_event). ink_tracker.check only writes a change
    when a listing it already had a status for flips, so a newly tracked ink never produces an event. Hidden rows
    (ink_tracker marks them hidden) never alert."""
    seen = {key(change) for change in old}
    out = []
    for change in new:
        if (not is_restock_event(change) or change.get("hidden") or key(change) in seen
                or taken_down(change)):
            continue
        out.append(dict(change, tracker="inks", section="inks"))
    return out


def synthetic_test_change(run_at):
    """Diagnostic payload for workflow_dispatch test_ping. Never sourced from live stock files."""
    return {
        "at": run_at,
        "store_id": "sdw-test",
        "store": "Stationery Drop Watch",
        "label": "Diagnostic test ping",
        "url": "https://stationerydropwatch.com/",
        "from": "sold_out",
        "to": "in_stock",
        "test": True,
    }


def webhook_body(changes, run_at, test=False):
    tagged = []
    for change in changes:
        row = dict(change)
        row["id"] = event_id(row)
        tagged.append(row)
    body = {"source": "stationery-drop-watch", "run_at": run_at, "changes": tagged}
    if test:
        body["test"] = True
    return body


def without_pinged(changes, pinged):
    """Drop changes already sent this run. The key is the event itself (at, store, label, to), not a time bucket."""
    seen = {key(change) for change in pinged if isinstance(change, dict)}
    return [change for change in changes if key(change) not in seen]


# The drop-alert ingest reads these live files and ignores a webhook item that is not in them yet.
LIVE_ORIGIN = "https://stationerydropwatch.com"
LIVE_FILES = {
    "stock": ("/data/changes.json", "/data/stock.json"),
    "ink": ("/data/inks/changes.json", "/data/inks/stock.json"),
}


def _same_change(row, change):
    return all(row.get(k) == change.get(k) for k in ("at", "store_id", "label", "url", "to"))


def _recorded_row(row, change):
    """The checker wrote this row: status matches the change's `to`, and status_since is the change time."""
    return (row.get("store_id") == change.get("store_id") and row.get("url") == change.get("url")
            and row.get("label") == change.get("label") and row.get("status") == change.get("to")
            and row.get("status_since") == change.get("at"))


def missing_on_live(changes, change_rows, stock_rows):
    """URLs whose change is not in the live changes file, or whose stock row is not the checker's record.

    An empty list means every change is recorded. Both files have to agree; one is not enough.
    """
    change_rows = change_rows if isinstance(change_rows, list) else []
    stock_rows = stock_rows if isinstance(stock_rows, list) else []
    missing = []
    for change in changes:
        on_file = any(_same_change(row, change) for row in change_rows if isinstance(row, dict))
        on_row = any(_recorded_row(row, change) for row in stock_rows if isinstance(row, dict))
        if not (on_file and on_row):
            missing.append(change.get("url") or change.get("label") or "?")
    return missing


def fetch_json(url, opener=None):
    req = urllib.request.Request(url, headers={
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "User-Agent": "stationery-drop-watch-live-check",
    })
    open_ = opener or urllib.request.urlopen
    with open_(req, timeout=20) as resp:
        return json.load(resp)


def live_documents(kind, fetch=None, origin=LIVE_ORIGIN):
    """(change rows, stock rows) from the live site. kind is stock or ink."""
    if kind not in LIVE_FILES:
        raise SystemExit("--live-ready kind must be stock or ink")
    fetch = fetch or fetch_json
    changes_path, stock_path = LIVE_FILES[kind]
    change_doc = fetch(origin + changes_path)
    stock_doc = fetch(origin + stock_path)
    change_rows = change_doc if isinstance(change_doc, list) else []
    stock_rows = stock_doc.get("products") if isinstance(stock_doc, dict) else []
    return change_rows, stock_rows


def wait_until_live(kind, changes, timeout_s=90, interval_s=10, fetch=None, sleep=None, origin=LIVE_ORIGIN):
    """Poll the live files until every change is recorded, or the timeout. Returns the URLs still missing."""
    sleep = time.sleep if sleep is None else sleep
    started = time.monotonic()
    while True:
        try:
            missing = missing_on_live(changes, *live_documents(kind, fetch=fetch, origin=origin))
        except Exception as exc:
            print(f"live check: {type(exc).__name__}: {exc}", file=sys.stderr)
            missing = [change.get("url") or "?" for change in changes] or ["live check failed"]
        if not missing:
            return []
        if time.monotonic() - started >= timeout_s:
            return missing
        sleep(interval_s)


def live_ready_file(kind, path, timeout_s=90, interval_s=10):
    with open(path) as fh:
        changes = json.load(fh)
    if not isinstance(changes, list):
        raise SystemExit(f"{path} is not a list of changes")
    missing = wait_until_live(kind, changes, timeout_s=timeout_s, interval_s=interval_s)
    if missing:
        print("live site is missing: " + ", ".join(missing), file=sys.stderr)
        return 1
    print(f"live site has {len(changes)} {kind} restock(s)")
    return 0


def mark_pinged(fresh_path, pinged_path):
    """Append this ping's changes to the run's sent list. A second mark of the same event does not duplicate the row."""
    with open(fresh_path) as fh:
        fresh = json.load(fh)
    try:
        with open(pinged_path) as fh:
            old = json.load(fh)
    except (OSError, ValueError):
        old = []
    if not isinstance(old, list):
        old = []
    merged = without_pinged(fresh, old)
    with open(pinged_path, "w") as fh:
        json.dump(old + merged, fh, indent=1)
    print(f"marked {len(merged)} already-pinged", file=sys.stderr)
    return 0


def load_changes(path, history_if_uncommitted):
    """(old, new) for one changes file.

    history_if_uncommitted: a file that is not in HEAD yet is all history (ink, True) or all new (stock, False).
    """
    new = json.load(open(path))
    try:
        old = json.loads(subprocess.run(["git", "show", "HEAD:" + path], capture_output=True, text=True, check=True).stdout)
    except subprocess.CalledProcessError:
        old = new if history_if_uncommitted else []
    return old, new


def merge_pending(fresh, pending, only=None):
    """Add unresolved pending events that are not already in this run's fresh list."""
    seen = {event_id(change) for change in fresh}
    out = list(fresh)
    for change in pending:
        if only == "stock" and (change.get("tracker") == "inks" or change.get("section") == "inks"):
            continue
        if only == "ink" and not (change.get("tracker") == "inks" or change.get("section") == "inks"):
            continue
        if event_id(change) in seen:
            continue
        if not is_restock_event(change):
            continue
        out.append(change)
        seen.add(event_id(change))
    return out


def fresh_changes(only=None, pending_path=None):
    """New restock changes versus HEAD. only='stock' or only='ink' reads just that checker."""
    if only not in (None, "stock", "ink"):
        raise SystemExit("--only must be stock or ink")
    fresh = []
    if only != "ink":
        old, new = load_changes("data/changes.json", False)
        fresh += [change for change in fresh_in_stock(old, new) if catalog_allows_stock(change)]
    if only != "stock":
        ink_path = "data/inks/changes.json"
        if os.path.exists(ink_path):
            ink_old, ink_new = load_changes(ink_path, True)
            fresh += [change for change in fresh_ink_in_stock(ink_old, ink_new) if catalog_allows_ink(change)]
    if pending_path and os.path.exists(pending_path):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import deliver_webhook
        fresh = merge_pending(fresh, deliver_webhook.pending_changes(pending_path, only=only), only=only)
    return fresh


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    only = None
    exclude = None
    pending = "data/pending-webhooks.json"
    args = []
    i = 0
    while i < len(argv):
        if argv[i] == "--only":
            if i + 1 >= len(argv):
                raise SystemExit("--only needs stock or ink")
            only = argv[i + 1]
            i += 2
        elif argv[i] == "--exclude":
            if i + 1 >= len(argv):
                raise SystemExit("--exclude needs a file")
            exclude = argv[i + 1]
            i += 2
        elif argv[i] == "--pending":
            if i + 1 >= len(argv):
                raise SystemExit("--pending needs a file")
            pending = argv[i + 1]
            i += 2
        elif argv[i] == "--no-pending":
            pending = None
            i += 1
        elif argv[i] == "--mark-pinged":
            if i + 2 >= len(argv):
                raise SystemExit("--mark-pinged needs the fresh file and the sent file")
            return mark_pinged(argv[i + 1], argv[i + 2])
        elif argv[i] == "--live-ready":
            if i + 2 >= len(argv):
                raise SystemExit("--live-ready needs stock or ink, and the fresh file")
            return live_ready_file(argv[i + 1], argv[i + 2])
        elif argv[i] == "--test-ping":
            if i + 1 >= len(argv):
                raise SystemExit("--test-ping needs an output file")
            run_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            body = webhook_body([synthetic_test_change(run_at)], run_at, test=True)
            json.dump(body, open(argv[i + 1], "w"))
            print("test ping payload written")
            return 0
        else:
            args.append(argv[i])
            i += 1
    if args and args[0] == "--webhook":
        changes = json.load(open(args[1]))
        run_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        body = webhook_body(changes, run_at, test=os.environ.get("TEST_PING") == "true")
        json.dump(body, open(args[2], "w"))
        return 0
    fresh = fresh_changes(only, pending_path=pending)
    if exclude and os.path.exists(exclude):
        fresh = without_pinged(fresh, json.load(open(exclude)))
    json.dump(fresh, open(args[0], "w"), indent=1)
    print(len(fresh))
    return 0


if __name__ == "__main__":
    sys.exit(main())
