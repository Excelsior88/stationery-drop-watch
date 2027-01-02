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
import subprocess
import sys
import time

import catalog
import checker
import deliver_webhook as delivery
import ink_tracker
import mass_block_guard as guard
import new_in_stock as alerts
from require_fresh_pages_artifact import DeployRefused, fetch_live_json

STOCK = Path("data/stock.json")
HISTORY = Path("data/changes.json")
PENDING = Path("data/pending-webhooks.json")
ROBOTS = Path("data/robots-cache.json")
BATCH_SECONDS = 5
# Bound the opportunity, not the paced scan. Late discoveries go through
# the normal end-of-pass path without delaying its publication.
WINDOW_SECONDS = 12 * 60


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    scratch = path.with_name(path.name + ".tmp")
    scratch.write_text(json.dumps(value, ensure_ascii=False, indent=1))
    scratch.replace(path)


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


def coverage(scan, shops, ink_plan, started):
    """Prove BOTH final thresholds even if every outstanding request fails.

    Use the scan's exact catalog denominators, including hidden pending inks.
    Each shop has one slot per feed. A stock completion replaces its prefix,
    never adds to it. Paused, malformed and unknown observations get no credit.
    """
    def known(path, shop, expected, *, ink=False):
        if not path.exists():
            return 0
        doc = read(path)
        rows = doc["rows"]
        if doc["started"] != started or len(rows) > len(expected):
            raise DeployRefused("checkpoint coverage from a different pass")
        count = 0
        for row, product in zip(rows, expected):
            if (row["store_id"] != shop["id"] or row["url"] != product["url"]
                    or (ink and (row["ink_id"], row.get("color"), row.get("hidden", False)) !=
                        (product["ink_id"], product.get("color"), product["hidden"]))):
                raise DeployRefused("checkpoint coverage differs from catalog")
            if (row.get("status") in checker.REAL_STATUSES and not row.get("robots_paused")
                    and instant(started) <= instant(row["checked_at"]) <= now):
                count += 1
        return count

    if not any(ink_plan.values()):
        return False
    now = dt.datetime.now(dt.timezone.utc)
    stocks = inks = known_stock = known_ink = 0
    for i, shop in enumerate(shops):
        if shop.get("link_only") or shop["platform"] not in ("shopify", "hobonichi"):
            continue
        slot = scan / "shops" / str(i)
        complete = slot.with_suffix(".json")
        stock_path = complete if complete.exists() else slot.with_suffix(".stock")
        stocks += len(shop["products"])
        known_stock += known(stock_path, shop, shop["products"])
        rows = ink_plan.get(shop["id"], [])
        inks += len(rows)
        known_ink += known(slot.with_suffix(".ink"), shop, rows, ink=True)
    if not stocks or inks != sum(map(len, ink_plan.values())):
        raise DeployRefused("incomplete checkpoint plan")
    blocked, _ = guard.decide(stocks - known_stock, stocks, inks - known_ink, inks)
    if not blocked:
        print(f"Verified {known_stock}/{stocks} stock and {known_ink}/{inks} ink. "
              "Both mass-block checks pass with every other listing unknown.")
    return not blocked


def blocked_base(products):
    # A delta cannot repair a degraded baseline. Leave recovery to a full pass.
    unknown = sum(r["status"] == "unknown" for r in products)
    return guard.decide(unknown, len(products), *guard.counts(Path("data/inks/stock.json")))[0]


def collect(scan, *, clock=time.monotonic, sleep=time.sleep):
    """Wait for complete candidate shops AND enough classified listings."""
    shops = read(Path("stores.json"))["stores"]
    raw = read(STOCK)
    if blocked_base(raw["products"]):
        return []
    if "checkpoint_shops" in raw:
        return []  # A previous pass did not finish. Require a full pass first.
    base = raw["products"]
    prev = {checker.canonical_stock_url(r["url"]): r for r in base}
    if len(prev) != len(base):
        return []
    ink_plan = ink_tracker.plan()[2]
    seen, batch = set(), []
    end = clock() + WINDOW_SECONDS
    started = batch_ready = None
    while clock() < end and not (scan / "exit").exists():
        for f in sorted((scan / "shops").glob("*.json")):
            if f in seen:
                continue
            seen.add(f)
            snapshot = read(f)
            if started is None:
                started = snapshot["started"]
                if instant(started) < instant(raw["run_finished"]):
                    return []
            if started != snapshot["started"] or f.stem != str(int(f.stem)) or int(f.stem) < 0:
                return []
            found = candidates(shops[int(f.stem)], snapshot, prev, dt.datetime.now(dt.timezone.utc))
            if found and not batch:
                batch_ready = clock() + BATCH_SECONDS
            batch.extend(found)
        if batch and clock() >= batch_ready and coverage(scan, shops, ink_plan, started):
            if (scan / "exit").exists():
                return []
            write(scan / "proof.json", {"started": started})
            return batch
        sleep(1)
    return []


def require_coverage(scan):
    started = read(scan / "proof.json")["started"]
    if ((scan / "exit").exists() or "checkpoint_shops" in read(STOCK)
            or not coverage(scan, read(Path("stores.json"))["stores"], ink_tracker.plan()[2], started)):
        raise DeployRefused("checkpoint requires a healthy running scan")


def prepare(scan, *, fetch=fetch_live_json):
    """Only replace verified restock rows. All other rows must match live."""
    import build_site as site
    from checkpoint_recovery import snapshot
    from observation_times import align_times

    require_coverage(scan)
    batch = read(scan / "offer.json")
    raw, history = read(STOCK), read(HISTORY)
    excluded = catalog.link_only_ids(site.stores)
    if any(c.get("store_id") in excluded for c in history):
        raise DeployRefused("defer history cleanup to the full scan")
    public = site.public_stock(raw)
    baseline = snapshot(fetch)
    live = fetch("/data/stock.json")
    align_times(public, "/data/stock.json", fetch=lambda _: live)
    published = site.public_stock_changes(history)
    if (blocked_base(public["products"]) or public != live
            or published != fetch("/data/changes.json")):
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
    write(scan / "baseline.json", baseline)
    write(STOCK, raw)
    write(HISTORY, history)
    write(scan / "fresh.json", events)
    alerts.persist_unsent_file(scan / "fresh.json", PENDING)


def stage_robots_changes(scan):
    """Carry only denial transitions into a checkpoint or a held run.

    The foreground may already contain unpublished results. Start from HEAD,
    and read the scanner's atomic snapshot once, even before the scan joins.
    Never infer permission from a missing entry or refresh unrelated TTLs.
    """
    if not (scan / ROBOTS).exists():
        return False
    observed = read(scan / ROBOTS)
    tracked = subprocess.check_output(["git", "ls-tree", "HEAD", "--", str(ROBOTS)])
    prior = json.loads(subprocess.check_output(["git", "show", f"HEAD:{ROBOTS}"])) if tracked else {}
    changed = False
    for base, entry in observed.items():
        denied = checker.robots_denied(entry)
        if denied == checker.robots_denied(prior.get(base)):
            continue
        if not denied and entry.get("status") not in (200, *checker.ROBOTS_ABSENT):
            raise ValueError("invalid robots.txt recovery")
        prior[base] = entry
        changed = True
    if changed:
        write(ROBOTS, prior)
    return changed


def finish(scan):
    """Join the one network pass. Never import a worker's copy of the queue."""
    # Leave time to report a dead scanner within the check job's 30-minute budget.
    deadline = float((scan / "deadline").read_text()) if (scan / "deadline").exists() else time.monotonic() + 25 * 60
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
                 ROBOTS, Path("data/dead-links.json")]:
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
    elif action == "baseline":
        print(read(directory / "baseline.json")[0])
    elif action in ("live", "accepted"):
        changes = read(directory / "fresh.json")
        oldest = min(instant(c["at"]) for c in changes)
        age = int((dt.datetime.now(dt.timezone.utc) - oldest).total_seconds())
        print(f"Stock checkpoint {action}: {len(changes)} event(s), oldest observation {age}s ago")
    elif action == "robots":
        if stage_robots_changes(directory):
            print("changed")
    elif action == "finish":
        finish(directory)
    else:
        raise SystemExit("unknown checkpoint action")
