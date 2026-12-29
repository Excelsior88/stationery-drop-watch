"""Shared restock rule for alerts and the site restock counter.

Owner decision (Dec 26, 2026, SDW-11): a restock is a listing becoming buyable
from a non-buyable state. sold_out -> preorder and coming_soon -> preorder count
the same as flips to in_stock. in_stock <-> preorder do not (already buyable).
coming_soon -> sold_out is never a restock.

Import this module from both the checker/alert pipeline and scripts/build_site.py
so the two can never drift.
"""
from datetime import datetime

BUYABLE = ("in_stock", "preorder")
NOT_BUYABLE = ("sold_out", "coming_soon")  # coming_soon = preview page, no preorder yet


def is_restock_event(change):
    """True when a status change is a restock for alerts and the site counter."""
    return change.get("to") in BUYABLE and change.get("from") in NOT_BUYABLE


def _instant(value):
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo is not None else None


def restock_window(change, row, history):
    """Classify a queued restock against one listing's observation and change log.

    Only a recorded break in availability ends the original restock. A later
    status_since can also mean a switch between two buyable states. In that
    case require a complete chain ending at the observed status and timestamp.
    """
    if (not is_restock_event(change) or row.get("status") not in BUYABLE
            or row.get("gone") or row.get("gone_confirmed")
            or any(not change.get(k) or row.get(k) != change[k] for k in ("store_id", "url", "label"))):
        return "unverified"
    start = _instant(change.get("at"))
    end = _instant(row.get("status_since"))
    if not start or not end or end < start:
        return "unverified"

    found = False
    switches = []
    for entry in history:
        if (not isinstance(entry, dict) or entry.get("store_id") != change["store_id"]
                or entry.get("url") != change["url"]):
            continue
        when = _instant(entry.get("at"))
        if not when or when > end:
            return "unverified"
        if when < start:
            continue
        if entry.get("label") != change["label"]:
            return "unverified"
        if when == start:
            if any(entry.get(k) != change.get(k) for k in ("at", "from", "to")):
                return "unverified"
            found = True
        else:
            switches.append((when, entry))

    if not found:
        return "unverified"
    previous_time, previous = start, change
    for when, entry in sorted(switches, key=lambda pair: pair[0]):
        if entry.get("to") in NOT_BUYABLE or is_restock_event(entry):
            return "superseded"
        if (when <= previous_time or entry.get("from") != previous["to"]
                or entry.get("to") not in BUYABLE or entry["to"] == previous["to"]):
            return "unverified"
        previous_time, previous = when, entry
    if previous["at"] == row["status_since"] and previous["to"] == row["status"]:
        return "current"
    return "unverified"
