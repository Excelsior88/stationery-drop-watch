"""Report stale public observations, independently of the checker and Pages queue."""
import datetime as dt
import http.client
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = "stationerydropwatch.com"
FEEDS = {"Stock": "/data/stock.json", "Ink": "/data/inks/stock.json"}
MAX_AGE = dt.timedelta(minutes=75)  # two half-hour intervals and publication grace
SKEW = dt.timedelta(minutes=5)
MAX_BYTES = 8 * 1024 * 1024


class ProbeError(Exception):
    """Only controlled diagnostic text is safe to put in Actions annotations."""


def fetch(path):
    # Fixed origin, no credentials, redirects or arbitrary URLs.
    conn = http.client.HTTPSConnection(HOST, timeout=12)
    try:
        conn.request("GET", path, headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache",
            "User-Agent": "StationeryDropWatch-PublicationMonitor/1.0",
        })
        response = conn.getresponse()
        if response.status != 200:
            raise ProbeError(f"HTTP {response.status}")
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ProbeError("feed exceeds size limit")
        return raw
    except (OSError, http.client.HTTPException):
        raise ProbeError("network or HTTP read failure") from None
    finally:
        conn.close()


def finished(raw, now):
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("products"), list) or not data["products"]:
            raise ProbeError("missing product data")
        timestamps = []
        for field in ("run_started", "run_finished"):
            value = data.get(field)
            if not isinstance(value, str):
                raise ProbeError(f"missing {field}")
            stamp = dt.datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
            if stamp.tzinfo is None:
                raise ProbeError(f"missing timezone on {field}")
            timestamps.append(stamp.astimezone(dt.timezone.utc))
    except (ValueError, RecursionError, OverflowError):
        raise ProbeError("invalid JSON or timestamp") from None
    start, end = timestamps
    if end < start or end > now + SKEW:
        raise ProbeError("inconsistent or future timestamps")
    return end


def minutes(elapsed):
    return max(0, int(elapsed.total_seconds() // 60))


def probe(path, now):
    try:
        live = finished(fetch(path), now)
    except ProbeError as exc:
        return "unverified", f"cannot verify the public feed ({exc})"

    age = now - live
    message = f"last check {live.isoformat()} ({minutes(age)} min old)"
    if age < MAX_AGE:
        return "fresh", message

    # Timestamp-only changes can publish without a commit. A snapshot on
    # main provides context for the operator, never proof that Pages is fresh.
    try:
        saved = finished((ROOT / path.lstrip("/")).read_bytes(), now)
    except (OSError, ProbeError):
        detail = "Main snapshot unavailable"
    else:
        detail = (f"Main snapshot is {minutes(saved - live)} min ahead"
                  if saved > live else "No newer snapshot in this checkout")
    return "lag", f"stale, {message}. {detail}"


def main(*, workflow=False):
    results = {}
    for attempt in range(2):
        if attempt:
            time.sleep(10)
        now = dt.datetime.now(dt.timezone.utc)
        for label, path in FEEDS.items():
            if label not in results or results[label][0] != "fresh":
                results[label] = probe(path, now)
        if all(status == "fresh" for status, _ in results.values()):
            break

    summary = ["## Publication lag", "", f"Alarm threshold is {minutes(MAX_AGE)} minutes for either feed.", ""]
    for label, (status, detail) in results.items():
        line = f"{label} {detail}"
        print(line if workflow or status == "fresh" else f"::error title=Publication - {label} {status}::{line}")
        mark = "OK" if status == "fresh" else "ALARM"
        summary.append(f"- **{mark}** [{label}](https://{HOST}{FEEDS[label]}) {detail}")
    failed = any(status != "fresh" for status, _ in results.values())
    if failed:
        summary.extend(["", "Check Worker dispatch times, queue wait, publication holds and the last "
                        "successful Pages Direct Upload. Compare the [live build]"
                        "(https://stationerydropwatch.com/data/build-source.json) with the expected release."])
    if dest := os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(dest).write_text("\n".join(summary) + "\n", encoding="utf-8")

    # In Actions the isolated issue job decides whether to notify. Never pass
    # response text or exception details to a job with write permissions.
    if workflow:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            for label, (status, _) in results.items():
                print(f"{label.lower()}={status}", file=out)
        return 0
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main(workflow=sys.argv[1:] == ["--workflow"]))
