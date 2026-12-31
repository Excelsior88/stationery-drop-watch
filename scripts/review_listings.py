"""Offline review of unchecked listings from one checkout. Prints JSON, never fetches or writes."""
from collections import Counter
import json
import re
from pathlib import Path
from urllib.parse import urlparse

import checker

ROOT = Path(__file__).resolve().parents[1]
ACTIONS = {
    "confirmed_gone": "Review the shop's recorded candidates. Verify the exact product and get approval before replacing its URL.",
    "first_missing": "Wait for another normal check to confirm that the page is gone.",
    "mixed_variants": "Keep unknown at product level. Confirm individual variants before splitting the listing.",
    "variant_unverified": "Verify that the exact variant is still offered. Other sizes and colors cannot establish its status.",
    "page_unverified": "Check whether this product has moved or lacks a matching availability offer.",
    "other": "Review the failed check before changing the listing.",
}


def reason(row):
    error = row.get("error") or ""
    if row.get("gone_confirmed"):
        return "confirmed_gone"
    if row.get("gone"):
        return "first_missing"
    if error == "named variants do not share one availability":
        return "mixed_variants"
    if error.startswith("variant ") or ("?variant=" in row["url"] and error.startswith(("HTTP 404 on .js", "HTTP 410 on .js"))):
        return "variant_unverified"
    if "HTTP 200 on page" in error:
        return "page_unverified"
    return "other"


def candidate_evidence(row, candidate):
    """Recheck old suggestions too. The daily catalog refresh can leave older, weaker matches."""
    old = urlparse(row["url"])
    try:
        new = urlparse(candidate.get("url") if isinstance(candidate.get("url"), str) else "")
    except ValueError:
        return "different_shop_or_path"
    match = candidate.get("matched_on")
    if old.query or new.query or match == "variant ID match":
        vid = candidate.get("variant_id")
        if not (match == "variant ID match" and re.fullmatch("[1-9][0-9]*", str(vid))
                and old.query == new.query == f"variant={vid}"):
            return "missing_variant_proof"
    if ((old.scheme, old.netloc) != (new.scheme, new.netloc) or new.path == old.path
            or new.fragment or new.params or not re.fullmatch(r"/products/[\w-]+", new.path)):
        return "different_shop_or_path"
    if candidate.get("flags") or checker.mismatch_flags(row.get("title") or row["label"], candidate.get("title")):
        return "identity_conflict"
    jan = checker.listing_jan(row["url"])
    if match == "variant ID match" or (match == "JAN/SKU match" and jan and candidate.get("jan") == jan):
        return "identifier_for_review"
    return "name_only"


def report(stock, dead):
    rows = []
    counts = Counter()
    evidence = Counter()
    for row in stock["products"]:
        if row.get("status") != "unknown":
            continue
        kind = reason(row)
        counts[kind] += 1
        item = {"store_id": row["store_id"], "label": row["label"], "url": row["url"], "reason": kind}
        entry = dead["listings"].get(row["url"], {})
        if kind == "confirmed_gone" and entry.get("status") == "gone" and entry.get("store_id") == row["store_id"]:
            item["first_seen_gone"] = row["first_seen_gone"]
            item["candidates"] = []
            for candidate in entry.get("candidates", []):
                verdict = candidate_evidence(row, candidate)
                evidence[verdict] += 1
                suggestion = {"title": candidate.get("title"), "evidence": verdict}
                if verdict == "identifier_for_review":
                    suggestion["url"] = candidate["url"]
                item["candidates"].append(suggestion)
        rows.append(item)
    return {
        "run_finished": stock["run_finished"], "listings": len(stock["products"]), "unknown": len(rows),
        "counts": counts, "candidate_counts": evidence,
        "actions": {key: ACTIONS[key] for key in counts},
        "rows": sorted(rows, key=lambda r: (r["reason"], r["store_id"], r["url"])),
    }


if __name__ == "__main__":
    data = ROOT / "data"
    print(json.dumps(report(json.loads((data / "stock.json").read_text()),
                            json.loads((data / "dead-links.json").read_text())), indent=2, ensure_ascii=False))
