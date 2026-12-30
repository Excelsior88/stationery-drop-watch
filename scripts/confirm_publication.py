"""Measure when both public feeds and the served build match this upload."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import time
import urllib.request

from require_fresh_pages_artifact import DeployRefused, _parse_time, fetch_live_json

FILES = ("data/build-source.json", "data/stock.json", "data/inks/stock.json")


def fetch(path):
    return fetch_live_json(path, opener=lambda req, timeout: urllib.request.urlopen(req, timeout=min(timeout, 6)))


# Allow a slow CDN edge to converge without tying up the shared publish
# queue indefinitely. Each request still has its own short timeout.
BACKOFF = (3, 5, 8, 12, 16, 20, 20, 20)
STABILITY_SECONDS = 3
WINDOW_SECONDS = 120


def confirm(directory, *, read=fetch, sleep=time.sleep, clock=lambda: dt.datetime.now(dt.timezone.utc),
            monotonic=time.monotonic):
    expected = {name: json.loads((directory / name).read_text()) for name in FILES}
    deadline = monotonic() + WINDOW_SECONDS
    matched = False
    last_issue = "no complete observation"
    # Reserve one final read for a match at the end of the backoff schedule.
    for attempt in range(len(BACKOFF) + 2):
        if attempt:
            if not matched and attempt > len(BACKOFF):
                break
            delay = STABILITY_SECONDS if matched else BACKOFF[attempt - 1]
            if monotonic() + delay >= deadline:
                break
            sleep(delay)
        try:
            for name, value in expected.items():
                if monotonic() >= deadline:
                    raise DeployRefused("confirmation window elapsed")
                if read("/" + name) != value:
                    last_issue = f"{name} did not match"
                    matched = False
                    break
            else:
                if matched and monotonic() < deadline:
                    now = clock()
                    return {name: int((now - _parse_time(expected[name]["run_finished"], name)).total_seconds())
                            for name in FILES[1:]}
                matched = True
                last_issue = "only one complete match"
        except DeployRefused:
            matched = False
            last_issue = f"could not verify {name}"
        if monotonic() >= deadline:
            break
    raise DeployRefused(f"Upload finished but the public build and both feeds did not stabilize ({last_issue})")


if __name__ == "__main__":
    try:
        ages = confirm(Path(sys.argv[1]))
    except DeployRefused as exc:
        print(f"::error::{exc}. Inspect live before any retry.")
        sys.exit(1)
    for name, seconds in ages.items():
        message = f"Confirmed {name} on the public site {seconds}s after the feed finished."
        # Code-only rebuilds intentionally reuse earlier checks.
        slow = os.environ.get("DEPLOY_TRIGGER") != "push" and seconds > 300
        print(("::warning::" if slow else "") + message)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print(f"- {message}", file=summary)
