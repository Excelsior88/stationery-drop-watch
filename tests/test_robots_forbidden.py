"""Exercise denied robots reads offline, including the shared stock and ink pass."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import Mock

import pytest
import requests
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import checker
import ink_tracker
import shop_scan
import stock_checkpoint as cp


BASE = "https://paper.example"
URL = BASE + "/products/pad"
ROBOTS = BASE + "/robots.txt"
ALLOW = "User-agent: *\nAllow: /\n"
DENY = "User-agent: *\nAllow: /\nUser-agent: StationeryDropWatch\nDisallow: /products/\n"


def response(code, body="", **headers):
    r = requests.Response()
    r.status_code = code
    r._content = body.encode()
    r.headers.update(headers)
    return r


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.setenv("SDW_ROBOTS_CACHE", str(tmp_path / "cache.json"))
    monkeypatch.delenv("SDW_SHOP_RESULTS", raising=False)
    monkeypatch.setattr(checker, "ROBOTS_PAUSED", {})
    monkeypatch.setattr(checker, "ROBOTS_HITS", {})
    monkeypatch.setattr(checker, "DELAY", 0)
    session = Mock(headers={})
    monkeypatch.setattr(checker, "GuardedSession", lambda: session)
    monkeypatch.setattr(checker, "curl_fetch", Mock(side_effect=AssertionError("unexpected fallback")))
    session.get.return_value = response(403, "Forbidden")
    return session.get


def test_plain_denial_stops_both_feeds_and_keeps_alert_history(offline, tmp_path, monkeypatch):
    shop = dict(id="paper", name="Paper", platform="shopify", url=BASE,
                products=[dict(label="Pad", type="Notebook", url=URL)])
    ink = dict(ink_id="blue", ink="Blue", brand="Test", url=BASE + "/products/blue", hidden=False)
    monkeypatch.setattr(ink_tracker, "plan", lambda: ({}, {"paper": shop}, {"paper": [ink]}, {}, set()))
    stage = tmp_path / "ink.json"
    rows, hosts = shop_scan.collect({"stores": [shop]}, checker.now(), stage)
    host = hosts["paper"]
    assert host.robots_source == "paused" and not host.allowed(URL)
    assert checker.ROBOTS_PAUSED == {BASE: "HTTP 403"}
    assert checker.load_robots_cache() == {BASE: {"access_denied": True}}
    assert checker.cached_robots_policy(BASE) is None
    with pytest.raises(PermissionError, match="HTTP 403"):
        host.get(URL + ".js")
    for row in rows + json.loads(stage.read_text())["rows"]:
        assert row["robots_paused"] and row["status"] == "unknown"
        prior = dict(row, status="sold_out", checked_at="2026-12-20T12:00:00+00:00",
                     status_since="2026-12-18T12:00:00+00:00")
        prior.pop("robots_paused")
        changes = []
        checker.note_transition(prior, row, changes, link_only=set())
        assert not changes and row["status_held"] == "sold_out"
        assert row["last_successful_at"] == prior["checked_at"]
        same = dict(prior, checked_at=checker.now())
        checker.note_transition(row, same, changes, link_only=set())
        assert not changes and same["status_since"] == prior["status_since"]
        fresh = dict(same, status="in_stock")
        checker.note_transition(row, fresh, changes, link_only=set())
        checker.note_transition(fresh, dict(fresh), changes, link_only=set())
        assert len(changes) == 1 and changes[0]["from"] == "sold_out"
    assert len(rows) == len(json.loads(stage.read_text())["rows"]) == 1
    offline.assert_called_once_with(ROBOTS, timeout=checker.TIMEOUT)
    checker.curl_fetch.assert_not_called()


@pytest.mark.parametrize("previous,body", [(200, ALLOW), (200, DENY), (404, ""), (410, "")])
def test_deny_preserves_policy_but_suspends_cache_until_recovery(offline, previous, body):
    checker.remember_robots_policy(BASE, previous, body)
    prior = checker.load_robots_cache()[BASE]
    offline.side_effect = [response(403), response(403), response(503), response(200, DENY),
                           response(429), response(200, ALLOW)]
    for _ in range(3):
        h = checker.Host(BASE)
        assert h.robots_paused and not h.allowed(URL)
        assert checker.load_robots_cache()[BASE] == dict(prior, access_denied=True)
        assert checker.cached_robots_policy(BASE) is None
    live = checker.Host(BASE)
    assert live.robots_source == "live" and not live.allowed(URL)
    assert checker.cached_robots_policy(BASE)["body"] == DENY
    cached = checker.Host(BASE)
    assert cached.robots_source == "cache" and not cached.allowed(URL)
    assert checker.Host(BASE).allowed(URL)
    assert [call.args[0] for call in offline.call_args_list] == [ROBOTS] * 6


@pytest.mark.parametrize("failure", [response(503), response(429), requests.Timeout()])
@pytest.mark.parametrize("code", [401, 403])
def test_legacy_denial_never_grants_permission_on_a_transient_failure(offline, failure, code):
    legacy = {BASE: dict(fetched_at=checker.now(), status=code, body="")}
    checker.robots_cache_path().write_text(json.dumps(legacy))
    offline.side_effect = [failure, response(200, ALLOW)]
    assert checker.Host(BASE).robots_paused
    assert checker.Host(BASE).allowed(URL)


@pytest.mark.parametrize("second", [None, requests.Timeout(), response(503), response(404),
                                     response(200, "<html/>", **{"Content-Type": "text/html"})])
def test_unresolved_challenge_never_uses_cached_allow(offline, monkeypatch, second):
    checker.remember_robots_policy(BASE, 200, ALLOW)
    offline.return_value = response(403, **{"cf-mitigated": "challenge"})
    monkeypatch.setattr(checker, "CURL_BIN", "mock" if second is not None else None)
    fallback = Mock(side_effect=[second])
    monkeypatch.setattr(checker, "curl_fetch", fallback)
    h = checker.Host(BASE)
    assert h.robots_paused and not h.allowed(URL)
    assert h.robots_pause_reason == "HTTP 403"
    assert fallback.call_count == int(second is not None)
    offline.assert_called_once_with(ROBOTS, timeout=checker.TIMEOUT)


def test_cache_write_failure_cannot_turn_a_denial_into_permission(offline, monkeypatch):
    monkeypatch.setattr(checker, "remember_robots_policy", Mock(side_effect=OSError()))
    h = checker.Host(BASE)
    assert h.robots_paused and not h.allowed(URL)
    offline.assert_called_once_with(ROBOTS, timeout=checker.TIMEOUT)


def test_denial_on_second_robots_response_also_overrides_cache(offline, monkeypatch):
    checker.remember_robots_policy(BASE, 200, ALLOW)
    offline.return_value = response(503, **{"cf-mitigated": "challenge"})
    monkeypatch.setattr(checker, "CURL_BIN", "mock")
    monkeypatch.setattr(checker, "curl_fetch", Mock(return_value=response(403)))
    h = checker.Host(BASE)
    assert h.robots_paused and not h.allowed(URL)
    assert checker.cached_robots_policy(BASE) is None


@pytest.mark.parametrize("second", [requests.Timeout(), response(503), response(200, "<html>login")])
def test_unresolved_challenge_survives_transient_fallback(offline, monkeypatch, second):
    checker.remember_robots_policy(BASE, 200, ALLOW)
    monkeypatch.setattr(checker, "CURL_BIN", "mock")
    fallback = Mock(side_effect=[second])
    monkeypatch.setattr(checker, "curl_fetch", fallback)
    offline.side_effect = [response(503, **{"cf-mitigated": "challenge"}), response(503)]
    assert checker.Host(BASE).robots_paused
    assert checker.load_robots_cache()[BASE]["access_denied"]
    assert checker.Host(BASE).robots_paused
    assert [call.args[0] for call in offline.call_args_list] == [ROBOTS, ROBOTS]
    fallback.assert_called_once()


def test_pause_does_not_clear_a_block_or_recheck_a_dead_link(offline, tmp_path):
    store = dict(id="paper", name="Paper", url=BASE, platform="shopify",
                 products=[dict(label="Pad", type="Notebook", url=URL)])
    record = tmp_path / "blocks.json"
    blocked = dict(store_id="paper", url=URL, error=checker.ROBOTS_DISALLOWED)
    checker.write_robots_blocks([store], [blocked], checker.now(), path=record)
    before = record.read_bytes()
    rows = checker.check_shopify_store(store)
    checker.write_robots_blocks([store], rows, checker.now(), path=record)
    assert record.read_bytes() == before
    old = {"listings": {URL: {"status": "gone", "last_seen_gone": "before"}}, "events": []}
    lookup = Mock()
    for confirmed in (False, True):
        rows[0].update(gone=confirmed, gone_confirmed=confirmed)
        result = checker.update_dead_links(old, rows, [store], checker.now(), catalog_for=lookup)
        assert result["listings"] == old["listings"] and result["events"] == []
    lookup.assert_not_called()
    offline.assert_called_once_with(ROBOTS, timeout=checker.TIMEOUT)


@pytest.mark.parametrize("code", [401, 403])
@pytest.mark.parametrize("recovery", [200, 404, 410])
def test_only_new_policy_or_explicit_absence_lifts_denial(offline, code, recovery):
    checker.remember_robots_policy(BASE, 200, ALLOW)
    for failure in [response(code), response(204), response(400), response(429),
                    response(200, "<html>login</html>"), response(200, **{"cf-mitigated": "challenge"}),
                    response(503), requests.Timeout()]:
        offline.side_effect = [failure]
        assert checker.Host(BASE).robots_paused
        assert checker.cached_robots_policy(BASE) is None
    offline.side_effect = [response(recovery, ALLOW)]
    assert checker.Host(BASE).allowed(URL)
    assert checker.cached_robots_policy(BASE)["status"] == recovery
    assert all(call.args[0] == ROBOTS for call in offline.call_args_list)


@pytest.mark.parametrize("first", [
    response(204), response(451), response(200, "Check your browser"),
    response(200, "login", **{"Content-Type": "text/html; charset=utf-8"}),
    response(200, "<script>verify()</script>"),
    response(200, "User-agent: *\n<html>Check your browser</html>"),
    response(200, "User-agent: *\nCrawl-delay: 90"),
])
def test_every_pause_suspends_an_existing_allow(offline, first):
    checker.remember_robots_policy(BASE, 200, ALLOW)
    offline.side_effect = [first, response(503), response(410)]
    assert checker.Host(BASE).robots_paused
    assert checker.load_robots_cache()[BASE]["access_denied"] is True
    assert checker.Host(BASE).robots_paused
    assert checker.Host(BASE).allowed(URL)
    assert [call.args[0] for call in offline.call_args_list] == [ROBOTS] * 3


@pytest.mark.parametrize("body", ["", "# comment only", "Sitemap: https://paper.example/map.xml", ALLOW])
def test_valid_robots_200_clears_held_pause(offline, body):
    offline.side_effect = [response(400), response(200, body), response(503)]
    assert checker.Host(BASE).robots_paused
    assert checker.Host(BASE).allowed(URL)
    assert checker.Host(BASE).robots_source == "cache"


def test_legacy_html_cache_cannot_grant_access(offline):
    legacy = {BASE: dict(fetched_at=checker.now(), status=200, body="<html>Check your browser</html>")}
    checker.robots_cache_path().write_text(json.dumps(legacy))
    offline.side_effect = [response(503), response(200, DENY)]
    assert checker.Host(BASE).robots_paused
    assert checker.load_robots_cache()[BASE]["access_denied"]
    live = checker.Host(BASE)
    assert not live.robots_paused and not live.allowed(URL)


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
STEPS = {s["id"]: s for s in WORKFLOW["jobs"]["check"]["steps"] if "id" in s}
OTHER = "https://other.example"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch, offline):
    """Real foreground checkout and separate scanner, with a file-only origin."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    scripts = Path("scripts")
    scripts.mkdir()
    for name in ("checkpoint_commit.sh", "require_tested_code.py", "stock_checkpoint.py"):
        (scripts / name).symlink_to(ROOT / "scripts" / name)
    checker.remember_robots_policy(BASE, 200, ALLOW, cp.ROBOTS)
    checker.remember_robots_policy(OTHER, 200, ALLOW, cp.ROBOTS)
    for path in (cp.STOCK, cp.HISTORY, cp.PENDING):
        cp.write(path, {})
    git("init", "-b", "main")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.invalid")
    git("add", "data")
    git("commit", "-m", "input with cached allows")
    git("init", "--bare", "remote.git")
    git("remote", "add", "origin", str(tmp_path / "remote.git"))
    git("push", "origin", "HEAD:main")
    monkeypatch.setenv("TESTED_SHA", git("rev-parse", "HEAD"))
    scan = tmp_path / "stock-scan"
    shutil.copytree("data", scan / "data")
    monkeypatch.setenv("SDW_ROBOTS_CACHE", str(scan / cp.ROBOTS))
    return scan


def run_hold():
    step = STEPS["robotskeep"]
    assert "env" not in step and "continue-on-error" not in step
    for guard in ("!cancelled()", "github.event_name == 'workflow_dispatch'",
                  "inputs.test_ping != true", "steps.sync.outputs.skip_publish != 'true'",
                  "steps.scan.outcome == 'success'", "steps.commit.outcome == 'skipped'",
                  "steps.stockkeep.outcome == 'skipped'"):
        assert guard in step["if"]
    assert step["run"] == "bash scripts/checkpoint_commit.sh robots"
    subprocess.run(["bash", "-ec", step["run"]], check=True)


PAUSES = [
    pytest.param(response(403), id="403"),
    pytest.param(response(400), id="400"),
    pytest.param(response(200, "<html>Check your browser</html>"), id="html-200"),
    pytest.param(response(200, **{"cf-mitigated": "challenge"}), id="challenge-200"),
]


@pytest.mark.parametrize("first", PAUSES)
@pytest.mark.parametrize("failure", [response(503), requests.Timeout(), requests.ConnectionError()],
                         ids=["503", "timeout", "connection"])
def test_held_pause_survives_a_fresh_checkout_and_transient_error(
        checkout, offline, monkeypatch, first, failure):
    scan = checkout
    original = cp.read(cp.ROBOTS)
    offline.return_value = first
    assert checker.Host(BASE).robots_paused
    assert checker.load_robots_cache()[BASE] == dict(original[BASE], access_denied=True)
    checker.remember_robots_policy(OTHER, 200, DENY)
    cp.write(scan / cp.STOCK, {"products": [{"status": "unknown"}] * 100})
    cp.write(scan / cp.HISTORY, [{"unpublished": True}])
    (scan / "exit").write_text("0")
    cp.finish(scan)
    cp.write(cp.PENDING, {"events": ["unpublished"]})
    git("add", str(cp.PENDING))
    assert cp.guard.decide(*cp.guard.counts(cp.STOCK), 0, 0)[0]
    run_hold()
    held = git("rev-parse", "origin/main")
    assert git("diff", "--name-only", "HEAD~", held) == str(cp.ROBOTS)
    assert git("diff", "--cached", "--name-only") == str(cp.PENDING)
    run_hold()
    assert git("rev-parse", "origin/main") == held

    git("clone", "-b", "main", "remote.git", "next")
    new_cache = Path("next") / cp.ROBOTS
    monkeypatch.setenv("SDW_ROBOTS_CACHE", str(new_cache))
    checker.ROBOTS_PAUSED.clear()
    saved = cp.read(new_cache)
    assert saved[BASE] == dict(original[BASE], access_denied=True)
    assert saved[OTHER] == original[OTHER]
    offline.side_effect = [failure]
    paused = checker.Host(BASE)
    assert paused.robots_paused
    with pytest.raises(PermissionError):
        paused.get(URL)
    assert [call.args[0] for call in offline.call_args_list] == [ROBOTS, ROBOTS]
    assert cp.read(new_cache) == saved
    checker.curl_fetch.assert_not_called()

    # Even if publication is still held, a new real policy lifts the denial.
    monkeypatch.setenv("SDW_ROBOTS_CACHE", str(scan / cp.ROBOTS))
    offline.side_effect = [response(200, DENY)]
    live = checker.Host(BASE)
    assert not live.robots_paused and not live.allowed(URL)
    run_hold()
    assert git("diff", "--name-only", held, "origin/main") == str(cp.ROBOTS)
    restored = json.loads(git("show", f"origin/main:{cp.ROBOTS}"))
    assert not checker.robots_denied(restored[BASE])
    assert restored[BASE]["body"] == DENY and restored[OTHER] == original[OTHER]


@pytest.mark.parametrize("first", PAUSES)
@pytest.mark.parametrize("denial_at", ["save", "receipt", "after"])
def test_checkpoint_saves_denials_as_the_scan_progresses(checkout, offline, denial_at, first):
    offline.return_value = first
    for path in (cp.STOCK, cp.HISTORY, cp.PENDING):
        cp.write(path, {"checkpoint": True})
    for phase in ("save", "receipt", "after"):
        if phase == denial_at:
            assert checker.Host(BASE).robots_paused
        if phase == "after":
            run_hold()
        else:
            subprocess.run(["bash", "scripts/checkpoint_commit.sh", phase], check=True)
        saved = json.loads(git("show", f"origin/main:{cp.ROBOTS}"))
        assert checker.robots_denied(saved[BASE]) == bool(offline.call_count)
    checker.robots_cache_path().write_text(git("show", f"origin/main:{cp.ROBOTS}"))
    offline.return_value = response(503)
    assert checker.Host(BASE).robots_paused
    assert [c.args[0] for c in offline.call_args_list] == [ROBOTS, ROBOTS]


def test_cache_only_commit_refuses_a_newer_remote(checkout, offline):
    assert checker.Host(BASE).robots_paused
    git("clone", "-b", "main", "remote.git", "other")
    git("-C", "other", "config", "user.name", "other")
    git("-C", "other", "config", "user.email", "test@example.invalid")
    cp.write(Path("other") / cp.ROBOTS, {"newer": {}})
    git("-C", "other", "commit", "-am", "newer observations")
    git("-C", "other", "push", "origin", "HEAD:main")
    with pytest.raises(subprocess.CalledProcessError):
        run_hold()
    assert json.loads(git("show", f"origin/main:{cp.ROBOTS}")) == {"newer": {}}
