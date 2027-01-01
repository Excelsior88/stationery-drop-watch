"""Exercise the real approve and staged ink paths on temporary files. No retailer traffic."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import catalog
import ink_tracker as ink
import reviewed_urls
import test_inventory_snapshot as checks

OLD, NEXT, LAST = ("2027-01-01T12:00:00+00:00", "2027-01-01T12:30:00+00:00", "2027-01-01T13:00:00+00:00")
URL = "https://fixture.test/products/sample"
FIND = dict(id="find-shop-sample", store_id="shop", url=URL, title="Sample", brand="sailor", status="pending")
STORES = {"stores": [dict(id="shop", name="Shop", url="https://fixture.test", platform="shopify", products=[])]}


def sample(at, **extra):
    return dict(store_id="shop", store="Shop", brand="sailor", ink_id="sample", label="Sample",
                ink="Sample", url=URL, section="inks", checked_at=at, status="in_stock", **extra)


class FirstObservationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.multiple(ink, ROOT=root, DATA=root / "data/inks", CONFIG=root / "inks.json"))
        self.enterContext(patch.object(checks, "ROOT", root))
        ink.dump(root / "stores.json", STORES)
        ink.dump(ink.CONFIG, {"brands": {"sailor": {"shops": ["shop"]}}, "inks": []})
        ink.dump(ink.DATA / "pending.json", [FIND])
        ink.dump(ink.DATA / "retired.json", {})
        self.check = checks.SnapshotTests().test_approved_inks_keep_the_correct_shop_and_item

    def approve(self, hidden):
        rows = []
        if hidden:
            row = sample(OLD, first_seen=OLD, status_since=OLD, hidden=True)
            row["ink_id"] = FIND["id"]
            rows.append(row)
        ink.dump(ink.DATA / "stock.json", dict(products=rows, run_finished=OLD))
        ink.approve([FIND["id"], "--ink", "sample", "--name", "Sample"])
        self.check()
        self.assertEqual(catalog.filter_ink_rows(rows, STORES, ink.load(ink.CONFIG, None)), [])

    def cycle(self):
        stage = ink.ROOT / "staged.json"
        ink.dump(stage, dict(started=NEXT, finished=NEXT, rows=[]))
        with self.assertRaises(ValueError):
            ink.check(["--from-scan", str(stage)])
        self.check()  # A failed or held scan leaves the previous snapshot retryable.
        for at in (NEXT, LAST):
            ink.dump(stage, dict(started=at, finished=at, rows=[sample(at)]))
            ink.check(["--from-scan", str(stage)])
            self.check()
            stock = ink.load(ink.DATA / "stock.json", None)
            visible = catalog.filter_ink_rows(stock["products"], STORES, ink.load(ink.CONFIG, None))
            self.assertEqual([(r["url"], r["ink_id"]) for r in visible], [(URL, "sample")])
            self.assertEqual(ink.load(ink.DATA / "changes.json", None), [])
        ink.dump(ink.DATA / "stock.json", dict(products=[], run_finished=LAST))
        with self.assertRaises(AssertionError):
            self.check()  # A completed scan expires the exception.

    def test_approval_before_any_observation(self):
        self.approve(False)
        self.cycle()

    def test_approval_after_hidden_observation(self):
        self.approve(True)
        self.cycle()

    def test_hidden_listing_must_match_the_approval(self):
        self.approve(True)
        stock = ink.load(ink.DATA / "stock.json", None)
        r = stock["products"][0]
        for bad in ([], [dict(r, ink_id="other")], [dict(r, store_id="elsewhere")],
                    [dict(r, hidden=False)], [dict(r, brand="other")], [r, r]):
            ink.dump(ink.DATA / "stock.json", dict(stock, products=bad))
            with self.assertRaises((AssertionError, ValueError)):
                self.check()

    def test_reviewed_stock_addition_is_bound_to_one_listing_and_one_snapshot(self):
        url = URL + "?variant=12"
        product = dict(url=url, canonical="item", variant_id=12)
        store = dict(STORES["stores"][0], products=[product])
        self.enterContext(patch.dict(reviewed_urls.FIRST_STOCK_CHECK, {url: ("shop", "item", 12, OLD)}))
        check = checks.SnapshotTests().test_catalog_and_monitored_rows_agree
        ink.dump(ink.ROOT / "stores.json", {"stores": [store]})
        ink.dump(ink.ROOT / "data/stock.json", dict(products=[], run_finished=OLD))
        check()
        for wrong in (dict(product, canonical="other"), dict(product, variant_id=8), dict(product, url=URL)):
            ink.dump(ink.ROOT / "stores.json", {"stores": [dict(store, products=[wrong])]})
            with self.assertRaises(AssertionError):
                check()
        ink.dump(ink.ROOT / "stores.json", {"stores": [store]})
        ink.dump(ink.ROOT / "data/stock.json", dict(products=[], run_finished=NEXT))
        with self.assertRaises(AssertionError):
            check()

    def test_public_time_matches_snapshot_even_at_checkpoint(self):
        row = sample(NEXT, first_seen=OLD, status_since=OLD, canonical="item")
        root = ink.ROOT
        ink.dump(root / "stores.json", {"stores": [dict(STORES["stores"][0], products=[dict(url=URL)])]})
        empty = dict(products=[], run_started=OLD, run_finished=OLD, summary=catalog.recount([]))
        full = dict(empty, products=[row], summary=catalog.recount([row]))
        for prefix in ("data", "site/data"):
            ink.dump(root / prefix / "inks/stock.json", empty)
            ink.dump(root / prefix / "stock.json", full)
        check = checks.PublicationTests().test_built_feeds_match_eligible_saved_rows
        with self.assertRaises(AssertionError):
            check()
        ink.dump(root / "data/stock.json", dict(full, checkpoint_shops=["shop"]))
        check()
        ink.dump(root / "site/data/stock.json", dict(full, products=[dict(row, checked_at=LAST)]))
        with self.assertRaises(AssertionError):
            check()
