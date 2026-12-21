#!/usr/bin/env python3
"""Flag date-sensitive guides whose cutoff or release copy has gone stale.

Reads data/guide_dates.json, lamy.json and the Christmas 2026 calendar, and checks the
restock-frequency guide: its counts are rebuilt from the stock logs on every build, so only its
quoted JetPens FAQ facts can go stale, and they are flagged for a re-read after 30 days.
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
GUIDE_DATES = ROOT / "data" / "guide_dates.json"
LAMY = ROOT / "lamy.json"
CHRISTMAS_END = dt.date(2026, 12, 25)
LAMY_MAX_AGE_DAYS = 21
CHRISTMAS_MAX_AGE_DAYS = 3
RESTOCK_GUIDE_PAGE = ROOT / "site" / "how-often-do-stationery-shops-restock" / "index.html"
JETPENS_MAX_AGE_DAYS = 30


def load_json(path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def parse_day(value):
    if not value:
        return None
    return dt.date.fromisoformat(str(value)[:10])


def restock_guide_jetpens_read_on():
    """The JetPens FAQ read date written in the guide builder, or None if the guide isn't on this branch."""
    import re
    src = ROOT / "scripts" / "build_site.py"
    if not src.exists():
        return None
    m = re.search(r'^RESTOCK_GUIDE_JETPENS_READ = "(\d{4}-\d{2}-\d{2})"', src.read_text(), re.M)
    return parse_day(m.group(1)) if m else None


def check_restock_guide(today):
    findings = []
    if not RESTOCK_GUIDE_PAGE.exists():
        return findings
    read_on = restock_guide_jetpens_read_on()
    if not read_on:
        findings.append("Restock-frequency guide: no JetPens FAQ read date (RESTOCK_GUIDE_JETPENS_READ) is recorded.")
    elif (today - read_on).days > JETPENS_MAX_AGE_DAYS:
        findings.append(
            f"Restock-frequency guide: JetPens FAQ facts were last read {read_on.isoformat()}, "
            f"more than {JETPENS_MAX_AGE_DAYS} days before {today.isoformat()}; re-read https://www.jetpens.com/help/FAQ."
        )
    page = RESTOCK_GUIDE_PAGE.read_text()
    if "https://www.jetpens.com/help/FAQ" not in page or "link-only on Stationery Drop Watch" not in page:
        findings.append("Restock-frequency guide: the JetPens FAQ source link or the link-only note is missing from the page.")
    return findings


def check(today=None):
    today = today or dt.datetime.now(dt.timezone.utc).date()
    dates = load_json(GUIDE_DATES, {})
    findings = []

    xmas = dates.get("build_christmas_cutoffs") or {}
    xmas_day = parse_day(xmas.get("date"))
    if not xmas_day:
        findings.append("Christmas delivery guide: data/guide_dates.json has no build_christmas_cutoffs date.")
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
    findings += check_restock_guide(today)
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--today", help="Override today's date (YYYY-MM-DD) for tests.")
    parser.add_argument("--strict", action="store_true", help="Exit 1 when a guide is stale.")
    args = parser.parse_args(argv)
    today = parse_day(args.today) if args.today else None
    findings = check(today)
    if not findings:
        print("Guide freshness: Christmas delivery, Lamy calendar and restock-frequency guide dates look current.")
        return 0
    print("Guide freshness: stale date-sensitive guides")
    for line in findings:
        print(f"::warning::{line}" if not args.strict else line)
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
