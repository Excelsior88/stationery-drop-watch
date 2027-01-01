"""Compare two local observations. Only fixed labels and counts go to Actions."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import subprocess

FEEDS = {"stock": "data/stock.json", "ink": "data/inks/stock.json"}
VARIANT = re.compile(r"variant (?:ID missing or invalid|[0-9]+ (?:no longer on this product|does not match the listing URL))")


def index(doc):
    rows = doc["products"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty observations")
    result = {}
    for row in rows:
        if row.get("hidden"):
            continue
        key = row["store_id"], row["url"]
        if key in result:
            raise ValueError("ambiguous observation")
        result[key] = row
    return result


def reason(row):
    if row.get("status") != "unknown":
        return None
    error = row.get("error") or ""
    if row.get("robots_paused"):
        return "shop pause"
    if error == "Shopify product handle mismatch":
        return "product mismatch"
    if VARIANT.fullmatch(error):
        return "variant mismatch"
    if row.get("gone_confirmed"):
        return "confirmed removal"
    return None


def compare(before, after):
    """Return affected shop counts by category. Do not treat a delisting as an outage."""
    old, new = index(before), index(after)
    signals = defaultdict(Counter)
    totals, lost, readable = Counter(), Counter(), Counter()
    for key, row in new.items():
        sid, _ = key
        previous = old.get(key, {})
        why = reason(row)
        if why and why != reason(previous):
            signals[why][sid] += 1
        # Compare the same active URLs. A new approval, hidden candidate or
        # catalog removal must not move the denominator of a shop comparison.
        if not previous or previous.get("gone_confirmed") or row.get("gone_confirmed"):
            continue
        totals[sid] += 1
        if row["status"] != "unknown":
            readable[sid] += 1
        elif previous["status"] != "unknown":
            lost[sid] += 1
    for sid, n in lost.items():
        if not readable[sid] or n >= 5 or (n >= 3 and 10 * n >= totals[sid]):
            signals["lost coverage"][sid] = n
    # A distributed outage can stay below every individual shop threshold.
    if sum(lost.values()) >= 20:
        signals["lost coverage"] = lost
    return dict(signals)


def monitor(base, include_ink, *, load_old, load_new):
    for name, path in FEEDS.items():
        if name == "ink" and not include_ink:
            continue  # the normal carry-forward step reports the failed scan
        try:
            signals = compare(load_old(base, path), load_new(path))
        except (OSError, subprocess.SubprocessError, LookupError, TypeError, ValueError,
                AttributeError, RecursionError):
            print(f"::warning::Cannot compare {name} retailer coverage for this scan.")
            continue
        for category, shops in sorted(signals.items()):
            print(f"::warning title=Retailer coverage::{name} / {category} / "
                  f"listings={sum(shops.values())}, shops={len(shops)}. Review scan results.")


def previous(sha, path):
    return json.loads(subprocess.check_output(["git", "show", f"{sha}:{path}"], timeout=5,
                                               stderr=subprocess.DEVNULL))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("--ink-outcome", required=True)
    args = parser.parse_args()
    if not re.fullmatch("[a-f0-9]{40}", args.base):
        raise SystemExit("::warning::Missing comparison revision.")
    monitor(args.base, args.ink_outcome == "success", load_old=previous,
            load_new=lambda path: json.loads(Path(path).read_bytes()))
