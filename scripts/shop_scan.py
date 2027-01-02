"""Schedule the two feeds by retailer. Only the single shop worker touches its Host."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import time
from urllib.parse import urlparse

import checker
import ink_tracker

WORKERS = 14  # distinct shops. Host.get separately limits simultaneous requests.


def pages(store, inks):
    if store["platform"] == "hobonichi":
        return 1  # a single official feed
    urls = {row["url"].split("?")[0] for rows in (store["products"], inks) for row in rows}
    return len(urls) + 1  # currency


def handoff(path, started, rows):
    # One writer per shop and file. Incomplete data can only delay the checkpoint.
    try:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"started": started, "rows": rows}))
        tmp.replace(path)
    except (OSError, ValueError, TypeError):
        print("::warning::Shop handoff unavailable. Using the complete scan.")


def checkpoint_writer(spool, stores, started, finish):
    """Only complete stock results can nominate events, before any row processing."""
    slots = {s["id"]: i for i, s in enumerate(stores)}

    def write(store, rows):
        handoff(Path(spool) / f"{slots[store['id']]}.json", started, rows)
        return finish(store, rows) if finish is not None else rows

    return write


def schedule(stores, by):
    active = [s for s in stores if not s.get("link_only") and s["platform"] in ("shopify", "hobonichi")]
    # Refuse configuration aliases before opening a session. A second store ID
    # for the same host must never start a second independent request clock.
    if len({s["id"] for s in active}) != len(active):
        raise ValueError("duplicate shop id")
    seen = set()
    for s in active:
        host = urlparse(checker.store_host_base(s)).hostname.lower().removeprefix("www.")
        if host in seen:
            raise ValueError(f"duplicate shop host: {host}")
        seen.add(host)
        if s["platform"] == "shopify":
            for rows in (s["products"], by.get(s["id"], [])):
                if any(urlparse(p["url"]).hostname.lower().removeprefix("www.") != host for p in rows):
                    raise ValueError(f"listing does not belong to {host}")
    # Start the single-read official feed and the longest queues first. Results
    # are assembled in catalog order, never completion order.
    return sorted(active, key=lambda s: (s["platform"] != "hobonichi", -pages(s, by.get(s["id"], []))))


def collect(cfg, started, stage, finish_stock=None):
    stage.unlink(missing_ok=True)
    try:
        ink_cfg, _, by, _, _ = ink_tracker.plan()
    except (Exception, SystemExit) as exc:
        print(f"::warning::Ink plan unavailable ({type(exc).__name__}). Continuing stock only.")
        ink_cfg, by = None, {}
    stores = cfg["stores"]
    ordered = schedule(stores, by)
    if spool := os.environ.get("SDW_SHOP_RESULTS"):
        finish_stock = checkpoint_writer(spool, stores, started, finish_stock)
        slots = {s["id"]: i for i, s in enumerate(stores)}

    def scan(store):
        sid = store["id"]

        def progress(section):
            # Prefixes prove coverage only. They never nominate a restock.
            if not spool:
                return {}
            path = Path(spool) / f"{slots[sid]}.{section}"
            return {"progress": lambda rows: handoff(path, started, rows)}

        begin = time.monotonic()
        host, inks = None, []
        if store["platform"] == "hobonichi":
            stock = checker.check_hobonichi(store)
        else:
            host = checker.Host(checker.store_host_base(store))
            # Do not let a long shop-specific delay consume the entire job.
            if not host.robots_paused and host.delay > checker.DELAY and host.delay * pages(store, by.get(sid, [])) > 20 * 60:
                host.pause_for_rate()
            stock = checker.check_shopify_store(store, host=host, **progress("stock"))
        # Hand off complete stock before any ink work can delay this shop.
        if finish_stock is not None:
            stock = finish_stock(store, stock)
        if sid in by and host is not None:
            try:
                inks = ink_tracker.check_shop(sid, store, by[sid], ink_cfg, host=host, **progress("ink"))
                if spool:
                    handoff(Path(spool) / f"{slots[sid]}.ink", started, inks)
            except Exception as exc:
                print(f"::warning::Ink check failed for {sid} ({type(exc).__name__})")
        print(f"Shop {sid} finished in {time.monotonic() - begin:.1f}s", flush=True)
        return sid, (stock, inks, host)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        observations = dict(pool.map(scan, ordered))
    stock = [row for s in stores if s["id"] in observations for row in observations[s["id"]][0]]
    if ink_cfg is not None and all(sid in observations and len(observations[sid][1]) == len(by[sid]) for sid in by):
        inks = [row for sid in by for row in observations[sid][1]]
        stage.write_text(json.dumps(dict(started=started, finished=checker.now(), rows=inks)))
    return stock, {sid: h for sid, (_, _, h) in observations.items() if h is not None}
