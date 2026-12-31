#!/usr/bin/env python3
"""Write this run's NEW restock changes (in data/changes.json but not in HEAD's copy).

Every new restock per restock_rule.is_restock_event is included (sold_out/coming_soon ->
in_stock or preorder; limited-edition inks too, from data/inks/changes.json, tagged
tracker=inks), except Traveler's Company and MIDORI (removed Nov 19, 2026).
There is no product, cover, or Weeks filter, and no cooldown: two restocks are two alerts.
The webhook body is that list plus the run clock.

--only stock|ink limits the list to that checker. --exclude FILE drops changes already pinged
this run (same at/store/url/label/to ID). --pending FILE adds unresolved webhook events from a
previous run after rechecking current catalog membership, exclusions, and stock/ink
observation. Obsolete pending events are retired with a log line and are not re-alerted.
--mark-pinged FRESH PINGED records them after a ping succeeds. --live-ready
stock|ink FRESH exits 0 only when the live site already shows each change: the change is in
the live changes file and the current row matches it directly or through documented
buyable-to-buyable changes. --live-split FRESH --pending FILE keeps only events whose
observation is already on the live Pages files. Every event in the batch stays pending
until delivery is acknowledged; a split never removes one. --persist-unsent FRESH
--pending FILE writes every collected event into the pending queue before the stock
observation is committed. The checker workflow deploys that section, waits for this
check, and only then pings. The end-of-run catch-up ping uses --live-split so it never
accepts or clears an event before the live files agree.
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
from restock_rule import BUYABLE, is_restock_event, restock_window  # noqa: E402  # SDW-11 shared with build_site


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
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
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


def _records(path, collection, children):
    """An invalid snapshot cannot prove either membership or removal."""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))[collection]
    if not isinstance(rows, list) or not rows:
        raise ValueError("missing catalog")
    result = {}
    for row in rows:
        ident = row["id"]
        if not isinstance(ident, str) or not ident.strip() or ident in result:
            raise ValueError("bad id")
        if not isinstance(row[children], list) or not isinstance(row.get("link_only", False), bool):
            raise ValueError("bad children")
        for item in row[children]:
            if not isinstance(item["url"], str) or not item["url"].strip():
                raise ValueError("bad listing")
            if children == "listings" and (not isinstance(item["store_id"], str) or not item["store_id"]):
                raise ValueError("bad shop")
        result[ident] = row
    return result


def catalog_verdict(change, ink):
    """True permits this exact listing, False excludes it and None holds it for a later scan."""
    try:
        shops = _records("stores.json", "stores", "products")
        sid, url = change["store_id"], change["url"]
        if taken_down(change) or held(change) or change.get("hidden"):
            return False
        if ink:
            inks = _records("inks.json", "inks", "listings")
            if not change.get("ink_id"):
                return None
            if any(l["store_id"] not in shops for i in inks.values() for l in i["listings"]):
                return None
        if sid not in shops or shops[sid].get("link_only"):
            return False
        if ink:
            item = inks.get(change["ink_id"])
            return bool(item and any(l["url"] == url and l["store_id"] == sid for l in item["listings"]))
        return any(p["url"] == url for p in shops[sid]["products"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def catalog_allows_stock(change):
    return catalog_verdict(change, False)


def catalog_allows_ink(change):
    return catalog_verdict(change, True)


def fresh_in_stock(old, new):
    """New restocks not already in HEAD's copy (shared rule with the site counter)."""
    eligible = (change for change in new
                if is_restock_event(change) and not taken_down(change) and not held(change))
    return without_pinged(eligible, old)


def fresh_ink_in_stock(old, new):
    """New ink restocks, tagged tracker=inks (and section=inks so the email step picks the inks tag).

    Same rule as fresh_in_stock (restock_rule.is_restock_event). ink_tracker.check only writes a change
    when a listing it already had a status for flips, so a newly tracked ink never produces an event. Hidden rows
    (ink_tracker marks them hidden) never alert."""
    eligible = (dict(change, tracker="inks", section="inks") for change in new
                if is_restock_event(change) and not change.get("hidden") and not taken_down(change))
    return without_pinged(eligible, old)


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
    """Keep each unseen webhook ID once. Same-label variants have distinct URLs."""
    seen = {event_id(change) for change in pinged if isinstance(change, dict)}
    out = []
    for change in changes:
        eid = event_id(change)
        if eid not in seen:
            seen.add(eid)
            out.append(change)
    return out


# The drop-alert ingest reads these live files and ignores a webhook item that is not in them yet.
LIVE_ORIGIN = "https://stationerydropwatch.com"
LIVE_FILES = {
    "stock": ("/data/changes.json", "/data/stock.json"),
    "ink": ("/data/inks/changes.json", "/data/inks/stock.json"),
}


def _recorded_row(row, change):
    """The checker wrote this row: status matches the change's `to`, and status_since is the change time."""
    return (row.get("store_id") == change.get("store_id") and row.get("url") == change.get("url")
            and row.get("label") == change.get("label") and row.get("status") == change.get("to")
            and row.get("status_since") == change.get("at")
            and not row.get("gone") and not row.get("gone_confirmed"))


def missing_on_live(changes, change_rows, stock_rows):
    """URLs whose restock is not yet current on the live change log and stock row.

    An empty list means every change is recorded. Both files have to agree; one is not enough.
    A later buyable switch stays current when the live history is a complete chain.
    """
    change_rows = change_rows if isinstance(change_rows, list) else []
    stock_rows = stock_rows if isinstance(stock_rows, list) else []
    missing = []
    for change in changes:
        if not any(restock_window(change, row, change_rows) == "current"
                   for row in stock_rows if isinstance(row, dict)):
            missing.append(change.get("url") or change.get("label") or "?")
    return missing


def _aware_stamp(value):
    try:
        stamp = datetime.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo is not None else None


def matching_listings(change, rows):
    """Rows for this store, full variant URL and label. Ambiguous duplicates are omitted."""
    matches = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if (row.get("store_id") == change.get("store_id") and row.get("url") == change.get("url")
                and row.get("label") == change.get("label")):
            matches.append(row)
    return matches


def usable_buyable_row(row):
    """A current listing that can confirm delivery: buyable, timestamped, and not gone."""
    return bool(
        row and not row.get("gone") and not row.get("gone_confirmed")
        and row.get("status") in BUYABLE and _aware_stamp(row.get("status_since"))
    )


def live_observation_ready(change, change_rows, stock_rows, local_rows=None):
    """True when the live files show this restock and agree with the checker's current row.

    The expected local listing must exist. Delivery waits while local data is missing,
    the label differs, a gone flag is set, or the live site still shows an earlier
    buyable observation.
    """
    if local_rows is None:
        return False
    expected_matches = matching_listings(change, local_rows)
    published_matches = matching_listings(change, stock_rows)
    if len(expected_matches) != 1 or len(published_matches) != 1:
        return False
    expected, published = expected_matches[0], published_matches[0]
    if not usable_buyable_row(expected) or not usable_buyable_row(published):
        return False
    if any(expected.get(k) != published.get(k)
           for k in ("store_id", "url", "label", "status", "status_since")):
        return False
    if missing_on_live([change], change_rows, stock_rows):
        return False
    return True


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
    local_rows = load_local_stock_rows(kind)
    while True:
        try:
            change_rows, stock_rows = live_documents(kind, fetch=fetch, origin=origin)
            missing = [change.get("url") or change.get("label") or "?"
                       for change in changes
                       if not live_observation_ready(change, change_rows, stock_rows, local_rows)]
        except Exception:
            print("live check unavailable", file=sys.stderr)
            missing = [change.get("url") or "?" for change in changes] or ["live check failed"]
        if not missing:
            return []
        if time.monotonic() - started >= timeout_s:
            return missing
        sleep(interval_s)


def split_live_ready(changes, fetch=None, origin=LIVE_ORIGIN):
    """(ready, unready) using the live Pages stock/ink files for each event."""
    groups = {"stock": [], "ink": []}
    for change in changes:
        groups["ink" if is_ink_change(change) else "stock"].append(change)
    live = {}
    local = {}
    for kind, group in groups.items():
        if not group:
            continue
        local[kind] = load_local_stock_rows(kind)
        try:
            live[kind] = live_documents(kind, fetch=fetch, origin=origin)
        except Exception:
            print("live check unavailable", file=sys.stderr)
            live[kind] = None
    ready, unready = [], []
    for change in changes:
        kind = "ink" if is_ink_change(change) else "stock"
        docs = live.get(kind)
        if not docs or not live_observation_ready(change, docs[0], docs[1], local[kind]):
            unready.append(change)
        else:
            ready.append(change)
    return ready, unready


def _pending_doc(pending_path):
    """Load pending events, refusing to treat a corrupt queue as empty."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import deliver_webhook
    try:
        return deliver_webhook, deliver_webhook.load_pending(pending_path, strict=True)
    except ValueError as exc:
        raise SystemExit(f"pending queue was not updated: {exc}") from exc


def persist_unsent_file(fresh_path, pending_path):
    """Write every collected catch-up event into the pending queue.

    Call this before committing the new stock observation. A later split or
    failed send must not be the first time an event is stored.
    """
    try:
        with open(fresh_path) as fh:
            changes = json.load(fh)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"{fresh_path} could not be read: {exc}") from exc
    if not isinstance(changes, list):
        raise SystemExit(f"{fresh_path} is not a list of changes")
    deliver_webhook, doc = _pending_doc(pending_path)
    deliver_webhook.hold_unsent(doc, changes)
    try:
        deliver_webhook.save_pending(doc, pending_path)
    except OSError as exc:
        raise SystemExit(f"pending queue was not updated: {exc}") from exc
    print(f"persisted {len(changes)} unsent catch-up event(s)", file=sys.stderr)
    return 0


def live_split_file(fresh_path, pending_path, fetch=None, origin=LIVE_ORIGIN):
    """Keep live-ready events in fresh_path; leave every unsent event pending.

    A split never removes an event from the pending queue. Ready events stay
    queued until the webhook receiver acknowledges delivery.
    """
    with open(fresh_path) as fh:
        changes = json.load(fh)
    if not isinstance(changes, list):
        raise SystemExit(f"{fresh_path} is not a list of changes")
    deliver_webhook, doc = _pending_doc(pending_path)
    ready, unready = split_live_ready(changes, fetch=fetch, origin=origin)
    deliver_webhook.hold_unsent(doc, changes)
    if unready:
        deliver_webhook.hold_unready(doc, unready)
        labels = [change.get("url") or change.get("label") or "?" for change in unready]
        print(
            "held " + str(len(unready)) + " catch-up event(s) until live Pages files match: " + ", ".join(labels),
            file=sys.stderr,
        )
    try:
        deliver_webhook.save_pending(doc, pending_path)
    except OSError as exc:
        raise SystemExit(f"pending queue was not updated: {exc}") from exc
    with open(fresh_path, "w") as fh:
        json.dump(ready, fh, indent=1)
    print(len(ready))
    return 0


def live_ready_file(kind, path, timeout_s=90, interval_s=10):
    with open(path) as fh:
        changes = json.load(fh)
    if not isinstance(changes, list):
        raise SystemExit(f"{path} is not a list of changes")
    missing = wait_until_live(kind, changes, timeout_s=timeout_s, interval_s=interval_s)
    if missing:
        print("live site is missing: " + ", ".join(missing), file=sys.stderr)
        return 1
    try:
        from restock_latency import report
        report(changes, "live", fresh_path=path)
    except Exception:
        # Optional timing must not change a successful result.
        pass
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


def is_ink_change(change):
    return change.get("tracker") == "inks" or change.get("section") == "inks"


def load_local_stock_rows(kind):
    """Current checker observation rows, or None when the file cannot be read."""
    path = Path("data/inks/stock.json" if kind == "ink" else "data/stock.json")
    if not path.exists():
        return None
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    rows = doc.get("products") if isinstance(doc, dict) else None
    return rows if isinstance(rows, list) else None


def observation_row(change, rows):
    """The first listing for this store and full variant URL.

    pending_recheck uses this lookup so a renamed sold-out or gone listing can
    still retire. The live delivery gate uses matching_listings instead.
    """
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if row.get("store_id") == change.get("store_id") and row.get("url") == change.get("url"):
            return row
    return None


def _local_history(ink):
    path = Path("data/inks/changes.json" if ink else "data/changes.json")
    try:
        history = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    return history if isinstance(history, list) else []


def pending_recheck(change):
    """Classify a pending event against the current catalog and stock observation.

    Returns (state, reason) where state is ready, obsolete, or unverified.
    Obsolete events must not be re-alerted. Unverified events stay pending.
    """
    if not isinstance(change, dict) or not is_restock_event(change):
        return "obsolete", "not_restock"
    if taken_down(change) or held(change):
        return "obsolete", "excluded"
    ink = is_ink_change(change)
    if ink and os.environ.get("SDW_INK_CARRIED") == "1":
        return "unverified", "ink_check_failed"
    allowed = catalog_verdict(change, ink)
    if allowed is None:
        return "unverified", "catalog_unavailable"
    if not allowed:
        return "obsolete", "removed"
    rows = load_local_stock_rows("ink" if ink else "stock")
    if rows is None:
        return "unverified", "missing_observation"
    row = observation_row(change, rows)
    if not row:
        # The listing is still in the catalog (checked above), so an absent row is a temporary gap,
        # not a removal. Keep the event pending without sending it (SDW-23).
        return "unverified", "missing_observation"
    status = row.get("status")
    if row.get("gone") or row.get("gone_confirmed"):
        # The checker confirms a gone page (404/410) only on the second consecutive run.
        # A single gone run may be transient: keep the event pending and do not send it.
        if row.get("gone_confirmed"):
            return "obsolete", "removed"
        if row.get("status_before_gone") in ("sold_out", "coming_soon"):
            return "obsolete", "sold_out"
        return "unverified", "unconfirmed_gone"
    if status in BUYABLE:
        if change.get("at") and _recorded_row(row, change):
            return "ready", "ready"
        window = restock_window(change, row, _local_history(ink))
        if window == "current":
            return "ready", "ready"
        if window == "superseded":
            return "obsolete", "superseded"
        return "unverified", "observation_mismatch"
    if status == "unknown":
        # A failed check is not proof the listing is unavailable (SDW-23).
        # Judge only by the last status a check actually read.
        held_status = row.get("status_held") or row.get("status_before_gone")
        if held_status in ("sold_out", "coming_soon"):
            return "obsolete", "sold_out"
        return "unverified", "unknown_observation"
    if status in ("sold_out", "coming_soon"):
        return "obsolete", "sold_out"
    return "unverified", "unrecognized_observation"


def retire_pending_events(pending_path, changes, reason):
    """Drop obsolete pending events and log each retirement. Exhausted rows stay."""
    if not pending_path or not changes:
        return 0
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import deliver_webhook
    try:
        doc = deliver_webhook.load_pending(pending_path, strict=True)
    except ValueError as exc:
        raise SystemExit(f"pending queue was not updated: {exc}") from exc
    gone = {event_id(change) for change in changes}
    kept = []
    retired = 0
    for row in doc.get("events", []):
        if row.get("id") in gone and not deliver_webhook.event_exhausted(row):
            change = row.get("change") if isinstance(row.get("change"), dict) else row
            print(
                "retired obsolete pending event "
                f"{row.get('id') or event_id(change)} ({reason}): "
                f"{change.get('url') or change.get('label') or '?'}",
                file=sys.stderr,
            )
            retired += 1
            continue
        kept.append(row)
    if retired:
        doc["events"] = kept
        deliver_webhook.save_pending(doc, pending_path)
    return retired


def recheck_pending(pending, pending_path=None):
    """Split pending events into ready retries and retire obsolete ones."""
    ready = []
    obsolete = []
    reasons = {}
    for change in pending:
        state, reason = pending_recheck(change)
        if state == "ready":
            ready.append(change)
        elif state == "obsolete":
            obsolete.append(change)
            reasons[event_id(change)] = reason
        else:
            print(
                "pending event kept unverified "
                f"{event_id(change)} ({reason}): {change.get('url') or change.get('label') or '?'}",
                file=sys.stderr,
            )
    if obsolete and pending_path:
        by_reason = {}
        for change in obsolete:
            by_reason.setdefault(reasons.get(event_id(change), "obsolete"), []).append(change)
        for reason, group in by_reason.items():
            retire_pending_events(pending_path, group, reason)
    elif obsolete:
        for change in obsolete:
            print(
                "obsolete pending event "
                f"{event_id(change)} ({reasons.get(event_id(change), 'obsolete')}): "
                f"{change.get('url') or change.get('label') or '?'}",
                file=sys.stderr,
            )
    return ready


def merge_pending(fresh, pending, only=None):
    """Add unresolved pending events that are not already in this run's fresh list."""
    seen = {event_id(change) for change in fresh}
    out = list(fresh)
    for change in pending:
        if only == "stock" and is_ink_change(change):
            continue
        if only == "ink" and not is_ink_change(change):
            continue
        if event_id(change) in seen:
            continue
        if not is_restock_event(change):
            continue
        out.append(change)
        seen.add(event_id(change))
    return out


def fresh_changes(only=None, pending_path=None, exclude=()):
    """New restock changes versus HEAD. only='stock' or only='ink' reads just that checker."""
    if only not in (None, "stock", "ink"):
        raise SystemExit("--only must be stock or ink")
    fresh, blocked = [], []

    def collect(rows, ink):
        for row in without_pinged(rows, exclude):
            allowed = catalog_verdict(row, ink)
            if allowed is None:
                blocked.append(row)
            elif allowed:
                fresh.append(row)

    if only != "ink":
        old, new = load_changes("data/changes.json", False)
        collect(fresh_in_stock(old, new), False)
    if only != "stock" and os.environ.get("SDW_INK_CARRIED") != "1":
        ink_path = "data/inks/changes.json"
        if os.path.exists(ink_path):
            ink_old, ink_new = load_changes(ink_path, True)
            collect(fresh_ink_in_stock(ink_old, ink_new), True)
    if pending_path and os.path.exists(pending_path):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import deliver_webhook
        try:
            pending = recheck_pending(deliver_webhook.pending_changes(pending_path, only=only), pending_path)
        except ValueError as exc:
            raise SystemExit(f"pending queue was not updated: {exc}") from exc
        fresh = merge_pending(fresh, pending, only=only)
    if blocked:
        print(f"::warning::{len(blocked)} restock(s) held for catalog verification", file=sys.stderr)
        if not pending_path:
            raise SystemExit("Catalog unavailable and no pending queue was supplied")
        delivery, doc = _pending_doc(pending_path)
        delivery.hold_unsent(doc, blocked, reason="catalog unavailable")
        delivery.save_pending(doc, pending_path)
    return without_pinged(fresh, exclude)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    only = None
    exclude = None
    pending = "data/pending-webhooks.json"
    live_split = None
    persist_unsent = None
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
        elif argv[i] == "--live-split":
            if i + 1 >= len(argv):
                raise SystemExit("--live-split needs the fresh file")
            live_split = argv[i + 1]
            i += 2
        elif argv[i] == "--persist-unsent":
            if i + 1 >= len(argv):
                raise SystemExit("--persist-unsent needs the fresh file")
            persist_unsent = argv[i + 1]
            i += 2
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
    if persist_unsent:
        return persist_unsent_file(persist_unsent, pending or "data/pending-webhooks.json")
    if live_split:
        return live_split_file(live_split, pending or "data/pending-webhooks.json")
    if args and args[0] == "--webhook":
        changes = json.load(open(args[1]))
        if any(catalog_verdict(c, is_ink_change(c)) is not True for c in changes):
            raise SystemExit("Restock batch no longer verified against the active catalog")
        run_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        body = webhook_body(changes, run_at, test=os.environ.get("TEST_PING") == "true")
        json.dump(body, open(args[2], "w"))
        return 0
    sent = json.loads(Path(exclude).read_text()) if exclude and os.path.exists(exclude) else []
    fresh = fresh_changes(only, pending_path=pending, exclude=sent)
    json.dump(fresh, open(args[0], "w"), indent=1)
    print(len(fresh))
    return 0


if __name__ == "__main__":
    sys.exit(main())
