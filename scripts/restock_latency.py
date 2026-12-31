"""Report observation age only. No recipient data or delivery decisions."""
import datetime as dt
import os
from pathlib import Path
import sys


def report(changes, milestone, now=None, *, fresh_path=None):
    """Keep machine-readable stdout intact, even on delayed or malformed batches."""
    # stock_checkpoint.py already records both milestones for this specific file.
    temp = os.environ.get("RUNNER_TEMP")
    if temp and fresh_path and Path(fresh_path) == Path(temp) / "stock-scan" / "fresh.json":
        return
    limit = {"live": 120, "webhook accepted": 180}[milestone]
    now = now or dt.datetime.now(dt.timezone.utc)
    ages = []
    for change in changes:
        if not isinstance(change, dict) or change.get("test"):
            continue
        try:
            stamp = dt.datetime.fromisoformat(change["at"])
            if stamp.tzinfo and stamp <= now:
                ages.append((now - stamp).total_seconds())
        except (TypeError, KeyError, ValueError, OverflowError):
            continue
    if not ages:
        return
    oldest = max(ages)
    prefix = "::warning::" if oldest > limit else ""
    try:
        print(f"{prefix}Restock observation to {milestone}: {len(ages)} event(s), "
              f"oldest {oldest:g}s, target {limit}s", file=sys.stderr)
    except (OSError, ValueError):
        # A closed diagnostic stream cannot invalidate a live check or a recorded acknowledgement.
        pass
