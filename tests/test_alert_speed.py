"""Offline tests of observation age at the live gate and at webhook acknowledgement."""
import datetime as dt
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import new_in_stock
import require_fresh_pages_artifact as artifact
import restock_latency


@pytest.mark.parametrize("stage,age,warn", [("live", 120, False), ("live", 121, True),
                                           ("webhook accepted", 180, False), ("webhook accepted", 181, True)])
def test_alert_age_boundary_and_no_recipient_data(stage, age, warn, capsys):
    now = dt.datetime.now(dt.timezone.utc)
    events = [{"at": "bad"}, {"at": now.isoformat()}, {"at": (now - dt.timedelta(seconds=age)).isoformat(),
                                                      "label": "private"}]
    restock_latency.report(events, stage, now)
    msg = capsys.readouterr().err
    assert ("::warning::" in msg) is warn
    assert "private" not in msg and f"oldest {age}s" in msg and "2 event(s)" in msg


@pytest.mark.parametrize("accepted,diagnostic", [(True, False), (False, False), (True, True)])
def test_webhook_age_only_after_real_acceptance(monkeypatch, tmp_path, accepted, diagnostic):
    import deliver_webhook

    events = [{"at": "2026-12-29T14:10:00+00:00"}]
    payload = tmp_path / "payload.json"
    payload.write_text(json.dumps({"changes": events, "test": diagnostic}))
    calls = []
    monkeypatch.setenv("DROP_WEBHOOK_URL", "https://example.invalid")
    monkeypatch.setenv("DROP_WEBHOOK_KEY", "fixture")
    monkeypatch.delenv("TEST_PING", raising=False)
    monkeypatch.setattr(deliver_webhook, "deliver", lambda *a, **kw: (accepted, 202 if accepted else 503, ""))
    monkeypatch.setattr(deliver_webhook, "mark_pinged_file", lambda *a: calls.append("marked"))
    monkeypatch.setattr(restock_latency, "report", lambda rows, stage, **kw: calls.append((stage, rows)))
    result = deliver_webhook.main(["--payload", str(payload), "--fresh", "fresh", "--pinged", "pinged"])
    assert result == (0 if accepted else 1)
    assert calls == (["marked", ("webhook accepted", events)] if accepted and not diagnostic else [])


@pytest.mark.parametrize("kind", ["stock", "ink"])
@pytest.mark.parametrize("missing", [[], ["unverified"]])
def test_live_only_after_all_changes_are_visible(kind, missing, tmp_path, monkeypatch, capsys):
    path = tmp_path / "fresh.json"
    path.write_text(json.dumps([{"at": "2026-12-29T14:10:00+00:00"}]))
    monkeypatch.setattr(new_in_stock, "wait_until_live", lambda *a, **kw: missing)
    assert new_in_stock.live_ready_file(kind, path) == int(bool(missing))
    streams = capsys.readouterr()
    assert ("Restock observation to live" in streams.err) == (not missing)
    assert "::warning::" not in streams.out


@pytest.mark.parametrize("blocked", [False, True])
def test_catchup_reports_after_final_live_gate_only(monkeypatch, tmp_path, capsys, blocked):
    ready = [{"at": "2026-12-29T14:10:00+00:00"}]
    waiting = [{"label": "not visible"}] if blocked else []
    path = tmp_path / "catchup.json"
    path.write_text(json.dumps(ready + waiting))
    monkeypatch.setattr(artifact, "catchup_live_split", lambda events: (ready, waiting))
    assert artifact.main(["guard", "live-events", str(path)]) == int(blocked)
    out = capsys.readouterr()
    assert json.loads(out.out) == {"ready": 1, "unready": int(blocked)}
    assert ("observation to live" in out.err) == (not blocked)


def test_checkpoint_keeps_its_own_two_log_entries(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    events = [{"at": "2026-12-29T14:10:00+00:00"}]
    checkpoint = tmp_path / "stock-scan" / "fresh.json"
    for stage in ("live", "webhook accepted"):
        restock_latency.report(events, stage, fresh_path=checkpoint)
        assert capsys.readouterr().err == ""
        restock_latency.report(events, stage, fresh_path=tmp_path / "fresh.json")
        assert capsys.readouterr().err.count("Restock observation") == 1


def test_bad_timestamps_and_diagnostics_do_not_generate_latency(capsys):
    now = dt.datetime(2026, 12, 30, tzinfo=dt.timezone.utc)
    events = [None, {}, {"at": "not a time"}, {"at": "2026-12-29T12:00:00"},
              {"at": "2027-01-01T00:00:00Z"}, {"at": now.isoformat(), "test": True}]
    restock_latency.report(events, "live", now)
    assert capsys.readouterr().err == ""


def test_unwritable_log_cannot_turn_acceptance_into_a_retry(monkeypatch, tmp_path):
    import deliver_webhook

    def broken(*args, **kwargs):
        raise OSError("stderr unavailable")

    monkeypatch.setenv("DROP_WEBHOOK_URL", "https://example.invalid")
    monkeypatch.setenv("DROP_WEBHOOK_KEY", "fixture")
    monkeypatch.delenv("TEST_PING", raising=False)
    monkeypatch.setattr(restock_latency, "print", broken, raising=False)
    path = tmp_path / "payload.json"
    path.write_text(json.dumps({"changes": [{"at": "2026-12-29T14:10:00+00:00"}]}))
    marks = []
    monkeypatch.setattr(deliver_webhook, "deliver", lambda *a, **kw: (True, 202, ""))
    monkeypatch.setattr(deliver_webhook, "mark_pinged_file", lambda *a: marks.append(a))
    assert deliver_webhook.main(["--payload", str(path), "--fresh", "fresh", "--pinged", "pinged"]) == 0
    assert marks == [("fresh", "pinged")]


def test_failed_diagnostic_cannot_change_live_or_delivery_results(monkeypatch, tmp_path, capsys):
    import deliver_webhook

    attempts = []

    def broken(rows, stage, **kwargs):
        attempts.append(stage)
        raise RuntimeError("diagnostic failed")

    monkeypatch.setattr(restock_latency, "report", broken)
    events = [{"at": "2026-12-29T14:10:00+00:00"}]
    path = tmp_path / "fresh.json"
    path.write_text(json.dumps(events))
    monkeypatch.setattr(new_in_stock, "wait_until_live", lambda *a, **kw: [])
    assert new_in_stock.live_ready_file("stock", path) == 0
    capsys.readouterr()
    monkeypatch.setattr(artifact, "catchup_live_split", lambda rows: (rows, []))
    assert artifact.main(["guard", "live-events", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ready": 1, "unready": 0}
    monkeypatch.setenv("DROP_WEBHOOK_URL", "https://example.invalid")
    monkeypatch.setenv("DROP_WEBHOOK_KEY", "fixture")
    monkeypatch.delenv("TEST_PING", raising=False)
    calls = []
    monkeypatch.setattr(deliver_webhook, "deliver",
                        lambda *a, **kw: (calls.append("accepted") or True, 202, ""))
    monkeypatch.setattr(deliver_webhook, "mark_pinged_file", lambda *a: calls.append("marked"))
    path.write_text(json.dumps({"changes": events}))
    assert deliver_webhook.main(["--payload", str(path), "--fresh", "fresh", "--pinged", "pinged"]) == 0
    assert attempts == ["live", "live", "webhook accepted"]
    assert calls == ["accepted", "marked"]
