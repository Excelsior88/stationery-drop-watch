#!/usr/bin/env python3
"""Flag date-sensitive guides whose cutoff or release copy has gone stale.

Reads data/guide_dates.json, lamy.json and the Christmas 2026 calendar.
Prints a report. Exit 0 even when something is stale so CI can run this as a
non-breaking check; pass --strict to fail the process when a guide is stale.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_SITE = ROOT / "scripts" / "build_site.py"
GUIDE_DATES = ROOT / "data" / "guide_dates.json"
LAMY = ROOT / "lamy.json"
CHRISTMAS_END = dt.date(2026, 12, 25)
LAMY_MAX_AGE_DAYS = 21
CHRISTMAS_MAX_AGE_DAYS = 3
# After-Christmas restock watch: dated Hobonichi copy that goes stale once each date passes.
ACW_KEY = "build_after_christmas_watch"
ACW_NAME = "After-Christmas restock watch guide"
ACW_DATED = [
    (dt.date(2026, 12, 22), "the Dec 22 official-store restock wave (Dec 21, 9:00 PM ET) has passed; "
                           "update the Dec 22 wave section so it no longer reads as upcoming"),
    (dt.date(2027, 1, 31), "the Feb 1 restock wave and the Spring 2027 release land tonight (Jan 31, 9:00 PM ET); "
                           "check the Feb 1 wave and Spring sections before then"),
    (dt.date(2027, 2, 1), "the Feb 1 official-store restock wave and Spring 2027 release have passed; "
                          "update the Feb 1 wave, Spring 2027 and sold-out sections"),
]
ACW_MAX_AGE_DAYS = 7
ACW_NOTES_UNTIL = dt.date(2027, 1, 7)  # New Year shipping notes stop mattering after the holidays


def load_json(path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def parse_day(value):
    if not value:
        return None
    return dt.date.fromisoformat(str(value)[:10])


def christmas_guide_archived():
    """True when build_site.py has the post-Christmas archive switch for the Christmas guide."""
    try:
        return "XMAS_ARCHIVE_FROM" in BUILD_SITE.read_text()
    except OSError:
        return False


def check(today=None):
    today = today or dt.datetime.now(dt.timezone.utc).date()
    dates = load_json(GUIDE_DATES, {})
    findings = []

    xmas = dates.get("build_christmas_cutoffs") or {}
    xmas_day = parse_day(xmas.get("date"))
    if not xmas_day:
        findings.append("Christmas delivery guide: data/guide_dates.json has no build_christmas_cutoffs date.")
    elif today > CHRISTMAS_END and christmas_guide_archived():
        # The guide carries the post-Christmas switch (XMAS_ARCHIVE_FROM in build_site.py):
        # from Dec 26 it is an archived 2026 reference with a notice, so it is not stale.
        pass
    elif today > CHRISTMAS_END:
        findings.append(
            f"Christmas delivery guide: Christmas 2026 has passed ({CHRISTMAS_END.isoformat()}); "
            "the cutoff guide is date-sensitive and should be reviewed or retired."
        )
    elif (today - xmas_day).days > CHRISTMAS_MAX_AGE_DAYS:
        findings.append(
            f"Christmas delivery guide: last guide date is {xmas_day.isoformat()}, "
            f"more than {CHRISTMAS_MAX_AGE_DAYS} days before {today.isoformat()}."
        )

    lamy = load_json(LAMY, {})
    lamy_day = parse_day((dates.get("build_lamy") or {}).get("date") or lamy.get("verified"))
    if not lamy_day:
        findings.append("Lamy release calendar: no verified or guide_dates day is recorded.")
    else:
        if (today - lamy_day).days > LAMY_MAX_AGE_DAYS:
            findings.append(
                f"Lamy release calendar: last reviewed {lamy_day.isoformat()}, "
                f"more than {LAMY_MAX_AGE_DAYS} days before {today.isoformat()}."
            )
        for pen in lamy.get("pens") or []:
            official = parse_day(pen.get("official_date"))
            if official and lamy_day < official <= today:
                findings.append(
                    f"Lamy release calendar: {pen.get('name') or pen.get('id')} has official date "
                    f"{official.isoformat()}, after the last review on {lamy_day.isoformat()}."
                )
                break
    acw = dates.get(ACW_KEY)
    if acw is not None:  # only once the guide exists in this build
        acw_day = parse_day(acw.get("date"))
        if not acw_day:
            findings.append(f"{ACW_NAME}: data/guide_dates.json has no date for {ACW_KEY}.")
        else:
            for day, why in ACW_DATED:
                if today >= day and acw_day < day:
                    findings.append(f"{ACW_NAME}: {why} (last guide change {acw_day.isoformat()}).")
            if today <= ACW_NOTES_UNTIL and (today - acw_day).days > ACW_MAX_AGE_DAYS:
                findings.append(
                    f"{ACW_NAME}: last guide change {acw_day.isoformat()}, more than {ACW_MAX_AGE_DAYS} days "
                    f"before {today.isoformat()}; recheck the shops' New Year shipping and closure notes."
                )
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--today", help="Override today's date (YYYY-MM-DD) for tests.")
    parser.add_argument("--strict", action="store_true", help="Exit 1 when a guide is stale.")
    args = parser.parse_args(argv)
    today = parse_day(args.today) if args.today else None
    findings = check(today)
    if not findings:
        print("Guide freshness: Christmas delivery, Lamy calendar and after-Christmas restock watch dates look current.")
        return 0
    print("Guide freshness: stale date-sensitive guides")
    for line in findings:
        print(f"::warning::{line}" if not args.strict else line)
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
