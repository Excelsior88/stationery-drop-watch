"""Check per-shop transitions and the two alert age thresholds."""
import datetime as dt
import json
from pathlib import Path
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import checker
import ink_tracker
import shop_scan
import restock_latency

def test_stock_event_prepared_before_slow_shop_finishes(monkeypatch, tmp_path):
    stores = [dict(id=s, url=f"https://{s}.example", name=s, platform="shopify",
                   products=[dict(url=f"https://{s}.example/products/book")]) for s in ("slow", "fast")]
    (tmp_path / "stores.json").write_text(json.dumps({"stores":stores}))
    data = tmp_path / "data"
    data.mkdir()
    (data / "stock.json").write_text(json.dumps(dict(products=[
        dict(url=s["products"][0]["url"], status="sold_out") for s in stores])))
    monkeypatch.setattr(checker, "ROOT", tmp_path)
    monkeypatch.setattr(checker, "ROBOTS_BLOCKS_FILE", data / "blocks.json")
    monkeypatch.setattr(shop_scan, "checker", checker)
    monkeypatch.setattr(ink_tracker, "plan", lambda: ({}, {}, {}, {}, set()))
    class Host:
        def __init__(self, base):
            self.delay, self.robots_paused = 2.5, False
    monkeypatch.setattr(checker, "Host", Host)
    prepared = threading.Event()
    def read(shop, host):
        if shop["id"] == "slow":
            assert prepared.wait(5)
            assert not (data / "changes.json").exists()
        return [dict(shop["products"][0], status="in_stock", checked_at=checker.now(),
                     store=shop["name"], store_id=shop["id"], label="Book")]
    monkeypatch.setattr(checker, "check_shopify_store", read)
    original = checker.note_transition
    def transition(old, row, changes, **kwargs):
        result = original(old, row, changes, **kwargs)
        if row["store_id"] == "fast":
            assert len(result) == 1
            prepared.set()
        return result
    monkeypatch.setattr(checker, "note_transition", transition)
    checker.main(tmp_path / "staging")
    changes = json.loads((data / "changes.json").read_text())
    assert [c["store_id"] for c in changes] == ["slow", "fast"]
    assert all(c["from"] == "sold_out" and c["to"] == "in_stock" for c in changes)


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
    monkeypatch.setattr(restock_latency, "report", lambda rows, stage: calls.append((stage, rows)))
    result = deliver_webhook.main(["--payload", str(payload), "--fresh", "fresh", "--pinged", "pinged"])
    assert result == (0 if accepted else 1)
    assert calls == (["marked", ("webhook accepted", events)] if accepted and not diagnostic else [])
