"""Exercise the actual reporter with an offline Actions and Issues transport."""
import datetime as dt
import json
from pathlib import Path
import sys
import time
import tomllib
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import publication_incident as monitor  # noqa: E402

SLOT = dt.datetime(2026, 12, 31, 7, 47, tzinfo=dt.timezone.utc)
PATH = ".github/workflows/check-and-deploy.yml"


def row(**extra):
    return {"event": "workflow_dispatch", "head_branch": "main", "path": PATH,
            "created_at": "2026-12-31T07:47:26Z", "id": 1001, **extra}


def history(*rows):
    return {"total_count": len(rows), "workflow_runs": list(rows)}


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    monkeypatch.setenv("GH_TOKEN", "test-only")
    monkeypatch.setenv("GITHUB_RUN_ID", "779")
    monkeypatch.setenv("STOCK_STATUS", "fresh")
    monkeypatch.setenv("INK_STATUS", "fresh")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    monkeypatch.setattr(monitor.http.client, "HTTPSConnection", Mock(side_effect=AssertionError("network")))
    monkeypatch.setattr(time, "sleep", Mock())
    monkeypatch.setattr(monitor, "checker_result", Mock(return_value="published"))


@pytest.mark.parametrize("instant,expected", [
    ("2026-12-31T07:21:59Z", "2026-12-31T06:47:00Z"),
    ("2026-12-31T07:22:00Z", "2026-12-31T07:17:00Z"),
    ("2026-12-31T07:51:59Z", "2026-12-31T07:17:00Z"),
    ("2026-12-31T07:52:00Z", "2026-12-31T07:47:00Z"),
    ("2027-01-01T00:07:00Z", "2026-12-31T23:47:00Z"),
    ("2026-11-01T01:22:00-04:00", "2026-11-01T05:17:00Z"),
    ("2026-11-01T01:22:00-05:00", "2026-11-01T06:17:00Z"),
])
def test_latest_due_slot_in_utc(instant, expected):
    assert monitor.due_slot(dt.datetime.fromisoformat(instant)) == dt.datetime.fromisoformat(expected)


def test_contract_matches_both_workers():
    def cron(directory):
        cfg = tomllib.loads((ROOT / 'infra' / directory / 'wrangler.toml').read_text())
        minutes, *rest = cfg['triggers']['crons'][0].split()
        assert rest == ['*'] * 4
        return {int(m) for m in minutes.split(',')}
    ticks = cron('publication-alarm-trigger')
    for minute in cron('checker-trigger'):
        start = SLOT.replace(minute=minute)
        deadline = start + monitor.DISPATCH_GRACE
        assert deadline.minute in ticks and monitor.due_slot(deadline) == start


def transport(monkeypatch, *values):
    connections = []
    for value in values:
        conn = Mock()
        response = conn.getresponse.return_value
        response.status = value if isinstance(value, int) else 200
        if isinstance(value, Exception):
            response.read.side_effect = value
        else:
            response.read.return_value = value if isinstance(value, bytes) else json.dumps(value).encode()
        connections.append(conn)
    client = Mock(side_effect=connections)
    monkeypatch.setattr(monitor.http.client, "HTTPSConnection", client)
    return client, connections


def test_read_only_scoped_query_and_queued_run(monkeypatch):
    client, (conn,) = transport(monkeypatch, history(row(status="queued", run_started_at=None)))
    assert monitor.dispatch_check(SLOT) == "received"
    client.assert_called_once_with("api.github.com", timeout=12)
    args, kwargs = conn.request.call_args
    method, path = args
    assert method == "GET" and kwargs.get("body") is None
    assert urlsplit(path).path == "/repos/Excelsior88/stationery-drop-watch/actions/workflows/check-and-deploy.yml/runs"
    assert parse_qs(urlsplit(path).query) == {
        "event": ["workflow_dispatch"], "branch": ["main"], "per_page": ["100"],
        "created": ["2026-12-31T07:47:00Z..2026-12-31T07:52:00Z"], "exclude_pull_requests": ["true"]}
    assert kwargs['headers']['Authorization'] == 'Bearer test-only'
    assert 0 < conn.getresponse.return_value.read.call_args.args[0] <= 8*1024*1024 + 1
    conn.close.assert_called_once()


@pytest.mark.parametrize('extra', [
    {'status':'completed','conclusion':'failure'}, {'status':'in_progress'},
    {'status':'completed','conclusion':'cancelled'}, {'created_at':'2026-12-31T07:47:00Z'},
    {'created_at':'2026-12-31T07:52:00Z'},
])
def test_created_is_evidence_of_a_request_not_completion(monkeypatch, extra):
    transport(monkeypatch, history(row(**extra)))
    assert monitor.dispatch_check(SLOT) == "received"


@pytest.mark.parametrize('runs', [
    history(), history(row(event='push')), history(row(head_branch='draft')),
    history(row(path='.github/workflows/publication-lag.yml')),
    history(row(created_at='2026-12-31T07:46:59Z')),
    history(row(created_at='2026-12-31T07:52:01Z')),
    history(row(created_at='2026-12-31T07:17:26Z', run_attempt=2, run_started_at='2026-12-31T07:47:26Z')),
])
def test_no_unrelated_run_can_fill_a_missed_slot(monkeypatch, runs):
    client, _ = transport(monkeypatch, runs, runs)
    assert monitor.dispatch_check(SLOT) == 'missing'
    assert client.call_count == 2
    time.sleep.assert_called_once_with(10)


@pytest.mark.parametrize('fault', [
    302, 403, 429, 502, TimeoutError('test-only'), b'not json', None, [], {},
    {'total_count': 1, 'workflow_runs': []}, {'total_count': False, 'workflow_runs': []},
    history(None), history(row(id=False)), history(row(created_at='2026-12-31T07:48:00')),
    history(row(created_at='\n::error::untrusted')), history({'other': 'unexpected'}),
])
def test_uncertain_history_is_neither_missing_nor_healthy(monkeypatch, fault):
    client, _ = transport(monkeypatch, fault, fault)
    assert monitor.dispatch_check(SLOT) == 'unverified'
    assert client.call_count == 2


def test_delayed_visibility_rechecks_same_slot(monkeypatch):
    _, (first, second) = transport(monkeypatch, history(), history(row()))
    assert monitor.dispatch_check(SLOT) == 'received'
    assert first.request.call_args == second.request.call_args


def test_issue_stays_open_through_independent_failures_and_closes_once(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(monitor, 'due_slot', lambda now: SLOT, raising=False)
    opens, writes = [], []

    def issues(method, suffix, payload=None):
        if method == 'GET':
            return opens
        writes.append((method, payload))
        result = dict(number=12, user={'type':'Bot', 'login':'github-actions[bot]'}, **payload)
        result.setdefault('state', 'open')
        opens[:] = [result] if result['state'] == 'open' else []
        return result

    monkeypatch.setattr(monitor, 'github', issues)
    # A successful rebuild keeping both feeds fresh cannot conceal a missed request.
    transport(monkeypatch, history(), history())
    assert monitor.main() == 1
    assert 'No on-time request' in opens[0]['title']
    assert '07:47' in (tmp_path / 'summary').read_text()
    transport(monkeypatch, history(), history())
    assert monitor.main() == 0 and len(writes) == 1
    transport(monkeypatch, b'::error::untrusted', TimeoutError('test-only'))
    assert monitor.main() == 0
    assert 'Could not verify' in opens[0]['title']
    monkeypatch.setenv('INK_STATUS', 'lag')
    transport(monkeypatch, history(row()))
    assert monitor.main() == 0 and 'Publication lag' in opens[0]['title']
    monkeypatch.setenv('INK_STATUS', 'fresh')
    transport(monkeypatch, history(row()))
    assert monitor.main() == 0 and not opens
    assert [w[0] for w in writes] == ['POST', 'PATCH', 'PATCH', 'PATCH']
    assert sum(p['body'].count('@Excelsior88') for _, p in writes) == 1
    assert writes[-1][1]['state'] == 'closed'
    output = capsys.readouterr().out + str(writes) + (tmp_path / 'summary').read_text()
    assert 'test-only' not in output and 'untrusted' not in output


def test_lost_or_oversized_history_never_silently_closes_incident(monkeypatch):
    monkeypatch.setattr(monitor, "MAX_BYTES", 1024)
    transport(monkeypatch, b"x" * 1025, 403)
    issues = Mock(return_value=[{"user": {"login": "github-actions[bot]", "type": "Bot"},
                                 "number": 4, "body": monitor.MARKER, "state": "open",
                                 "title": "SDW publication alarm | Stock — Fresh | Ink — Fresh"
                                          " | Checker request — Could not verify | Checker result — Confirmed"}])
    monkeypatch.setattr(monitor, "github", issues)
    assert monitor.main() == 0
    assert issues.call_count == 1 and issues.call_args.args[0] == "GET"


def test_unverified_dispatch_alone_opens_incident(monkeypatch):
    transport(monkeypatch, 403, 403)
    writes = []

    def api(method, suffix, payload=None):
        if method == 'GET':
            return []
        writes.append(payload)
        return dict(number=7, state='open', user={'login': 'github-actions[bot]', 'type': 'Bot'}, **payload)

    monkeypatch.setattr(monitor, 'github', api)
    assert monitor.main() == 1
    assert len(writes) == 1 and 'Checker request — Could not verify' in writes[0]['title']
    assert 'No on-time request' not in writes[0]['title']
    assert '@Excelsior88' in writes[0]['body']
