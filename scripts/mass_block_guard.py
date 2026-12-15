#!/usr/bin/env python3
"""Hold a checker run when a blocked runner turns most listings into "Couldn't check".

Dec 11, 2026: one GitHub-hosted runner IP got HTTP 403 from shop CDNs. 1,343 of 1,478
stock listings and all 353 ink listings came back status "unknown". Publishing that
would replace the live site with a failed check. A later run the same evening still
had 762 of 1,478 stock listings unknown, almost all HTTP 403.

Thresholds (strictly greater than):
  stock: more than half of data/stock.json listings are unknown
  ink:   more than 80% of data/inks/stock.json listings are unknown

Either one is enough. One shop, even the largest, stays under both. Exit 0 either way.
When the threshold trips, print a GitHub Actions warning and set blocked=true on
$GITHUB_OUTPUT so the workflow skips the rebuild, commit, and deploy.

--stock-only applies just the stock line. The checker pings stock restocks as soon as
the stock checker finishes, and that ping has to know whether this run's stock results
are a mass failure before the ink checker has started.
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

def counts(path):
    """(unknown, total) for a stock file. A missing file is 0/0 (nothing new to judge)."""
    path = Path(path)
    if not path.is_file():
        return 0, 0
    data = json.loads(path.read_text())
    products = data.get("products") or []
    if not isinstance(products, list):
        raise SystemExit(f"{path}: products is not a list")
    unknown = sum(1 for row in products if isinstance(row, dict) and row.get("status") == "unknown")
    return unknown, len(products)

def decide(stock_unknown, stock_total, ink_unknown, ink_total):
    """Return (blocked, one-line message). blocked when stock >50% unknown or ink >80% unknown."""
    stock_hit = over_half(stock_unknown, stock_total)
    ink_hit = over_eighty(ink_unknown, ink_total)
    counts_line = (f"{stock_unknown}/{stock_total} stock listings unknown, "
                   f"{ink_unknown}/{ink_total} ink listings unknown")
    if not (stock_hit or ink_hit):
        return False, f"Check results: {counts_line}. Under the mass-block thresholds; continuing."
    why = []
    if stock_hit:
        why.append(f"stock {stock_unknown}/{stock_total} unknown exceeds 50%")
    if ink_hit:
        why.append(f"ink {ink_unknown}/{ink_total} unknown exceeds 80%")
    return True, (
        f"Mass check failure ({'; '.join(why)}). Counts: {counts_line}. "
        "Skipping rebuild, commit, and deploy so the live site keeps the last good data.")

def stock_hold(unknown, total):
    """The stock line on its own. True when more than half of the stock listings are unknown."""
    if not over_half(unknown, total):
        return False, (f"Stock check: {unknown}/{total} listings unknown. "
                       "Under the 50% line; stock restocks can be alerted.")
    return True, (
        f"Mass check failure (stock {unknown}/{total} unknown exceeds 50%). "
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
