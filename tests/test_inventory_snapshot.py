"""Read-only snapshot and publication checks. Run independently after a local build."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import unittest

from reviewed_urls import awaiting_stock

ROOT = Path(__file__).resolve().parents[1]
STATUSES = {"sold_out", "in_stock", "preorder", "coming_soon", "unknown"}


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def index_rows(rows, identity):
    indexed = {}
    for row in rows:
        url = row["url"]
        if not url.startswith("https://") or not row["store_id"] or not row[identity] or url in indexed:
            raise ValueError(f"Invalid or duplicate listing: {url}")
        if row["status"] not in STATUSES:
            raise ValueError(f"Invalid status: {url}")
        if row.get("gone_confirmed") and not row.get("gone"):
            raise ValueError(f"Missing gone marker: {url}")
        if row.get("gone") and row["status"] != "unknown":
            raise ValueError(f"Removed listing with a live status: {url}")
        times = [datetime.fromisoformat(row[key]) for key in ("first_seen", "status_since", "checked_at")]
        if not all(t.tzinfo for t in times) or not times[0] <= times[1] <= times[2]:
            raise ValueError(f"Inconsistent observation times: {url}")
        indexed[url] = row
    return indexed


def awaiting_ink(ink, item, snapshot, pending, row):
    """Only a precise approval against this prior snapshot can precede a first observation."""
    matches = [p for p in pending if p["url"] == item["url"] and p.get("status") == "approved"]
    if len(matches) != 1:
        return False
    find = matches[0]
    return (find.get("first_check") == dict(after=snapshot["run_finished"], hidden=row is not None,
                                            color=item.get("color"))
            and find["store_id"] == item["store_id"] and find["brand"] == ink["brand"]
            and find.get("approved_into") == ink["id"]
            and item.get("variant_id") == find.get("variant_id")
            and (row is None or (row.get("hidden") is True and row["store_id"] == find["store_id"]
                                 and row["ink_id"] == find["id"] and row["brand"] == find["brand"])))


class SnapshotTests(unittest.TestCase):
    def test_catalog_and_monitored_rows_agree(self):
        stores = load("stores.json")["stores"]
        checked = {p["url"] for s in stores if not s.get("link_only") for p in s["products"]}
        # A recently delisted URL can survive in the raw input until the next check.
        snapshot = load("data/stock.json")
        saved = index_rows((r for r in snapshot["products"] if r["url"] in checked), "canonical")
        waiting = awaiting_stock(stores, snapshot)
        for store in stores:
            if store.get("link_only"):
                continue
            for item in store["products"]:
                url = item["url"]
                if url in waiting and url not in saved:
                    continue
                self.assertIn(url, saved, url)
                row = saved[url]
                self.assertEqual((row["store_id"], row["canonical"]), (store["id"], item["canonical"]), url)

    def test_approved_inks_keep_the_correct_shop_and_item(self):
        snapshot = load("data/inks/stock.json")
        pending = load("data/inks/pending.json")
        shops = {s["id"] for s in load("stores.json")["stores"] if not s.get("link_only")}
        saved = index_rows(snapshot["products"], "ink_id")
        retired = load("data/inks/retired.json")
        for ink in load("inks.json")["inks"]:
            for item in ink["listings"]:
                url = item["url"]
                if item["store_id"] not in shops or (ink["id"] in retired and url not in saved):
                    continue
                if url not in saved or saved[url].get("hidden"):
                    self.assertTrue(awaiting_ink(ink, item, snapshot, pending, saved.get(url)), url)
                    continue
                self.assertEqual((saved[url]["store_id"], saved[url]["ink_id"]),
                                 (item["store_id"], ink["id"]), url)


class PublicationTests(unittest.TestCase):
    def test_built_feeds_match_eligible_saved_rows(self):
        stores = load("stores.json")["stores"]
        checked = {s["id"] for s in stores if not s.get("link_only")}
        stock = {p["url"] for s in stores if s["id"] in checked for p in s["products"]}
        inks = {p["url"] for i in load("inks.json")["inks"] for p in i["listings"] if p["store_id"] in checked}
        for prefix, identity, approved in (("", "canonical", stock), ("inks/", "ink_id", inks)):
            snapshot = load(f"data/{prefix}stock.json")
            raw = snapshot["products"]
            public = load(f"site/data/{prefix}stock.json")
            for key in ("run_started", "run_finished"):
                self.assertEqual(public[key], snapshot[key])
            finished = datetime.fromisoformat(public["run_finished"])
            actual = index_rows(public["products"], identity)
            eligible = {r["url"]: r for r in raw if r["url"] in approved and not r.get("hidden")}
            self.assertEqual(actual.keys(), eligible.keys())
            counts = Counter(r["status"] for r in eligible.values())
            self.assertEqual(public["summary"], {status: counts[status] for status in STATUSES})
            for url, row in actual.items():
                self.assertFalse(row.get("hidden"), url)
                # A checkpoint can legitimately include newer observations
                # without advancing the last full-scan finish.
                if row["store_id"] not in snapshot.get("checkpoint_shops", []):
                    self.assertLessEqual(datetime.fromisoformat(row["checked_at"]), finished, url)
                for field in (identity, "store_id", "status", "first_seen", "status_since", "gone_confirmed", "checked_at"):
                    self.assertEqual(row.get(field), eligible[url].get(field), (url, field))


if __name__ == "__main__":
    unittest.main()
