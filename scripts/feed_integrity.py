"""Production-only checks. Read inputs and outputs without repairing or seeding them."""
import argparse
import json
import subprocess
from datetime import datetime
from pathlib import Path

if __package__:
    from . import catalog
else:
    import catalog


def read(path):
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        raise ValueError(f"missing or invalid {path}") from None


def stamp(value):
    if not isinstance(value, str) or (result := datetime.fromisoformat(value)).tzinfo is None:
        raise ValueError("invalid observation time")
    return result


def snapshot(path, identity):
    doc = read(path)
    rows = doc.get("products") if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not rows or stamp(doc.get("run_started")) > stamp(doc.get("run_finished")):
        raise ValueError(f"missing or invalid observations in {path}")
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or row.get("status") not in catalog.STATUS_KEYS
                or not all(isinstance(row.get(k), str) and row[k] for k in ("url", "store_id", identity))
                or row["url"] in seen or not stamp(row.get("first_seen")) <= stamp(row.get("status_since"))
                <= stamp(row.get("checked_at"))):
            raise ValueError(f"invalid observation in {path}")
        seen.add(row["url"])
    return rows


def history(path):
    events = read(path)
    if not isinstance(events, list) or any(
            not isinstance(row, dict) or not all(row.get(k) for k in ("store_id", "url", "at", "from", "to"))
            for row in events):
        raise ValueError(f"invalid history in {path}")
    return events


def committed(path):
    return json.loads(subprocess.check_output(["git", "show", f"HEAD:{path.as_posix()}"]))


def check(data, *, compare=False, public=False, complete=False):
    """The two operational logs are established. A filtered public log may be empty."""
    stores = read(Path("stores.json")) if compare else None
    for folder, identity in (("", "canonical"), ("inks", "ink_id")):
        root = data / folder
        rows = snapshot(root / "stock.json", identity)
        if complete and not folder:
            # Only a joined scan owes a row for every current listing. A push
            # or a checkpoint can legitimately precede a new item's first check.
            expected = {(s["id"], p["url"]) for s in stores["stores"] if not s.get("link_only")
                        for p in s["products"]}
            if not expected <= {(r["store_id"], r["url"]) for r in rows}:
                raise ValueError("missing stock observations")
        path = root / "changes.json"
        events = history(path)
        if not public and not events:
            raise ValueError(f"empty established history in {path}")
        if public and any(r.get("hidden") for r in rows + events):
            raise ValueError(f"hidden entry in {root}")
        if not compare:
            continue
        if public:
            raw = Path("data") / folder
            products = read(raw / "stock.json")["products"]
            changes = history(raw / "changes.json")
            if folder:
                products = catalog.filter_ink_rows(products, stores, read(Path("inks.json")))
                changes = [e for e in changes if catalog.ink_history_eligible(e)]
            else:
                products = catalog.filter_stock_rows(products, stores)
                changes = catalog.filter_stock_rows(changes, stores)
            # A rebuild can align observation times to live and normalize display names.
            def states(items):
                return {(r["url"], r["store_id"], r[identity], r["status"]) for r in items}

            def transitions(items):
                return [(e["url"], e["store_id"], e["at"], e["from"], e["to"]) for e in items]

            if states(products) != states(rows) or transitions(changes) != transitions(events):
                raise ValueError(f"public output differs from eligible observations in {root}")
        else:
            prior = committed(path)
            if not isinstance(prior, list) or not prior:
                raise ValueError(f"invalid history baseline in {path}")
            if events[:len(prior)] != prior:
                # The stock checker can retire old events for newly link-only stores.
                excluded = set() if folder else catalog.link_only_ids(stores)
                retained = [e for e in prior if e["store_id"] not in excluded]
                if events[:len(retained)] != retained:
                    raise ValueError(f"lost or rewritten observations in {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("baseline", "candidate", "built", "artifact"))
    stage = parser.parse_args().stage
    if stage == "artifact":
        check(Path("out/data"), public=True)
    else:
        check(Path("data"), compare=stage != "baseline", complete=stage == "candidate")
        if stage == "built":
            check(Path("site/data"), public=True, compare=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError):
        raise SystemExit("::error::Stock or ink data failed integrity checks. Refusing to publish.") from None
