"""Scan outcomes must remain independent of feed age and the request window."""
import sys
import time
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import publication_incident as monitor  # noqa: E402


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    monkeypatch.setattr(monitor.http.client, "HTTPSConnection", Mock(side_effect=AssertionError("network")))
    monkeypatch.setattr(time, "sleep", Mock())
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    monkeypatch.setenv("GITHUB_RUN_ID", "100")
    monkeypatch.delenv("FAILED_CHECKER_ID", raising=False)
    for feed in ("STOCK_STATUS", "INK_STATUS"):
        monkeypatch.setenv(feed, "fresh")


def run(number, conclusion="failure", **extra):
    return {"path": ".github/workflows/check-and-deploy.yml", "event": "workflow_dispatch",
            "head_branch": "main", "id": number, "run_attempt": 1, "status": "completed",
            "conclusion": conclusion, **extra}


def history(*rows):
    return {"total_count": len(rows), "workflow_runs": list(rows)}


def jobs(confirm="success"):
    return {"total_count": 1, "jobs": [
        {"name": "publish / deploy", "conclusion": "success", "steps": [
            {"name": "Confirm the live build and measure both feed ages", "conclusion": confirm}]}]}


def test_failure_before_dispatch_grace_and_no_repeat_until_actual_recovery(monkeypatch, tmp_path):
    # Even with the PREVIOUS dispatch received and both feeds fresh, the
    # completion event wins over lagging history. Worker probes pick it up too.
    monkeypatch.setattr(monitor, "dispatch_check", Mock(return_value="received"))
    monkeypatch.setenv("FAILED_CHECKER_ID", "11")
    api = Mock(return_value=history(run(10, "success")))
    monkeypatch.setattr(monitor, "_request", api)
    active, writes = [], []

    def issues(method, suffix, payload=None):
        if method == "GET":
            return active
        writes.append((method, payload))
        item = dict(number=44, user={"type": "Bot", "login": monitor.BOT}, **payload)
        item.setdefault("state", "open")
        active[:] = [item] if item["state"] == "open" else []
        return item

    monkeypatch.setattr(monitor, "github", issues)
    assert monitor.main() == 1
    assert "Checker result — Failed" in active[0]["title"]
    assert "Checker result — Failed" in (tmp_path / "summary").read_text()
    assert len(writes) == 1
    method, path = api.call_args.args
    assert method == "GET" and urlsplit(path).path == "actions/workflows/check-and-deploy.yml/runs"
    assert parse_qs(urlsplit(path).query) == {
        "event": ["workflow_dispatch"], "branch": ["main"], "per_page": ["8"],
        "exclude_pull_requests": ["true"]}

    monkeypatch.delenv("FAILED_CHECKER_ID")
    api.return_value = history(run(11))
    assert monitor.main() == 0
    for state in ("queued", "in_progress"):
        api.return_value = history(run(12, None, status=state), run(11))
        assert monitor.main() == 0
    for skipped in ({"total_count": 1, "jobs": [{"name": "publish", "conclusion": "skipped"}]},
                    jobs("skipped")):
        api.side_effect = [history(run(12, "success"), run(11)), skipped]
        assert monitor.main() == 0
    assert len(writes) == 1 and active
    api.side_effect = [history(run(11), run(13, "success")), jobs()]
    # A delayed completion event cannot override a newer confirmed publication.
    monkeypatch.setenv("FAILED_CHECKER_ID", "11")
    assert monitor.main() == 0
    api.assert_called_with("GET", "actions/runs/13/jobs?filter=latest&per_page=100")
    assert not active and [verb for verb, _ in writes] == ["POST", "PATCH"]
    assert sum(p["body"].count(monitor.OWNER) for _, p in writes) == 1
    assert writes[-1][1]["state"] == "closed"


@pytest.mark.parametrize("conclusion", ["failure", "timed_out", "cancelled", "startup_failure",
                                         "action_required", "stale"])
def test_timer_detects_failed_check_even_if_event_was_missed(monkeypatch, conclusion):
    monkeypatch.setattr(monitor, "_request", Mock(return_value=history(run(11, conclusion))))
    assert monitor.checker_result() == "failed"


@pytest.mark.parametrize("response", [
    history(), history(run(True)), history(run(3, None)), history(run(3, "untrusted")),
    history(run(3, head_branch="other")), history(run(3, event="push")),
    history(run(3, path="unrelated")), history(run(3, None, status="in_progress", run_attempt=2)),
    {"total_count": 2, "workflow_runs": [run(3, "success")]},
])
def test_unknown_history_never_implies_recovery(monkeypatch, response):
    read = Mock(return_value=response)
    monkeypatch.setattr(monitor, "_request", read)
    assert monitor.checker_result() == "unverified"
    assert read.call_count == 2


def test_same_run_can_recover_only_on_confirmed_retry(monkeypatch):
    monkeypatch.setenv("FAILED_CHECKER_ID", "9")
    monkeypatch.setattr(monitor, "_request", Mock(side_effect=[
        monitor.IncidentError("transient"), history(run(9, "success", run_attempt=2)), jobs()]))
    assert monitor.checker_result() == "published"
    time.sleep.assert_called_once_with(10)


@pytest.mark.parametrize("bad_jobs", [{}, {"total_count": 1, "jobs": []}, jobs("failure"),
                                      {"total_count": 1, "jobs": [{"name": "other"}]}])
def test_missing_publication_evidence_is_uncertain(monkeypatch, bad_jobs):
    monkeypatch.setattr(monitor, "_request", Mock(side_effect=[history(run(4, "success")), bad_jobs] * 2))
    assert monitor.checker_result() == "unverified"


def test_untrusted_values_are_never_copied_into_a_report(monkeypatch, capsys):
    monkeypatch.setenv("FAILED_CHECKER_ID", "9/other")
    monkeypatch.setattr(monitor, "dispatch_check", Mock(return_value="received"))
    monkeypatch.setattr(monitor, "github", Mock())
    assert monitor.main() == 1
    monitor.github.assert_not_called()
    assert "9/other" not in capsys.readouterr().out
    with pytest.raises(monitor.IncidentError):
        monitor.reconcile("fresh", "fresh", "123", "received", "bad")
    monitor.github.assert_not_called()
