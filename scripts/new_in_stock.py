#!/usr/bin/env python3
"""Write this run's NEW changes to in_stock (in data/changes.json but not in HEAD's copy).

Every new to=in_stock change is included (limited-edition inks too, from data/inks/changes.json, tagged tracker=inks), except Traveler's Company and MIDORI (removed Nov 19, 2026).
There is no product, cover, or Weeks filter, and no cooldown: two restocks are two alerts.
The webhook body is that list plus the run clock.

--only stock|ink limits the list to that checker. --exclude FILE drops changes already pinged
this run (same at/store/label/to key). --mark-pinged FRESH PINGED records them after a ping
succeeds. The checker workflow pings stock when the stock checker finishes and inks when the
ink checker finishes. The end-of-run ping passes --exclude so it does not send those again.
"""
import datetime
import json
import os
import subprocess
import sys


def key(change):
    return "|".join(str(change.get(k, "")) for k in ("at", "store_id", "label", "to"))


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
# 27299974, owner t3046u), so Field Notes restocks go to that tag only and the hold is empty. Add a section here again if a
# new tracker lands before its Kit tag and alert routing exist.
ALERT_HOLD_SECTIONS = ()


def held(change):
    return change.get("section") in ALERT_HOLD_SECTIONS


def taken_down(change):
    return (change.get("section") in TAKEDOWN_SECTIONS or change.get("store_id") in TAKEDOWN_STORES
            or change.get("store_id") in LINK_ONLY_STORES)


def fresh_in_stock(old, new):
    seen = {key(change) for change in old}
    return [change for change in new
            if change.get("to") == "in_stock" and key(change) not in seen and not taken_down(change) and not held(change)]


def fresh_ink_in_stock(old, new):
    """New ink changes to in_stock, tagged tracker=inks (and section=inks so the email step picks the inks tag).

    Same rule as fresh_in_stock: only changes that are not already in HEAD's copy. ink_tracker.check only writes a change
    when a listing it already had a status for flips, so a newly tracked ink never produces an event. Hidden rows
    (ink_tracker marks them hidden) never alert."""
    seen = {key(change) for change in old}
    out = []
    for change in new:
        if change.get("to") != "in_stock" or change.get("hidden") or key(change) in seen or taken_down(change):
            continue
        out.append(dict(change, tracker="inks", section="inks"))
    return out


def webhook_body(changes, run_at, test=False):
    body = {"source": "stationery-drop-watch", "run_at": run_at, "changes": changes}
    if test:
        body["test"] = True
    return body


def without_pinged(changes, pinged):
    """Drop changes already sent this run. The key is the event itself (at, store, label, to), not a time bucket."""
    seen = {key(change) for change in pinged if isinstance(change, dict)}
    return [change for change in changes if key(change) not in seen]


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


def fresh_changes(only=None):
    """New in_stock changes versus HEAD. only='stock' or only='ink' reads just that checker."""
    if only not in (None, "stock", "ink"):
        raise SystemExit("--only must be stock or ink")
    fresh = []
    if only != "ink":
        old, new = load_changes("data/changes.json", False)
        fresh += fresh_in_stock(old, new)
    if only != "stock":
        ink_path = "data/inks/changes.json"
        if os.path.exists(ink_path):
            ink_old, ink_new = load_changes(ink_path, True)
            fresh += fresh_ink_in_stock(ink_old, ink_new)
    return fresh


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    only = None
    exclude = None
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
        elif argv[i] == "--mark-pinged":
            if i + 2 >= len(argv):
                raise SystemExit("--mark-pinged needs the fresh file and the sent file")
            return mark_pinged(argv[i + 1], argv[i + 2])
        else:
            args.append(argv[i])
            i += 1
    if args and args[0] == "--webhook":
        changes = json.load(open(args[1]))
        run_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        body = webhook_body(changes, run_at, test=os.environ.get("TEST_PING") == "true")
        json.dump(body, open(args[2], "w"))
        return 0
    fresh = fresh_changes(only)
    if exclude and os.path.exists(exclude):
        fresh = without_pinged(fresh, json.load(open(exclude)))
    json.dump(fresh, open(args[0], "w"), indent=1)
    print(len(fresh))
    return 0


if __name__ == "__main__":
    sys.exit(main())
