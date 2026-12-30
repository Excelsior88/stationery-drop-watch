"""Offline checks for the public feed alarm. No shop, Pages or GitHub requests."""
import datetime as dt
import json
import sys
from pathlib import Path
from unittest.mock import Mock, call

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_publication_lag as alarm  # noqa: E402

NOW = dt.datetime(2026, 12, 30, 6, 55, tzinfo=dt.timezone.utc)
STOCK = "/data/stock.json"
INK = "/data/inks/stock.json"


def feed(end, **changes):
    data = {"run_started": (end - dt.timedelta(minutes=10)).isoformat(),
            "run_finished": end.isoformat(), "products": [{"id": "fixture"}]}
    return json.dumps({**data, **changes}).encode()


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(alarm, "ROOT", tmp_path)
    monkeypatch.setattr(alarm.http.client, "HTTPSConnection", Mock(side_effect=AssertionError("network")))
    monkeypatch.setattr(alarm.time, "sleep", Mock())
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))


def test_december_incident_with_newer_repository_snapshot(monkeypatch, tmp_path):
    local = tmp_path / "data/stock.json"
    local.parent.mkdir()
    local.write_bytes(feed(NOW.replace(minute=37, second=42)))
    monkeypatch.setattr(alarm, "fetch", lambda path: feed(NOW.replace(hour=3, minute=12, second=43)))
    ok, message = alarm.probe(STOCK, NOW)
    assert not ok and "222 min old" in message and "204 min ahead" in message


@pytest.mark.parametrize("seconds,ok", [(4499, True), (4500, False), (4501, False),
                                         (-300, True), (-301, False)])
def test_age_and_clock_skew_edges(monkeypatch, seconds, ok):
    monkeypatch.setattr(alarm, "fetch", lambda path: feed(NOW - dt.timedelta(seconds=seconds)))
    assert alarm.probe(INK, NOW)[0] is ok


def test_utc_and_offset_dates_are_equivalent():
    raw = feed(NOW, run_started="2026-12-30T01:45:00-05:00", run_finished="2026-12-30T06:55:00Z")
    assert alarm.finished(raw, NOW) == NOW


@pytest.mark.parametrize("raw", [b"bad json", b"[]", b"{}", feed(NOW, products=[]),
                                 feed(NOW, run_finished=None), feed(NOW, run_started="bogus"),
                                 feed(NOW, run_finished="2026-12-30T06:55:00"),
                                 feed(NOW, run_started="2026-12-30T06:56:00Z")])
def test_unusable_feed_is_never_healthy(raw):
    with pytest.raises(alarm.ProbeError):
        alarm.finished(raw, NOW)


@pytest.mark.parametrize("stale", [STOCK, INK])
def test_each_stale_feed_fails_independently_even_without_a_new_commit(
        monkeypatch, tmp_path, capsys, stale):
    now = dt.datetime.now(dt.timezone.utc)
    old = feed(now - dt.timedelta(hours=2))
    snapshot = tmp_path / stale.lstrip("/")
    snapshot.parent.mkdir(parents=True)
    snapshot.write_bytes(old)
    fetch = Mock(side_effect=lambda path: old if path == stale else feed(now))
    monkeypatch.setattr(alarm, "fetch", fetch)
    assert alarm.main() == 1
    assert fetch.call_args_list == [call(STOCK), call(INK), call(stale)]
    assert capsys.readouterr().out.count("::error") == 1
    report = (tmp_path / "summary").read_text()
    assert "No newer snapshot" in report and "Direct Upload" in report
    assert report.count("**ALARM**") == report.count("**OK**") == 1


def test_transient_failure_recovers_and_old_commits_do_not_trip_alarm(monkeypatch, tmp_path, capsys):
    now = dt.datetime.now(dt.timezone.utc)
    (tmp_path / "data").mkdir()
    (tmp_path / "data/stock.json").write_bytes(feed(now - dt.timedelta(days=7)))
    fetch = Mock(side_effect=[alarm.ProbeError("timeout"), feed(now), feed(now)])
    monkeypatch.setattr(alarm, "fetch", fetch)
    assert alarm.main() == 0
    assert fetch.call_args_list == [call(STOCK), call(INK), call(STOCK)]
    assert "::error" not in capsys.readouterr().out
    assert (tmp_path / "summary").read_text().count("**OK**") == 2


def test_bad_responses_cannot_write_actions_commands(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(alarm, "fetch", lambda path: feed(NOW, run_finished="\n::notice::payload"))
    assert alarm.main() == 1
    output = capsys.readouterr().out
    assert output.count("::error") == 2
    assert "payload" not in output + (tmp_path / "summary").read_text()


@pytest.mark.parametrize("status,raw", [(302, b""), (503, b""), (200, b"x" * 33), (200, TimeoutError())])
def test_requests_are_bounded_and_never_follow_redirects(monkeypatch, status, raw):
    monkeypatch.setattr(alarm, "MAX_BYTES", 32)
    connection = Mock()
    response = connection.getresponse.return_value
    response.status = status
    response.read.side_effect = [raw]
    connect = Mock(return_value=connection)
    monkeypatch.setattr(alarm.http.client, "HTTPSConnection", connect)
    with pytest.raises(alarm.ProbeError):
        alarm.fetch(STOCK)
    connect.assert_called_once_with("stationerydropwatch.com", timeout=12)
    args, kwargs = connection.request.call_args
    assert args == ("GET", STOCK)
    assert kwargs["headers"]["Cache-Control"] == "no-cache"
    assert "Authorization" not in kwargs["headers"]
    if status == 200:
        response.read.assert_called_once_with(33)
    connection.close.assert_called_once()


def test_alarm_has_its_own_read_only_triggers_and_no_publish_queue():
    workflows = ROOT / ".github/workflows"
    source = (workflows / "publication-lag.yml").read_text()
    config = yaml.load(source, Loader=yaml.BaseLoader)
    checker = yaml.safe_load((workflows / "check-and-deploy.yml").read_text())
    assert config["on"] == {
        "workflow_run": {"workflows": [checker["name"]], "types": ["requested"], "branches": ["main"]},
        "schedule": [{"cron": "7,37 * * * *"}],
    }
    assert config["permissions"] == {"contents": "read"}
    job, = config["jobs"].values()
    assert "permissions" not in job
    assert "concurrency" not in config and "concurrency" not in job
    assert "secrets." not in source and "continue-on-error" not in source
    assert job["if"] == "github.event_name == 'schedule' || github.event.workflow_run.event == 'workflow_dispatch'"
    checkout, check = job["steps"]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["persist-credentials"] == "false"
    assert "ref" not in checkout["with"]
    assert set(checkout["with"]["sparse-checkout"].splitlines()) == {
        "/scripts/check_publication_lag.py", STOCK, INK}
    assert check["run"] == "python3 -I scripts/check_publication_lag.py"
