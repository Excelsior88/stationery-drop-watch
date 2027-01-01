"""Exercise denied robots reads offline, including the shared stock and ink pass."""
import json
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import checker
import ink_tracker
import shop_scan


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
    assert not checker.robots_cache_path().exists()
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
def test_legacy_403_never_grants_permission_on_a_transient_failure(offline, failure):
    legacy = {BASE: dict(fetched_at=checker.now(), status=403, body="")}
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
