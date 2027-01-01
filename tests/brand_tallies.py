"""Expected brand headers derived from the listings behind each tracker."""
from collections import Counter, defaultdict
import html


def expected_brand_tallies(site, slug):
    group = next(g for g in site.GROUPS if g["slug"] == slug)
    counts = defaultdict(Counter)
    for row in site.group_listings(group) + site.link_listings(group["match"]):
        brand = site.brand_dom_id(site.dotgrid_brand_of(site.listing_group_id(row)))
        counts[brand]["gone" if site.listing_gone(row) else row["status"]] += 1

    expected = {}
    for brand, c in counts.items():
        known = sum(c.values()) - c["gone"] - c["link_only"] - c["unknown"]
        parts = []
        if known:
            parts.append(f"{c['in_stock']} of {known} in stock")
            if c["preorder"]:
                parts.append(f"{c['preorder']} preorder")
            if c["unknown"]:
                parts.append(f"{c['unknown']} couldn't be checked")
        elif c["unknown"]:
            parts.append(f"couldn't check these {c['unknown']} listings")
        elif c["link_only"]:
            parts.append("Link only, we don't check stock")
        if c["gone"]:
            parts.append(site.unavailable_count(c["gone"]))
        expected[brand] = html.escape(" · ".join(parts))
    return expected
