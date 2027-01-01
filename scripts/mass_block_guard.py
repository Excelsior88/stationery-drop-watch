#!/usr/bin/env python3
"""Protect the last publication from widespread unreadable listings.

Keep the catastrophic limits for every catalog size. At 100 or more unknown
listings in a feed, also catch partial outages above 30% stock or 25% ink.
All comparisons are strict. A hold is a successful check with blocked=true,
so subsequent scheduled scans can recover without a manual intervention.

--stock-only checks the stock side of the same rule before stock alerts.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT / "data" / "stock.json"
INK = ROOT / "data" / "inks" / "stock.json"

# unknown/total > 1/2, and unknown/total > 4/5. Integer compare, so 50% and 80% do not trip.
def over_half(unknown, total):
    return total > 0 and unknown * 2 > total

def over_eighty(unknown, total):
    return total > 0 and unknown * 5 > total * 4

# The checkpoint proof treats every unfinished listing as unknown. For a
# fixed catalog, reducing the unknown count must never turn a pass into a hold.
PARTIAL_MIN = 100


def stock_limit(unknown, total):
    """Return the breached percentage, or None for a safe count."""
    if over_half(unknown, total):
        return 50
    if total > 0 and unknown >= PARTIAL_MIN and unknown * 10 > total * 3:
        return 30
    return None


def ink_limit(unknown, total):
    if over_eighty(unknown, total):
        return 80
    if total > 0 and unknown >= PARTIAL_MIN and unknown * 4 > total:
        return 25
    return None


def counts(path):
    """Unreadable or incomplete input is never evidence of a healthy feed."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError, RecursionError):
        return 0, 0
    products = data.get("products") if isinstance(data, dict) else None
    statuses = ("unknown", "in_stock", "sold_out", "preorder", "coming_soon")
    if (not isinstance(products, list) or not products or
            any(not isinstance(row, dict) or row.get("status") not in statuses for row in products)):
        return 0, 0
    return sum(row["status"] == "unknown" for row in products), len(products)

def decide(stock_unknown, stock_total, ink_unknown, ink_total):
    """Return (blocked, one-line message) for the pair of feeds."""
    if stock_total <= 0 or ink_total <= 0:
        feed = "stock" if stock_total <= 0 else "ink"
        return True, f"Missing, empty or invalid {feed} feed. Holding publication."
    stock_hit = stock_limit(stock_unknown, stock_total)
    ink_hit = ink_limit(ink_unknown, ink_total)
    counts_line = (f"{stock_unknown}/{stock_total} stock listings unknown, "
                   f"{ink_unknown}/{ink_total} ink listings unknown")
    if not (stock_hit or ink_hit):
        return False, f"Check results: {counts_line}. Under the mass-block thresholds; continuing."
    why = []
    if stock_hit:
        why.append(f"stock {stock_unknown}/{stock_total} unknown exceeds {stock_hit}%")
    if ink_hit:
        why.append(f"ink {ink_unknown}/{ink_total} unknown exceeds {ink_hit}%")
    return True, (
        f"Mass check failure ({'; '.join(why)}). Counts: {counts_line}. "
        "Skipping rebuild, commit, and deploy so the live site keeps the last good data.")

def stock_hold(unknown, total):
    if total <= 0:
        return True, "Missing, empty or invalid stock feed. Holding stock alerts."
    limit = stock_limit(unknown, total)
    if limit is None:
        return False, (f"Stock check: {unknown}/{total} listings unknown. "
                       "Within the stock limits; stock restocks can be alerted.")
    return True, (
        f"Mass check failure (stock {unknown}/{total} unknown exceeds {limit}%). "
        "Not pinging stock restocks. The full guard still decides the publish.")


def emit(blocked, message):
    if blocked:
        print(f"::warning::{message}")
    else:
        print(message)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"blocked={'true' if blocked else 'false'}\n")

def main(argv):
    args = list(argv[1:])
    stock_only = "--stock-only" in args
    args = [a for a in args if a != "--stock-only"]
    stock_path = args[0] if len(args) > 0 else str(STOCK)
    if stock_only:
        blocked, message = stock_hold(*counts(stock_path))
    else:
        ink_path = args[1] if len(args) > 1 else str(INK)
        blocked, message = decide(*counts(stock_path), *counts(ink_path))
    emit(blocked, message)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
