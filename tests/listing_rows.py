"""Independent checks on the public shop tables, including repeated shop names."""
from collections import Counter
import html
import re


def assert_listing_rows(case, doc, listings):
    """Check each monitored row, even if two variants share a title or a store."""
    expected = Counter()
    for item in listings:
        gone = item.get("gone_confirmed", False)
        status = "gone_confirmed" if gone else item["status"]
        name = item.get("title") or item["label"]
        expected[item["store_id"], status, name, None if gone else item["url"]] += 1
        if gone:
            case.assertNotIn(f'href="{html.escape(item["url"])}"', doc, item["url"])

    actual = Counter()
    for store, status, row in re.findall(
            r'<tr data-store="([^"]+)" data-status="([^"]+)"[^>]*>(.*?)</tr>', doc, re.S):
        variant = re.search(r'<span class="sub variant">(.*?)</span>', row, re.S)
        case.assertIsNotNone(variant, row)
        name = html.unescape(variant.group(1))
        links = re.findall(r'href="([^"]+)"', row)
        if status == "gone_confirmed":
            case.assertNotIn("href=", row)
            case.assertIn("Listing unavailable · under review", row)
            case.assertIn('class="shop-action">Under review', row)
            url = None
        else:
            # Both the shop name and the action must point to this exact variant.
            case.assertEqual(len(links), 2, row)
            case.assertEqual(links[0], links[1], row)
            url = html.unescape(links[0])
        actual[store, status, name, url] += 1
    case.assertFalse(expected - actual, f"Missing rows: {expected - actual}")
    case.assertFalse(actual - expected, f"Unexpected rows: {actual - expected}")
