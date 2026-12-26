#!/usr/bin/env python3
"""Keep last-checked rows for catalog listings this checker run never saw.

A stock run starts from the main it checked out, then catch_up_to_main.sh (or a
rejected-push retry) moves onto a newer main and writes this run's stock.json
over it. If that newer main added listings, this run's stock.json does not have
them. Rebuilding then drops the new tracker from the Trackers menu, footer and
sitemap, because LIVE is the sections that have rows in stock.json.

This copies those missing catalog rows back from the newer main's stock.json.
Statuses stay whatever that main already published. The next checker run
replaces them with a fresh check. Rows whose URL is no longer in stores.json
are not restored.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def catalog_urls(stores):
    urls = set()
    for store in stores.get("stores") or []:
        if store.get("link_only"):
            continue
        for product in store.get("products") or []:
            url = product.get("url")
            if url:
                urls.add(url)
    return urls


def merge(run_stock, main_stock, stores):
    """Return run_stock with main's catalog rows added for URLs this run did not check."""
    tracked = catalog_urls(stores)
    have = {row.get("url") for row in run_stock.get("products") or []}
    added = []
    for row in main_stock.get("products") or []:
        url = row.get("url")
        if url in tracked and url not in have:
            added.append(row)
            have.add(url)
    if not added:
        return run_stock, 0
    products = list(run_stock.get("products") or []) + added
    out = dict(run_stock)
    out["products"] = products
    out["summary"] = {k: sum(1 for r in products if r.get("status") == k)
                      for k in ("in_stock", "preorder", "coming_soon", "sold_out", "unknown")}
    return out, len(added)


def main(argv):
    if len(argv) != 2:
        raise SystemExit("usage: keep_unseen_catalog_stock.py <main-stock.json>")
    main_path = Path(argv[1])
    run_path = ROOT / "data" / "stock.json"
    stores = json.loads((ROOT / "stores.json").read_text())
    run_stock = json.loads(run_path.read_text())
    main_stock = json.loads(main_path.read_text())
    merged, n = merge(run_stock, main_stock, stores)
    if n:
        run_path.write_text(json.dumps(merged, indent=1, ensure_ascii=False))
        print(f"Kept {n} catalog listing(s) this check never saw, from the latest main stock.")
    else:
        print("No unseen catalog listings to keep.")


if __name__ == "__main__":
    main(sys.argv)
