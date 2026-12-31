#!/usr/bin/env python3
"""Deliver drop-alert webhook events and persist anything that was not accepted.

A delivery counts as sent only when the receiver returns HTTP 2xx. Timeouts,
rate limits, and 5xx responses stay in data/pending-webhooks.json so the next
run can retry them. After MAX_ATTEMPTS (8) failed deliveries, or after a
permanent 4xx, the event is marked exhausted and is not retried. Exhausted
events stay in the pending file and are printed as a workflow error/summary
so operators can see them. Each event carries a stable id for receiver-side
dedupe.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PENDING_PATH = ROOT / "data" / "pending-webhooks.json"
MAX_ATTEMPTS = 8
TRANSIENT_STATUSES = {408, 425, 429, 500, 502, 503, 504}


def event_id(change):
    """Stable identifier from the event identity, including the listing URL."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import new_in_stock
    return new_in_stock.event_id(change)


def load_pending(path=PENDING_PATH, strict=False):
    path = Path(path)
    if not path.exists():
        return {"events": []}
    try:
        doc = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        if strict:
            raise ValueError(f"{path} is unreadable: {exc}") from exc
        return {"events": []}
    events = doc.get("events") if isinstance(doc, dict) else doc
    if not isinstance(events, list):
        if strict:
            raise ValueError(f"{path} is not a pending-events document")
        return {"events": []}
    if strict:
        if any(not isinstance(row, dict) for row in events):
            raise ValueError(f"{path} has a non-object pending event")
        return {"events": list(events)}
    return {"events": [row for row in events if isinstance(row, dict)]}


def save_pending(doc, path=PENDING_PATH):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(payload)
        tmp.replace(path)
    except OSError:
        if tmp.exists():
            tmp.unlink()
        raise


def event_exhausted(row):
    """True when this pending row must not be retried."""
    if not isinstance(row, dict):
        return False
    if row.get("exhausted") or row.get("permanent"):
        return True
    try:
        return int(row.get("attempts") or 0) >= MAX_ATTEMPTS
    except (TypeError, ValueError):
        return False


def exhausted_events(path=PENDING_PATH):
    """Pending rows that have hit the retry limit or a permanent rejection."""
    return [row for row in load_pending(path, strict=True)["events"] if event_exhausted(row)]


def report_exhausted(path=PENDING_PATH):
    rows = exhausted_events(path)
    if not rows:
        return 0
    ids = [str(row.get("id") or "?") for row in rows]
    print("::warning::Webhook retries exhausted for " + str(len(rows)) + " event(s); they will not be retried: " + ", ".join(ids))
    return len(rows)


def pending_changes(path=PENDING_PATH, only=None):
    """Unresolved pending change objects, optionally limited to stock or ink.

    Exhausted events (8 failed attempts, or a permanent 4xx) stay in the file
    for operators and are not returned for retry.
    """
    report_exhausted(path)
    out = []
    for row in load_pending(path, strict=True)["events"]:
        if event_exhausted(row):
            continue
        change = row.get("change") if isinstance(row.get("change"), dict) else row
        tracker = change.get("tracker") or ("inks" if change.get("section") == "inks" else "stock")
        if only == "stock" and tracker == "inks":
            continue
        if only == "ink" and tracker != "inks":
            continue
        out.append(change)
    return out


def http_success(status):
    return isinstance(status, int) and 200 <= status <= 299


def classify_status(status, error=None):
    if error and status is None:
        return "transient"
    if http_success(status):
        return "success"
    if status in TRANSIENT_STATUSES or (isinstance(status, int) and status >= 500):
        return "transient"
    if isinstance(status, int) and 400 <= status <= 499:
        return "permanent"
    return "transient"


def post_webhook(url, key, payload, timeout=10, opener=None):
    """POST JSON and return (status, retry_after, error). status is None on transport failure."""
    body = payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload).encode()
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
            "X-Automation-Key": key,
        },
    )
    open_ = opener or urllib.request.urlopen
    try:
        with open_(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            retry_after = None
            headers = getattr(resp, "headers", None)
            if headers is not None:
                retry_after = headers.get("Retry-After")
            return int(status), retry_after, None
    except urllib.error.HTTPError as exc:
        retry_after = exc.headers.get("Retry-After") if exc.headers else None
        return int(exc.code), retry_after, None
    except TimeoutError:
        return None, None, "webhook timeout"
    except Exception:
        # Never put raw transport errors (which can include the private URL) in logs or the queue.
        return None, None, "webhook transport failure"


def _retry_delay(retry_after):
    try:
        delay = int(str(retry_after).strip())
    except (TypeError, ValueError):
        return 0
    return max(0, min(delay, 30))


def upsert_pending(doc, change, status, error, kind):
    eid = event_id(change)
    events = doc.setdefault("events", [])
    current = next((row for row in events if row.get("id") == eid), None)
    attempts = int((current or {}).get("attempts") or 0) + 1
    exhausted = kind == "permanent" or attempts >= MAX_ATTEMPTS
    row = {
        "id": eid,
        "change": change,
        "attempts": attempts,
        "last_status": status,
        "last_error": error,
        "kind": kind,
        "exhausted": exhausted,
        "permanent": kind == "permanent",
    }
    if current:
        events[events.index(current)] = row
    else:
        events.append(row)
    return row


def drop_pending(doc, changes):
    gone = {event_id(change) for change in changes}
    doc["events"] = [row for row in doc.get("events", []) if row.get("id") not in gone]
    return doc


def hold_unsent(doc, changes, reason="awaiting acknowledged delivery", kind="unsent"):
    """Keep unsent events pending without counting a delivery attempt.

    Existing rows, including attempt counts, stay unchanged. Events leave the
    queue only after a later acknowledged delivery.
    """
    events = doc.setdefault("events", [])
    known = {row.get("id"): row for row in events if isinstance(row, dict)}
    for change in changes:
        if not isinstance(change, dict):
            continue
        eid = event_id(change)
        if eid in known:
            continue
        events.append({
            "id": eid,
            "change": change,
            "attempts": 0,
            "last_status": None,
            "last_error": reason,
            "kind": kind,
            "exhausted": False,
            "permanent": False,
        })
        known[eid] = events[-1]
    return doc


def hold_unready(doc, changes):
    """Keep events pending without counting a delivery attempt.

    Used when catch-up cannot send yet because the live Pages files do not
    show the observation. Existing attempt counts stay unchanged.
    """
    return hold_unsent(
        doc,
        changes,
        reason="live files do not show this observation yet",
        kind="unready",
    )


def is_test_payload(payload):
    return bool(isinstance(payload, dict) and payload.get("test") is True)


def deliver(payload, url, key, pending_path=PENDING_PATH, opener=None, sleeper=None, timeout=10, test=False):
    """Send payload. Returns (ok, status, error). Persists pending events on failure.

    A diagnostic test ping never reads or writes pending-webhooks.json.
    """
    sleeper = sleeper or time.sleep
    changes = payload.get("changes") if isinstance(payload, dict) else None
    if not isinstance(changes, list):
        changes = []
    test = bool(test or is_test_payload(payload) or os.environ.get("TEST_PING") == "true")
    doc = None
    if not test:
        try:
            doc = load_pending(pending_path, strict=True)
        except ValueError as exc:
            print(f"::error::pending queue was not updated: {exc}")
            raise
    status, retry_after, error = post_webhook(url, key, payload, timeout=timeout, opener=opener)
    kind = classify_status(status, error)
    if kind == "transient" and status == 429:
        delay = _retry_delay(retry_after)
        if delay:
            sleeper(delay)
            status, retry_after, error = post_webhook(url, key, payload, timeout=timeout, opener=opener)
            kind = classify_status(status, error)
    if test:
        if kind == "success":
            print(f"Test webhook accepted HTTP {status} for {len(changes)} event(s); live pending state was not changed")
            return True, status, None
        detail = error or f"HTTP {status}"
        print(f"::warning::Test webhook delivery failed ({detail}); live pending state was not changed")
        return False, status, detail
    if kind == "success":
        drop_pending(doc, changes)
        save_pending(doc, pending_path)
        print(f"Webhook accepted HTTP {status} for {len(changes)} event(s)")
        return True, status, None
    exhausted_ids = []
    for change in changes:
        row = upsert_pending(doc, change, status, error, kind)
        if row["exhausted"]:
            exhausted_ids.append(row["id"])
    save_pending(doc, pending_path)
    detail = error or f"HTTP {status}"
    print(f"::warning::Webhook delivery failed ({detail}); {len(changes)} event(s) kept pending")
    if exhausted_ids:
        print("::error::Webhook retries exhausted or permanently rejected: " + ", ".join(exhausted_ids))
    return False, status, detail


def mark_pinged_file(fresh_path, pinged_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    import new_in_stock
    return new_in_stock.mark_pinged(fresh_path, pinged_path)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--payload", required=True)
    parser.add_argument("--fresh")
    parser.add_argument("--pinged")
    parser.add_argument("--pending", default=str(PENDING_PATH))
    parser.add_argument("--timeout", type=int, default=10)
    parser.add_argument("--test", action="store_true", help="Send a diagnostic ping without touching pending webhook state")
    args = parser.parse_args(argv)
    url = os.environ.get("DROP_WEBHOOK_URL", "")
    key = os.environ.get("DROP_WEBHOOK_KEY", "")
    if not url or not key:
        print("::notice::Drop webhook secrets not set; skipping ping.")
        return 0
    payload = json.loads(Path(args.payload).read_text())
    test = bool(args.test or is_test_payload(payload) or os.environ.get("TEST_PING") == "true")
    try:
        ok, status, error = deliver(payload, url, key, pending_path=args.pending, timeout=args.timeout, test=test)
    except ValueError as exc:
        print(f"::error::pending queue was not updated: {exc}")
        return 1
    if not ok:
        print(f"Webhook was not accepted ({error or status}); events were not marked sent.")
        return 1
    if not test and args.fresh and args.pinged:
        mark_pinged_file(args.fresh, args.pinged)
        try:
            from restock_latency import report
            report(payload.get("changes", []), "webhook accepted", fresh_path=args.fresh)
        except Exception:
            # Optional timing must not change a successful result.
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
