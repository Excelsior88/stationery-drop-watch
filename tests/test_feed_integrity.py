"""Offline checks for production inputs, early outputs and the final paired artifact."""
import json
from pathlib import Path

import pytest
import yaml

from scripts import feed_integrity as integrity, mass_block_guard as guard

ROOT = Path(__file__).resolve().parents[1]
AT = "2027-01-01T02:12:00+00:00"
EVENT = {"store_id": "shop", "url": "https://example.org/book", "at": AT,
         "from": "sold_out", "to": "in_stock"}


@pytest.fixture()
def pair(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for folder, key in (("data", "canonical"), ("data/inks", "ink_id")):
        base = Path(folder)
        base.mkdir()
        row = {"store_id": "shop", "url": EVENT["url"], key: "blue", "status": "in_stock",
               "first_seen": AT, "status_since": AT, "checked_at": AT}
        (base / "stock.json").write_text(json.dumps(dict(products=[row], run_started=AT, run_finished=AT)))
        (base / "changes.json").write_text(json.dumps([EVENT]))
    Path("stores.json").write_text('{"stores":[]}')
    monkeypatch.setattr(integrity, "committed", lambda p: [EVENT])
    return Path("data")


@pytest.mark.parametrize("feed", ["stock.json", "inks/stock.json"])
@pytest.mark.parametrize("contents", [None, "", "{", "null", "[]", "{}", '{"products":[]}',
                                      '{"products":[null]}', '{"products":[{"status":"maybe"}]}'])
def test_incomplete_feed_never_passes_pair_or_checkpoint_guard(pair, feed, contents, monkeypatch):
    bad = pair / feed
    if contents is None:
        bad.unlink()
    else:
        bad.write_text(contents)
    output = Path("output")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert guard.main(["guard", str(pair / "stock.json"), str(pair / "inks/stock.json")]) == 0
    assert output.read_text().strip() == "blocked=true"
    assert guard.stock_hold(*guard.counts(bad))[0]
    with pytest.raises(ValueError):
        integrity.check(pair)
    with pytest.raises(ValueError):
        integrity.check(pair, public=True)


@pytest.mark.parametrize("folder", ["", "inks"])
def test_retained_history_is_append_only_and_failure_does_not_write(pair, folder):
    history = pair / folder / "changes.json"
    later = dict(EVENT, at="2027-01-01T02:33:00+00:00")
    for broken in (None, {}, [], [later], [later, EVENT]):
        history.write_text(json.dumps(broken))
        before = history.read_bytes()
        with pytest.raises(ValueError):
            integrity.check(pair, compare=True)
        assert history.read_bytes() == before
    history.write_text(json.dumps([EVENT, later]))
    integrity.check(pair, compare=True)
    history.unlink()
    with pytest.raises(ValueError):
        integrity.check(pair)


def test_link_only_cleanup_is_limited_to_stock(pair, monkeypatch):
    Path("stores.json").write_text('{"stores":[{"id":"retired","link_only":true}]}')
    old = [dict(EVENT, store_id="retired"), EVENT]
    monkeypatch.setattr(integrity, "committed", lambda p: old if p.parent == pair else [EVENT])
    integrity.check(pair, compare=True)
    monkeypatch.setattr(integrity, "committed", lambda p: old)
    with pytest.raises(ValueError):
        integrity.check(pair, compare=True)


def test_unknowns_can_recover_without_weakening_the_publish_gate(pair):
    path = pair / "stock.json"
    saved = path.read_bytes()
    raw = json.loads(saved)
    raw["products"][0]["status"] = "unknown"
    path.write_text(json.dumps(raw))
    integrity.check(pair)
    assert guard.stock_hold(*guard.counts(path))[0]
    path.write_bytes(saved)
    integrity.check(pair, compare=True)
    assert not guard.decide(*guard.counts(path), *guard.counts(pair / "inks/stock.json"))[0]


def test_partial_scan_rejected_but_new_catalog_entry_can_await_first_scan(pair):
    stores = {"stores": [{"id": "shop", "products": [{"url": EVENT["url"]}, {"url": "new"}]}]}
    Path("stores.json").write_text(json.dumps(stores))
    integrity.check(pair, compare=True)
    with pytest.raises(ValueError, match="missing stock"):
        integrity.check(pair, compare=True, complete=True)
    stores["stores"][0]["products"].pop()
    Path("stores.json").write_text(json.dumps(stores))
    integrity.check(pair, compare=True, complete=True)


def test_workflow_checks_pair_before_writes_and_every_upload():
    def commands(workflow, job):
        wf = yaml.safe_load((ROOT / ".github/workflows" / workflow).read_text())
        return [s.get("run", "") for s in wf["jobs"][job]["steps"]]
    runs = commands("check-and-deploy.yml", "check")
    script = "python scripts/feed_integrity.py "
    assert runs.index(script + "baseline") < next(i for i, r in enumerate(runs) if "scripts/checker.py" in r)
    candidate = runs.index(script + "candidate")
    assert any("ink_tracker.py check" in r for r in runs[:candidate])
    assert any("python scripts/mass_block_guard.py" in r for r in runs[candidate + 1:])
    builds = [r for r in runs if "python scripts/build_site.py" in r]
    assert len(builds) == 6
    for run in builds:
        lines = [line.strip() for line in run.splitlines()]
        assert lines[lines.index("python scripts/build_site.py") + 1] == script + "built"
    pages = commands("cloudflare-pages.yml", "deploy")
    verify = pages.index(script + "artifact")
    assert any("accept artifact/" in r for r in pages[:verify])
    assert any("pages deploy out" in r for r in pages[verify + 1:])
