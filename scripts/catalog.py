#!/usr/bin/env python3
"""One catalog eligibility filter for pages, published JSON, and notification inputs.

Active outputs keep a row only when it still belongs to the current catalog:
the listing URL is tracked, the shop is not a takedown or link-only shop, and
ink rows are owner-approved, not hidden, and still listed in inks.json.

History is separate. data/changes.json and data/inks/changes.json keep the
checker's append-only log, including events whose listing later left the
catalog. Published site/data/changes.json uses the same active filter as the
pages. Published site/data/inks/changes.json keeps historical ink events that
are not hidden, because that public history is an intentional retention of
past ink observations. Notification inputs use the active filter only.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

TAKEDOWN_SECTIONS = ("travelers", "midori")
TAKEDOWN_STORES = {"travelerscompanyusa", "mdproductusa"}
STATUS_KEYS = ("in_stock", "preorder", "coming_soon", "sold_out", "unknown")


def load_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text())


def load_stores(path=None):
    return load_json(path or (ROOT / "stores.json"), {"stores": []})


def load_inks(path=None):
    return load_json(path or (ROOT / "inks.json"), {"brands": {}, "inks": []})


def tracked_urls(stores):
    return {p["url"] for s in stores.get("stores", []) for p in s.get("products", [])}


def link_only_ids(stores):
    return {s["id"] for s in stores.get("stores", []) if s.get("link_only")}


def store_ids(stores):
    return {s["id"] for s in stores.get("stores", [])}


def stock_row_eligible(row, stores):
    """True when a stock or stock-change row belongs on the active site."""
    if not isinstance(row, dict):
        return False
    if row.get("section") in TAKEDOWN_SECTIONS or row.get("store_id") in TAKEDOWN_STORES:
        return False
    if row.get("store_id") in link_only_ids(stores):
        return False
    url = row.get("url")
    return bool(url) and url in tracked_urls(stores)


def ink_catalog_index(inks):
    ids = {i["id"] for i in inks.get("inks", [])}
    urls = {listing["url"] for ink in inks.get("inks", []) for listing in ink.get("listings", [])}
    return ids, urls


def ink_row_eligible(row, stores, inks):
    """True when an ink row belongs on the active site and in notification inputs."""
    if not isinstance(row, dict) or row.get("hidden"):
        return False
    ink_ids, ink_urls = ink_catalog_index(inks)
    if row.get("ink_id") not in ink_ids or row.get("url") not in ink_urls:
        return False
    if row.get("store_id") not in store_ids(stores) or row.get("store_id") in TAKEDOWN_STORES:
        return False
    if row.get("store_id") in link_only_ids(stores):
        return False
    return True


def ink_history_eligible(row):
    """Public ink history keeps past events that were never hidden pending finds."""
    return isinstance(row, dict) and not row.get("hidden")


def filter_stock_rows(rows, stores):
    return [row for row in rows or [] if stock_row_eligible(row, stores)]


def filter_ink_rows(rows, stores, inks):
    return [row for row in rows or [] if ink_row_eligible(row, stores, inks)]


def recount(rows):
    return {key: sum(1 for row in rows if row.get("status") == key) for key in STATUS_KEYS}


def notification_stock_change(change, stores):
    return stock_row_eligible(change, stores)


def notification_ink_change(change, stores, inks):
    return ink_row_eligible(change, stores, inks)
