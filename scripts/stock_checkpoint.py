"""One bounded head start for a stock restock during the paced shop scan.

The scanner has its own copy of the inputs. Only the foreground publisher
can write the queue. A checkpoint is a delta on the last complete publication,
never a new full-scan timestamp. The scanner remains the source of the final
rows, diagnostics, ink stage and change history.
"""
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import sys
import time

import catalog
import checker
import deliver_webhook as delivery
import mass_block_guard as guard
import new_in_stock as alerts
from require_fresh_pages_artifact import DeployRefused, fetch_live_json

STOCK = Path("data/stock.json")
HISTORY = Path("data/changes.json")
PENDING = Path("data/pending-webhooks.json")
BATCH_SECONDS = 5
# Bound the opportunity, not the paced scan. Late discoveries go through
# the normal end-of-pass path without delaying its publication.
WINDOW_SECONDS = 12 * 60


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1))


def instant(value):
    stamp = dt.datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("untimed observation")
    return stamp


def candidates(shop, batch, previous, now):
    """Derive events locally from a complete, healthy shop using the normal rules."""
    sid = shop["id"]
    rows, started = batch["rows"], instant(batch["started"])
    products = shop["products"]
    if (shop.get("link_only") or shop["platform"] not in ("hobonichi", "shopify")
            or not rows or len(rows) != len(products)
            or guard.over_half(sum(r["status"] == "unknown" for r in rows), len(rows))
            or len({p["url"] for p in products}) != len(products)):
        return []
    changes = []
    for product, raw in zip(products, rows):
        if (raw["store_id"] != sid or raw["url"] != product["url"]
                or raw["label"] != product["label"] or raw.get("section") != product.get("section")
                or raw.get("robots_paused") or not started <= instant(raw["checked_at"]) <= now):
            return []
        old = previous.get(checker.canonical_stock_url(raw["url"]))
        if not old or any(raw.get(k) != old.get(k) for k in ("store_id", "url", "label", "section")):
            continue
        if instant(old["checked_at"]) >= instant(raw["checked_at"]):
            continue
        row = dict(raw)
        checker.note_gone(old, row)
        events = checker.note_transition(old, row, [], link_only=set())
        for event in alerts.fresh_in_stock([], events):
            if (alerts.catalog_verdict(event, False) is True
                    and alerts.live_observation_ready(event, events, [row], [row])):
                changes.append((event, row))
    return changes


def collect(scan, *, clock=time.monotonic, sleep=time.sleep):
    """Return the first batch, independent of thread and catalog order."""
    shops = read(Path("stores.json"))["stores"]
    base = read(STOCK)["products"]
    prev = {checker.canonical_stock_url(r["url"]): r for r in base}
    if len(prev) != len(base):
        return []
    seen, batch = set(), []
    unknown = observed = 0
    end = clock() + WINDOW_SECONDS
    while clock() < end and not (scan / "exit").exists():
        for f in sorted((scan / "shops").glob("*.json")):
            if f not in seen:
                seen.add(f)
                snapshot = read(f)
                observed += len(snapshot["rows"])
                unknown += sum(r["status"] == "unknown" for r in snapshot["rows"])
                found = candidates(shops[int(f.stem)], snapshot, prev, dt.datetime.now(dt.timezone.utc))
                if found and not batch:
                    end = min(end, clock() + BATCH_SECONDS)
                batch.extend(found)
        sleep(1)
    if (scan / "exit").exists() or guard.over_half(unknown, observed):
        return []
    return batch


def prepare(scan, *, fetch=fetch_live_json):
    """Only replace verified restock rows. All other rows must match live."""
    import build_site as site
    from observation_times import align_times

    batch = read(scan / "offer.json")
    raw, history = read(STOCK), read(HISTORY)
    excluded = catalog.link_only_ids(site.stores)
    if any(c.get("store_id") in excluded for c in history):
        raise DeployRefused("defer history cleanup to the full scan")
    public = site.public_stock(raw)
    live = fetch("/data/stock.json")
    align_times(public, "/data/stock.json", fetch=lambda _: live)
    published = [site.project(c, site.PUBLIC_EVENT) for c in catalog.filter_stock_rows(history, site.stores)]
    if (guard.over_half(sum(r["status"] == "unknown" for r in public["products"]), len(public["products"]))
            or public != live or published != fetch("/data/changes.json")):
        raise DeployRefused("checkpoint base differs from live stock or history")
    raw.update({k: live[k] for k in ("run_started", "run_finished")})
    for row, served in zip(catalog.filter_stock_rows(raw["products"], site.stores), live["products"], strict=True):
        row["checked_at"] = served["checked_at"]
    pending = delivery.load_pending(PENDING, strict=True)
    known = {e["id"] for e in pending["events"]}
    events = []
    for change, fresh in batch:
        old = alerts.matching_listings(change, raw["products"])
        if (len(old) != 1 or instant(fresh["checked_at"]) <= instant(old[0]["checked_at"])
                or fresh["checked_at"] != change["at"]
                or checker.last_real_status(old[0]) != change["from"]
                or fresh.get("status") != change["to"]
                or instant(fresh["checked_at"]) <= instant(raw["run_finished"])
                or alerts.event_id(change) in known or alerts.catalog_verdict(change, False) is not True
                or not alerts.fresh_in_stock(history, [change])
                or not alerts.live_observation_ready(change, [change], [fresh], [fresh])):
            raise DeployRefused("inconsistent stock checkpoint")
        old[0].clear()
        old[0].update(fresh)
        events.append(change)
        history.append(change)
    if not events:
        raise DeployRefused("empty checkpoint")
    raw["summary"] = catalog.recount(raw["products"])
    # Private marker forces a subsequent complete snapshot commit even when
    # the only other differences are timestamps. Never project it to visitors.
    raw["checkpoint_shops"] = sorted({e["store_id"] for e in events})
    write(STOCK, raw)
    write(HISTORY, history)
    write(scan / "fresh.json", events)
    alerts.persist_unsent_file(scan / "fresh.json", PENDING)


def finish(scan):
    """Join the one network pass. Never import a worker's copy of the queue."""
    deadline = time.monotonic() + 25 * 60
    while not (scan / "exit").exists():
        if time.monotonic() > deadline:
            raise SystemExit("Stock worker did not finish")
        time.sleep(1)
    if (scan / "exit").read_text().strip() != "0":
        raise SystemExit("Stock worker failed")
    complete = read(scan / HISTORY)
    if (scan / "saved").exists():
        # Keep the already-committed prefix even if other shops completed
        # earlier in catalog order. No invented timestamp or second transition.
        saved = read(HISTORY)
        events = read(scan / "fresh.json")
        before = len(saved) - len(events)
        tail = complete[before:]
        if complete[:before] != saved[:before] or saved[before:] != events:
            raise ValueError("checkpoint and final history have different bases")
        products = read(scan / STOCK)["products"]
        for event in events:
            if tail.count(event) != 1 or not alerts.live_observation_ready(event, tail, products, products):
                raise ValueError("full scan did not reproduce the checkpoint")
            tail.remove(event)
        write(scan / HISTORY, saved + tail)
    for path in [STOCK, HISTORY, Path("data/robots-blocks.json"),
                 Path("data/robots-cache.json"), Path("data/dead-links.json")]:
        if path in (STOCK, HISTORY) or (scan / path).exists():
            shutil.copyfile(scan / path, path)


if __name__ == "__main__":
    action = sys.argv[1]
    directory = Path(os.environ["RUNNER_TEMP"]) / "stock-scan"
    if action == "collect":
        offer = collect(directory)
        if offer:
            write(directory / "offer.json", offer)
            with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                print("ready=true", file=output)
    elif action == "prepare":
        prepare(directory)
    elif action in ("live", "accepted"):
        changes = read(directory / "fresh.json")
        oldest = min(instant(c["at"]) for c in changes)
        age = int((dt.datetime.now(dt.timezone.utc) - oldest).total_seconds())
        print(f"Stock checkpoint {action}: {len(changes)} event(s), oldest observation {age}s ago")
    elif action == "finish":
        finish(directory)
    else:
        raise SystemExit("unknown checkpoint action")
