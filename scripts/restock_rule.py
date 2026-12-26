"""Shared restock rule for alerts and the site restock counter.

Owner decision (Dec 26, 2026, SDW-11): a restock is a listing becoming buyable
from a non-buyable state. sold_out -> preorder and coming_soon -> preorder count
the same as flips to in_stock. in_stock <-> preorder do not (already buyable).
coming_soon -> sold_out is never a restock.

Import this module from both the checker/alert pipeline and scripts/build_site.py
so the two can never drift.
"""

BUYABLE = ("in_stock", "preorder")
NOT_BUYABLE = ("sold_out", "coming_soon")  # coming_soon = preview page, no preorder yet


def is_restock_event(change):
    """True when a status change is a restock for alerts and the site counter."""
    return change.get("to") in BUYABLE and change.get("from") in NOT_BUYABLE
