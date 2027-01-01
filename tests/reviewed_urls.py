"""Test expectations for reviewed Shopify handle changes. Never rewrites inventory.

Keep the original URLs in the catalog regression tests. A reviewed move maps one
original URL to (new URL, shop ID, canonical ID). Include each reviewed variant
separately. Never populate this from the current catalog or suggested redirects.
"""
import re
from urllib.parse import urlsplit

APPROVED_MOVES = {}

# Optional for reviewed stock additions without a saved baseline. A URL maps
# to (shop ID, canonical, variant ID or None, previous stock run_finished).
# A new full scan expires it. A checkpoint retains the full scan's timestamp.
FIRST_STOCK_CHECK = {}


def awaiting_stock(stores, snapshot):
    return {p["url"] for s in stores if not s.get("link_only") for p in s["products"]
            if FIRST_STOCK_CHECK.get(p["url"]) ==
            (s["id"], p["canonical"], p.get("variant_id"), snapshot["run_finished"])}


def reviewed_url(original):
    if original not in APPROVED_MOVES:
        return original
    destination, _, _ = APPROVED_MOVES[original]
    old, new = urlsplit(original), urlsplit(destination)
    if (not re.fullmatch(r"https://[a-z0-9.-]+/products/[^/?#\s]+(?:\?variant=\d+)?", original)
            or not re.fullmatch(r"/products/[a-zA-Z0-9_-]+", new.path)
            or destination != old._replace(path=new.path).geturl()
            or new.path == old.path or destination in APPROVED_MOVES):
        raise AssertionError(f"Expected a single same-shop handle change for {original}")
    return destination


def reviewed_shops(pins):
    return {shop: reviewed_url(url) for shop, url in pins.items()}


def check_moves(catalog, observations):
    if not APPROVED_MOVES:
        return
    products = {p["url"]: (s, p) for s in catalog["stores"] for p in s["products"]}
    saved = {row["url"]: row for row in observations}
    destinations = set()
    for old, (_, store_id, canonical) in APPROVED_MOVES.items():
        url = reviewed_url(old)
        if old in products or url not in products or url not in saved or url in destinations:
            raise AssertionError(f"Incomplete or conflicting listing move for {old}")
        destinations.add(url)
        shop, product = products[url]
        row = saved[url]
        query = urlsplit(url).query
        variant = int(query.split("=")[1]) if query else None
        if (not canonical or shop.get("platform") != "shopify" or shop.get("link_only")
                or shop["id"] != store_id or row["store_id"] != store_id
                or product.get("canonical") != canonical or row.get("canonical") != canonical
                or product.get("variant_id") != variant):
            raise AssertionError(f"Listing identity changed for {old}")
