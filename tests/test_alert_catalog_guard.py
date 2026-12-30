"""Offline catalog holds, private diagnostics and publication permissions."""
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import new_in_stock as feed
import build_site as site

CHANGE = {"store_id": "blue", "store": "Blue", "at": "2026-12-26T08:00:00+00:00",
          "from": "sold_out", "to": "preorder", "url": "https://blue.example/p?variant=1", "label": "P"}
STORES = {"stores": [{"id": "blue", "products": [{"url": CHANGE["url"]}]}]}
INK = dict(CHANGE, section="inks", ink_id="violet")
INKS = {"inks": [{"id": "violet", "listings": [{"store_id": "blue", "url": INK["url"]}]}]}


@pytest.mark.parametrize("bad", [None, "bad json", "{}", "[]", '{"stores":[]}', '{"stores":[null]}',
                                 '{"stores":[{"id":"blue","products":[{}]}]}'])
def test_hold_then_recover(tmp_path, monkeypatch, bad):
    monkeypatch.chdir(tmp_path)
    queue = tmp_path / "pending.json"
    if bad is not None:
        Path("stores.json").write_text(bad)
    monkeypatch.setattr(feed, "load_changes", lambda *a: ([], [CHANGE]))
    assert feed.pending_recheck(CHANGE) == ("unverified", "catalog_unavailable")
    for _ in range(2):
        assert not feed.fresh_changes("stock", queue)
    saved = json.loads(queue.read_text())["events"]
    assert len(saved) == 1 and saved[0]["attempts"] == 0
    assert saved[0]["id"] == feed.event_id(CHANGE)
    Path("stores.json").write_text(json.dumps(STORES))
    Path("data").mkdir()
    Path("data/stock.json").write_text(json.dumps({"products": [dict(CHANGE, status="preorder", status_since=CHANGE["at"])]}))
    Path("data/changes.json").write_text(json.dumps([CHANGE]))
    assert feed.fresh_changes("stock", queue) == [CHANGE]
    assert feed.pending_recheck(dict(CHANGE, url=CHANGE["url"] + "1")) == ("obsolete", "removed")


def test_ink_catalog_is_independent_and_exact(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("stores.json").write_text(json.dumps(STORES))
    for broken in (None, "bad json", '{"inks":[]}', '{"inks":[{"id":"violet","listings":[{}]}]}'):
        if broken is not None:
            Path("inks.json").write_text(broken)
        assert feed.catalog_allows_stock(CHANGE) is True
        assert feed.pending_recheck(INK) == ("unverified", "catalog_unavailable")
    assert feed.catalog_allows_stock(dict(CHANGE, store_id="other")) is False
    Path("inks.json").write_text(json.dumps(INKS))
    assert feed.catalog_allows_ink(INK) is True
    assert feed.catalog_allows_ink(dict(INK, hidden=True)) is False
    assert feed.catalog_allows_ink(dict(INK, ink_id="removed")) is False
    assert feed.catalog_allows_ink(dict(INK, url=INK["url"] + "2")) is False
    assert feed.catalog_allows_ink(dict(INK, store_id="other")) is False


def test_already_sent_is_not_queued_and_unverified_cannot_form_payload(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(feed, "load_changes", lambda *a: ([], [CHANGE]))
    assert not feed.fresh_changes("stock", "queue", exclude=[CHANGE])
    assert not Path("queue").exists()
    Path("input").write_text(json.dumps([CHANGE]))
    with pytest.raises(SystemExit):
        feed.main(["--webhook", "input", "output"])
    assert not Path("output").exists()


def test_private_fields_never_pass_to_visitor_feeds():
    for fields in [site.PUBLIC_LISTING, site.PUBLIC_INK]:
        private = dict(CHANGE, status="unknown", robots_paused=True, error="internal_marker",
                       trace="internal_marker", status_held="in_stock")
        projection = site.public_snapshot({"debug": "internal_marker"}, [private], fields)
        assert "internal_marker" not in json.dumps(projection)
        assert projection["summary"]["unknown"] == 1
        assert projection["products"][0]["robots_paused"]
        assert "status_held" not in projection["products"][0]
        assert "internal_marker" not in json.dumps(site.project(private, site.PUBLIC_EVENT))


def test_midrun_step_boundaries():
    files = ROOT / ".github/workflows"
    workflow = yaml.safe_load((files / "check-and-deploy.yml").read_text())
    steps = {s.get("id"): s for s in workflow["jobs"]["check"]["steps"]}
    for kind in ["stock", "ink"]:
        early, stage, publish, ping = [steps[kind + suffix] for suffix in ("early", "stage", "publish", "ping")]
        for step in [early, stage, publish, ping]:
            assert "inputs.test_ping != true" in step["if"] and "github.event_name != 'push'" in step["if"]
            assert "steps.sync.outputs.skip_publish != 'true'" in step["if"]
            subprocess.run(["bash", "-n"], input=step["run"], text=True, check=True)
        assert set(early["env"]) == {"WEBHOOK_CONFIGURED"}
        assert set(stage["env"]) == {"SDW_DMCA_AGENT_NAME", "SDW_DMCA_PHONE", "SDW_DMCA_EMAIL", "GITHUB_TOKEN"}
        assert set(publish["env"]) == {"CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "CF_PROJECT",
                                      "WRANGLER_VERSION", "STAGE", "SOURCE_SHA"}
        assert set(ping["env"]) == {"DROP_WEBHOOK_URL", "DROP_WEBHOOK_KEY"}
        for before, after, output in [(early, stage, "found"), (stage, publish, "stage"), (publish, ping, "published")]:
            assert f"steps.{before['id']}.outcome == 'success'" in after["if"]
            assert f"steps.{before['id']}.outputs.{output}" in after["if"]
        assert publish["run"].index("pages deploy") < publish["run"].index("published=true")
        assert ping["run"].index("--live-ready") < ping["run"].index("deliver_webhook.py")
