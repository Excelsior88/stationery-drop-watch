"""A failed check ("unknown") must not hide a real status change, or invent one (owner t2712u, Dec 7, 2026).

Changes are judged against the last status a check actually read. Failed checks in between keep that status in
status_held, so sold_out, unknown, in_stock records sold_out -> in_stock exactly like sold_out -> in_stock does,
and in_stock, unknown, in_stock records nothing. The site still shows "Couldn't check" for the unknown rows.
"""
import unittest

import scripts.checker as checker
import scripts.new_in_stock as nis
import scripts.build_site as site

T0 = "2026-12-01T00:00:00+00:00"


def at(hour):
    return f"2026-12-01T{hour:02d}:00:00+00:00"


def run(statuses, store_id="atlas", url="https://example.test/products/weeks"):
    """Feed one listing through note_transition, one check per status. Returns (rows, changes)."""
    rows, changes, prev = [], [], None
    for i, st in enumerate(statuses):
        rec = {"status": st, "checked_at": at(i + 1), "store_id": store_id, "store": "Atlas",
               "label": "Weeks", "url": url}
        if st == "unknown":
            rec["error"] = "TimeoutError"
        checker.note_transition(prev, rec, changes)
        rows.append(rec)
        prev = rec
    return rows, changes


def pairs(changes):
    return [(c["from"], c["to"]) for c in changes]


class UnknownGapEventTests(unittest.TestCase):
    def test_sold_out_unknown_in_stock_records_the_restock(self):
        rows, changes = run(["sold_out", "unknown", "in_stock"])
        self.assertEqual(pairs(changes), [("sold_out", "in_stock")])
        self.assertEqual(changes[0]["at"], rows[-1]["checked_at"])
        # The drop-alert gate needs the stock row's status_since to equal the event time.
        self.assertEqual(rows[-1]["status_since"], changes[0]["at"])
        self.assertNotIn("status_held", rows[-1])

    def test_two_failed_checks_in_a_row_still_record_the_restock(self):
        rows, changes = run(["sold_out", "unknown", "unknown", "in_stock"])
        self.assertEqual(pairs(changes), [("sold_out", "in_stock")])
        self.assertEqual(rows[1]["status_held"], "sold_out")
        self.assertEqual(rows[2]["status_held"], "sold_out")
        self.assertEqual(rows[2]["status_since"], rows[0]["status_since"])
        self.assertEqual(rows[-1]["status_since"], changes[0]["at"])

    def test_same_event_shape_as_a_direct_flip(self):
        _, gap = run(["sold_out", "unknown", "in_stock"])
        _, direct = run(["sold_out", "in_stock"])
        self.assertEqual(set(gap[0]), set(direct[0]))
        self.assertEqual({k: v for k, v in gap[0].items() if k != "at"}, {k: v for k, v in direct[0].items() if k != "at"})

    def test_in_stock_unknown_in_stock_is_not_an_event(self):
        rows, changes = run(["in_stock", "unknown", "in_stock"])
        self.assertEqual(changes, [])
        self.assertEqual(rows[-1]["status_since"], rows[0]["status_since"])

    def test_many_failed_checks_then_the_same_status_is_not_an_event(self):
        rows, changes = run(["in_stock", "unknown", "unknown", "unknown", "in_stock"])
        self.assertEqual(changes, [])
        self.assertEqual(rows[-1]["status_since"], rows[0]["status_since"])

    def test_in_stock_unknown_sold_out_records_the_sell_out(self):
        _, changes = run(["in_stock", "unknown", "sold_out"])
        self.assertEqual(pairs(changes), [("in_stock", "sold_out")])

    def test_unknown_only_history_never_records_a_change(self):
        # Main's rule for a row with no real read: a first observation is never an event.
        rows, changes = run(["unknown", "unknown", "in_stock"])
        self.assertEqual(changes, [])
        self.assertNotIn("status_held", rows[1])
        self.assertEqual(rows[-1]["status_since"], rows[-1]["checked_at"])
        _, changes = run(["unknown", "sold_out", "in_stock"])
        self.assertEqual(pairs(changes), [("sold_out", "in_stock")])  # real reads after that behave normally

    def test_an_old_unknown_row_without_status_held_keeps_mains_rule(self):
        old = {"status": "unknown", "status_since": T0, "first_seen": T0, "store_id": "atlas"}
        rec = {"status": "in_stock", "checked_at": at(5), "store_id": "atlas", "store": "Atlas", "label": "Weeks",
               "url": "https://example.test/products/weeks"}
        self.assertEqual(checker.note_transition(old, rec, []), [])

    def test_a_long_ago_in_stock_does_not_come_back(self):
        # in_stock, then a recorded sell-out, then a gap, then sold_out again: the held status is the latest real one.
        _, changes = run(["in_stock", "sold_out", "unknown", "sold_out"])
        self.assertEqual(pairs(changes), [("in_stock", "sold_out")])
        # And in_stock -> sold_out -> unknown -> in_stock is one real restock, recorded once.
        _, changes = run(["in_stock", "sold_out", "unknown", "unknown", "in_stock", "unknown", "in_stock"])
        self.assertEqual(pairs(changes), [("in_stock", "sold_out"), ("sold_out", "in_stock")])

    def test_preorder_after_a_gap_is_a_restock_alert(self):
        # SDW-11 (Dec 26, 2026): sold_out -> preorder is a restock for alerts and the site counter.
        _, changes = run(["sold_out", "unknown", "preorder"])
        self.assertEqual(pairs(changes), [("sold_out", "preorder")])
        self.assertTrue(site.is_restock_event(changes[0]))
        self.assertEqual(nis.fresh_in_stock([], changes), changes)

    def test_the_gap_restock_reaches_the_webhook_once(self):
        _, changes = run(["sold_out", "unknown", "in_stock"])
        fresh = nis.fresh_in_stock([], changes)
        self.assertEqual(pairs(fresh), [("sold_out", "in_stock")])
        self.assertEqual(nis.fresh_in_stock(changes, changes), [])  # already in HEAD's copy: not sent again
        self.assertTrue(site.is_restock_event(changes[0]))

    def test_a_row_back_from_gone_is_still_not_announced(self):
        old = {"status": "sold_out", "status_since": T0, "first_seen": T0, "store_id": "atlas"}
        gone = {"status": "unknown", "gone": True, "checked_at": at(2), "store_id": "atlas", "store": "Atlas",
                "label": "Weeks", "url": "https://example.test/products/weeks"}
        self.assertEqual(checker.note_transition(old, gone, []), [])
        self.assertNotIn("status_held", gone)
        self.assertEqual(gone["status_since"], T0)
        flaky = dict(gone, checked_at=at(3))
        flaky.pop("gone")
        self.assertEqual(checker.note_transition(gone, flaky, []), [])
        back = dict(flaky, status="in_stock", checked_at=at(4))
        self.assertEqual(checker.note_transition(flaky, back, []), [])

    def test_unknown_rows_stay_unknown(self):
        rows, _ = run(["sold_out", "unknown", "unknown"])
        self.assertEqual([r["status"] for r in rows], ["sold_out", "unknown", "unknown"])

    def test_link_only_shops_still_never_log(self):
        lo = sorted(checker.link_only_ids())
        if not lo:
            self.skipTest("no link-only shops configured")
        _, changes = run(["sold_out", "unknown", "in_stock"], store_id=lo[0])
        self.assertEqual(changes, [])


if __name__ == "__main__":
    unittest.main()
