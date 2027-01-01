"""The alarm only writes to a mock Issues API in these tests."""
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import publication_incident as incident  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(incident.http.client, "HTTPSConnection", Mock(side_effect=AssertionError("network")))
    monkeypatch.setattr(incident, "dispatch_check", Mock(return_value="received"))
    monkeypatch.setattr(incident, "checker_result", Mock(return_value="published"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    monkeypatch.setenv("GITHUB_RUN_ID", "101")
    monkeypatch.setenv("GH_TOKEN", "fixture-token")
    monkeypatch.setenv("STOCK_STATUS", "lag")
    monkeypatch.setenv("INK_STATUS", "fresh")


def issue(**changes):
    return {"number": 42, "user": {"login": "github-actions[bot]", "type": "Bot"},
            "body": incident.MARKER + "\nfixture", "title": "fixture", "state": "open", **changes}


def test_one_alarm_updates_in_place_and_recovers_once(monkeypatch, capsys, tmp_path):
    issues, writes = [], []

    def api(method, suffix, payload=None):
        if method == "GET":
            assert "state=open" in suffix
            return [item for item in issues if item["state"] == "open"]
        writes.append(method)
        if method == "POST":
            assert suffix == ""
            issues.append(issue(number=len(issues) + 1, **payload))
        else:
            assert method == "PATCH" and suffix == "/1"
            issues[0].update(payload)
        return issues[-1]

    monkeypatch.setattr(incident, "github", api)
    assert incident.main() == 1
    assert "Publication lag" in issues[0]["title"]
    assert capsys.readouterr().out.count("::error") == 1
    assert "/issues/1" in (tmp_path / "summary").read_text()
    monkeypatch.setenv("GITHUB_RUN_ID", "102")
    assert incident.main() == 0
    assert writes == ["POST"]
    monkeypatch.setenv("INK_STATUS", "unverified")
    assert incident.main() == 0
    assert "Could not verify" in issues[0]["title"] and "Publication lag" in issues[0]["title"]
    monkeypatch.setenv("STOCK_STATUS", "fresh")
    assert incident.main() == 0
    assert issues[0]["state"] == "open" and "Publication lag" not in issues[0]["title"]
    monkeypatch.setenv("INK_STATUS", "fresh")
    assert incident.main() == 0
    assert issues[0]["state"] == "closed" and issues[0]["state_reason"] == "completed"
    assert "Recovered" in issues[0]["body"] and "actions/runs/102" in issues[0]["body"]
    assert "actions/runs/101" in issues[0]["body"]
    assert "recovered" in (tmp_path / "summary").read_text()
    assert incident.main() == 0
    assert writes == ["POST", "PATCH", "PATCH", "PATCH"]
    assert "::error" not in capsys.readouterr().out
    monkeypatch.setenv("INK_STATUS", "lag")
    assert incident.main() == 1
    assert len(issues) == 2 and "Ink — Publication lag" in issues[1]["title"]


@pytest.mark.parametrize("unrelated", [
    issue(user={"login": "elsewhere", "type": "Bot"}), issue(user={"login": "github-actions[bot]", "type": "User"}),
    issue(body="not ours"), issue(pull_request={}), issue(state="closed"), issue(body=None),
])
def test_never_close_a_human_issue_unrelated_bot_issue_or_pr(monkeypatch, unrelated):
    api = Mock(return_value=[unrelated])
    monkeypatch.setattr(incident, "github", api)
    assert incident.reconcile("fresh", "fresh", "12", "received", "published") == ("healthy", None)
    assert api.call_count == 1 and api.call_args.args[0] == "GET"


def test_pagination_finds_existing_incident(monkeypatch):
    monkeypatch.setattr(incident, "PAGE_SIZE", 2)
    api = Mock(side_effect=[[issue(body="one"), issue(body="two")], [issue()],
                            issue(state="closed", title="SDW publication alarm | Recovered")])
    monkeypatch.setattr(incident, "github", api)
    assert incident.reconcile("fresh", "fresh", "88", "received", "published") == ("recovered", 42)
    assert "page=2" in api.call_args_list[1].args[1]
    assert api.call_args_list[2].args[:2] == ("PATCH", "/42")


@pytest.mark.parametrize("listing", [None, {}, [issue(), issue(number=88)], [issue(number="../1")]])
def test_uncertain_identity_refuses_writes(monkeypatch, listing):
    api = Mock(return_value=listing)
    monkeypatch.setattr(incident, "github", api)
    assert incident.main() == 1
    assert api.call_count == 1 and api.call_args.args[0] == "GET"


@pytest.mark.parametrize("key,value", [("STOCK_STATUS", ""), ("INK_STATUS", "bad\n::warning::"),
                                       ("GITHUB_RUN_ID", "12/other")])
def test_no_issue_operations_on_bad_input(monkeypatch, key, value):
    api = Mock()
    monkeypatch.setattr(incident, "github", api)
    monkeypatch.setenv(key, value)
    assert incident.main() == 1
    api.assert_not_called()


@pytest.mark.parametrize("failure", [403, 302, 503, TimeoutError("sensitive"), b"bad json"])
def test_transport_errors_never_retry_or_disclose_data(monkeypatch, capsys, failure):
    connection = Mock()
    response = connection.getresponse.return_value
    response.status = failure if isinstance(failure, int) else 200
    response.read.side_effect = [failure]
    connect = Mock(return_value=connection)
    monkeypatch.setattr(incident.http.client, "HTTPSConnection", connect)
    assert incident.main() == 1
    connect.assert_called_once_with("api.github.com", timeout=12)
    connection.request.assert_called_once()
    assert connection.request.call_args.args[0] == "GET"
    assert connection.request.call_args.args[1].startswith("/repos/Excelsior88/stationery-drop-watch/issues?")
    connection.close.assert_called_once()
    output = capsys.readouterr().out
    assert "::error" in output and "fixture-token" not in output and "sensitive" not in output


def test_lost_create_response_is_reconciled_on_next_probe(monkeypatch):
    requests = []

    def api(method, suffix, payload=None):
        if method == "GET":
            return requests
        requests.append(issue(**payload))
        raise incident.IncidentError("Response lost")

    monkeypatch.setattr(incident, "github", api)
    assert incident.main() == 1
    assert incident.main() == 0
    assert len(requests) == 1


def test_unconfirmed_close_is_a_reporting_failure(monkeypatch, capsys):
    monkeypatch.setenv("STOCK_STATUS", "fresh")
    monkeypatch.setattr(incident, "github", Mock(side_effect=[[issue()], issue()]))
    assert incident.main() == 1
    assert "did not confirm" in capsys.readouterr().out


def test_http_create_uses_fixed_repo_and_json(monkeypatch):
    connection = Mock()
    response = connection.getresponse.return_value
    response.status = 201
    response.read.return_value = json.dumps(issue()).encode()
    monkeypatch.setattr(incident.http.client, "HTTPSConnection", Mock(return_value=connection))
    assert incident.github("POST", "", {"title": "fixture"}) == issue()
    args, kwargs = connection.request.call_args
    assert args == ("POST", "/repos/Excelsior88/stationery-drop-watch/issues")
    assert kwargs["headers"]["Authorization"] == "Bearer fixture-token"
    assert json.loads(kwargs["body"]) == {"title": "fixture"}


def test_owner_is_mentioned_on_open_only(monkeypatch):
    writes = []
    active = []

    def api(method, suffix, payload=None):
        if method == "GET":
            return active
        writes.append(payload)
        active[:] = [issue(**payload)]
        return active[0]

    monkeypatch.setattr(incident, "github", api)
    for stock, ink, action in [("unverified", "fresh", "opened"), ("unverified", "fresh", "ongoing"),
                               ("lag", "fresh", "updated"), ("fresh", "fresh", "recovered")]:
        assert incident.reconcile(stock, ink, "123", "received", "published") == (action, 42)
    assert len(writes) == 3
    assert writes[0]["body"].splitlines()[2].startswith("@Excelsior88 ")
    assert sum(w["body"].count("@Excelsior88") for w in writes) == 1


def test_removed_marker_never_creates_or_closes_a_second_issue(monkeypatch):
    edited = issue(title="SDW publication alarm | Stock — Publication lag | Ink — Fresh", body="edited")
    api = Mock(return_value=[edited])
    monkeypatch.setattr(incident, "github", api)
    for state in ("lag", "fresh"):
        with pytest.raises(incident.IncidentError, match="marker"):
            incident.reconcile(state, "fresh", "123", "received", "published")
    assert all(c.args[0] == "GET" for c in api.call_args_list)


@pytest.mark.parametrize("refreshed,expected", [
    (("fresh", "fresh"), None),
    (("fresh", "lag"), "Stock — Fresh | Ink — Publication lag"),
    (("unverified", "fresh"), "Stock — Could not verify | Ink — Fresh"),
])
def test_retry_after_failed_create_uses_new_probe(monkeypatch, tmp_path, refreshed, expected):
    import check_publication_lag as probe

    posts = []

    def api(method, suffix, payload=None):
        if method == "GET":
            return []
        assert method == "POST"
        posts.append(payload)
        if len(posts) == 1:
            raise incident.IncidentError("Create failed")
        return issue(**payload)

    monkeypatch.setattr(incident, "github", api)
    assert incident.main() == 1
    assert len(posts) == 1 and "Stock — Publication lag" in posts[0]["title"]

    # Simulate a reporter-only retry in a sparse checkout with neither data file.
    with monkeypatch.context() as retry:
        retry.delenv("GH_TOKEN")
        retry.setattr(probe, "ROOT", tmp_path)
        retry.setattr(probe.time, "sleep", Mock())
        observed = dict(zip(probe.FEEDS.values(), refreshed))
        check = Mock(side_effect=lambda path, now: (observed[path], "fixture"))
        retry.setattr(probe, "probe", check)
        retry.setenv("GITHUB_OUTPUT", str(tmp_path / "retry"))
        assert probe.main(workflow=True) == 0
        assert {args.args[0] for args in check.call_args_list} == set(probe.FEEDS.values())

    for line in (tmp_path / "retry").read_text().splitlines():
        key, value = line.split("=")
        monkeypatch.setenv(key.upper() + "_STATUS", value)
    result = incident.main()
    assert incident.dispatch_check.call_count == 2
    if expected:
        assert result == 1
        assert len(posts) == 2 and expected in posts[-1]["title"]
        assert "@Excelsior88 " in posts[-1]["body"]
    else:
        assert result == 0
        assert len(posts) == 1


def test_incomplete_lookup_stops_before_any_write(monkeypatch):
    api = Mock(return_value=[issue(body="other")] * incident.PAGE_SIZE)
    monkeypatch.setattr(incident, "github", api)
    with pytest.raises(incident.IncidentError, match="incomplete"):
        incident.reconcile("lag", "fresh", "123", "received", "published")
    assert api.call_count == 10
    assert all(c.args[0] == "GET" for c in api.call_args_list)
