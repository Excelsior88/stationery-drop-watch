"""Log observed-to-live and observed-to-webhook age. Never handle recipient data."""
import datetime as dt
import sys


def report(changes, milestone, now=None):
    limit = {"live": 120, "webhook accepted": 180}[milestone]
    now = now or dt.datetime.now(dt.timezone.utc)
    ages = []
    for change in changes:
        try:
            stamp = dt.datetime.fromisoformat(change["at"])
            if stamp.tzinfo and stamp <= now:
                ages.append(int((now - stamp).total_seconds()))
        except (TypeError, KeyError, ValueError, OverflowError):
            continue
    if ages:
        prefix = "::warning::" if max(ages) > limit else ""
        print(f"{prefix}Restock observation to {milestone}: {len(ages)} event(s), "
              f"oldest {max(ages)}s, target {limit}s", file=sys.stderr)
