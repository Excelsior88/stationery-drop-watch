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


def confirm(directory, *, read=fetch, sleep=time.sleep, clock=lambda: dt.datetime.now(dt.timezone.utc)):
    expected = {name: json.loads((directory / name).read_text()) for name in FILES}
    for attempt in range(3):
        if attempt:
            sleep(8)
        try:
            for name, value in expected.items():
                if read("/" + name) != value:
                    break
            else:
                now = clock()
                return {name: int((now - _parse_time(expected[name]["run_finished"], name)).total_seconds())
                        for name in FILES[1:]}
        except DeployRefused:
            pass
    raise DeployRefused("Upload finished but the public build and both feeds could not be confirmed")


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
