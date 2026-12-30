"""Reuse only observation timestamps when a timestamp-only run was not committed."""
from require_fresh_pages_artifact import DeployRefused, _parse_time, fetch_live_json


def align_times(public, path, *, fetch=None):
    """Update the in-memory input only if the entire public projection agrees.

    The builder supplies the public rows before rewriting display text.
    An upstream observation can supply a time, never a listing, status, price,
    title, transition, or other public field. The independent deploy guard
    still refuses a stale build if anything changed or cannot be verified.
    """
    live = (fetch or fetch_live_json)(path)
    if not isinstance(live, dict) or not isinstance(live.get("products"), list):
        raise DeployRefused("missing live observation rows")
    end = _parse_time(live.get("run_finished"), "live finish")
    if end <= _parse_time(public.get("run_finished"), "committed finish"):
        return False
    start = _parse_time(live.get("run_started"), "live start")
    if start > end:
        raise DeployRefused("reversed live observation window")

    def stable(doc, skip):
        return {k: v for k, v in doc.items() if k not in skip}

    metadata = {"run_started", "run_finished", "products"}
    local_rows, remote_rows = public["products"], live["products"]
    if (not local_rows or len(local_rows) != len(remote_rows)
            or stable(public, metadata) != stable(live, metadata)):
        return False

    for local, remote in zip(local_rows, remote_rows):
        if not isinstance(remote, dict) or stable(local, {"checked_at"}) != stable(remote, {"checked_at"}):
            return False
        if local.get("checked_at") == remote.get("checked_at"):
            continue
        before = _parse_time(local.get("checked_at"), "committed listing")
        after = _parse_time(remote.get("checked_at"), "live listing")
        if not before <= after <= end:
            return False
    for local, remote in zip(local_rows, remote_rows):
        if local.get("checked_at") != remote.get("checked_at"):
            local["checked_at"] = remote["checked_at"]
    public.update(run_started=live["run_started"], run_finished=live["run_finished"])
    return True
