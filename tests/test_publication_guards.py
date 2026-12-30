"""Offline regressions for workflow retries, diagnostic pings and feed provenance."""
import io
import json
import sys
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import require_fresh_pages_artifact as guard
import new_in_stock as alerts

def steps(name, job):
    yml = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
    return yml["jobs"][job]["steps"]

def test_every_rejected_push_rechecks_code_before_reset():
    runs = [s["run"] for s in steps("check-and-deploy.yml", "check")
            if "git push origin HEAD:main" in s.get("run", "")]
    assert len(runs) == 3
    for run in runs:
        i = run.index("git fetch")
        j = run.index("git reset --hard", i)
        guards = run[i:j]
        assert 'require_tested_code.py check "$TESTED_SHA" origin/main' in guards
        assert 'test "$retry_sha" = "$(git rev-parse origin/main)"' in guards
        assert 'observations "$observation_base" origin/main' in guards

def test_diagnostic_has_no_publication_path():
    for step in steps("check-and-deploy.yml", "check"):
        if step.get("id") in ("build","built","fingerprint") or "pages@" in step.get("uses","") or "upload-pages-artifact" in step.get("uses","") or "indexnow.py fingerprint" in step.get("run",""):
            assert "inputs.test_ping != true" in step["if"]

def test_pages_credentials_and_label():
    wf = yaml.safe_load((ROOT / ".github/workflows/cloudflare-pages.yml").read_text())
    job = wf["jobs"]["deploy"]
    upload = next(s for s in job["steps"] if s.get("name") == "Deploy (Direct Upload)")
    assert "steps.current.outputs.superseded == 'false'" in upload["if"]
    checker = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
    assert checker["jobs"]["publish"]["uses"] == "./.github/workflows/cloudflare-pages.yml"
    download = next(s for s in job["steps"] if "actions/download-artifact@" in s.get("uses", ""))
    assert download["with"]["artifact-ids"] == "${{ inputs.artifact_id }}"
    assert {"run-id", "repository", "github-token"}.isdisjoint(download["with"])
    assert "workflow_call" in wf[True]
    assert "workflow_run" not in wf[True]
    assert "CLOUDFLARE_API_TOKEN" not in job.get("env", {})
    scoped = [s["name"] for s in job["steps"] if "CLOUDFLARE_API_TOKEN" in s.get("env", {})]
    assert scoped == ["Check Cloudflare secrets", "Deploy (Direct Upload)"]
    assert "pages project create" not in str(job)
    assert "steps.current.outputs.source_sha" in str(upload)
    assert "workflow_run.head_sha" not in upload["run"]

START = "2026-12-29T11:00:00+00:00"
END = "2026-12-29T11:10:00+00:00"
OLD = "2026-12-29T09:00:00+00:00"
INK = {"run_started":OLD,"run_finished":OLD,"products":[{"url":"https://shop.example/ink","status":"sold_out"}]}
STOCK = dict(INK, run_started=START, run_finished=END)
def packaged(tmp_path, *, stock=STOCK, ink=INK, outcome="failure"):
    docs = {"data/stock.json":stock, "data/inks/stock.json":ink, "data/inks/changes.json":[],
            "data/build-source.json":{"sha":"a"*40,"tested_sha":"b"*40,"ink_outcome":outcome},
            "index.html":"home","404.html":"missing"}
    archive = tmp_path / "in.tar"
    with tarfile.open(archive,"w") as tar:
        for name, doc in docs.items():
            data = json.dumps(doc).encode()
            member = tarfile.TarInfo(name)
            member.size = len(data)
            tar.addfile(member,io.BytesIO(data))
    return guard.accept(archive,tmp_path/"out","workflow_run","success","main","99","b"*40,START,END,trigger_event="schedule")

def test_only_verified_carry_forward_is_accepted(tmp_path,monkeypatch):
    live={"/data/inks/stock.json":INK,"/data/inks/changes.json":[]}
    monkeypatch.setattr(guard,"fetch_live_json",live.__getitem__)
    packaged(tmp_path)
    assert json.loads((tmp_path/"out/data/inks/stock.json").read_text())==INK
    live["/data/inks/changes.json"] = [{"to":"in_stock"}]
    with pytest.raises(guard.DeployRefused):
        guard.older_than_live(tmp_path/"out", live_stock=STOCK, fetch=live.__getitem__)

@pytest.mark.parametrize("override",[
    {"stock":INK},{"outcome":"success"},{"ink":{}},
    {"ink":dict(INK,products=[])},{"ink":dict(INK,products=[{"url":"https://shop.example/ink","status":"in_stock"}])},
])
def test_failed_ink_never_waives_other_guards(tmp_path,monkeypatch,override):
    live={"/data/inks/stock.json":INK,"/data/inks/changes.json":[]}
    monkeypatch.setattr(guard,"fetch_live_json",live.__getitem__)
    with pytest.raises(guard.DeployRefused):
        packaged(tmp_path,**override)

def test_fresh_ink_needs_no_carry_forward(tmp_path):
    with patch.object(guard,"fetch_live_json",side_effect=AssertionError):
        packaged(tmp_path,ink=STOCK,outcome="success")

def test_no_ink_retry_on_failed_ink_run(monkeypatch):
    monkeypatch.setenv("SDW_INK_CARRIED","1")
    change={"from":"sold_out","to":"in_stock","section":"inks","tracker":"inks","label":"blue","store_id":"a","url":"https://shop.example/ink"}
    assert alerts.pending_recheck(change)==("unverified","ink_check_failed")

def test_timestamp_only_rebuild_checks_every_field_and_never_partially_updates():
    from observation_times import align_times
    from copy import deepcopy
    base = dict(INK,products=[dict(INK["products"][0],checked_at=OLD,url=url)
                              for url in ("a","b")])
    live = dict(deepcopy(base),run_started=START,run_finished=END)
    for row in live["products"]:
        row["checked_at"] = END
    for field, value in (("status","in_stock"),("url","other"),("checked_at","2026-12-29T08:00:00+00:00"),
                         ("checked_at","2026-12-29T12:00:00+00:00"),("price_cents",1)):
        changed = deepcopy(live)
        changed["products"][1][field] = value
        local = deepcopy(base)
        assert not align_times(local,"/feed",fetch=lambda _:changed)
        assert local == base
    local = deepcopy(base)
    assert align_times(local,"/feed",fetch=lambda _:live)
    assert local == live
    assert not align_times(local,"/feed",fetch=lambda _:base)


@pytest.mark.parametrize("case", ["matching", "changed_history", "changed_ink", "push",
                                  "wrong_attempt", "wrong_revision"])
def test_carried_ink_still_requires_provenance_and_live_history(tmp_path, monkeypatch, case):
    live = {"/data/inks/stock.json": INK, "/data/inks/changes.json": []}
    monkeypatch.setattr(guard, "fetch_live_json", live.__getitem__)
    packaged(tmp_path)
    trigger = "push" if case == "push" else "workflow_dispatch"
    tested = ("c" if case == "wrong_revision" else "b") * 40
    fields = dict(GITHUB_REPOSITORY="Excelsior88/stationery-drop-watch",
                  GITHUB_WORKFLOW="Check stock and deploy site", GITHUB_REF="refs/heads/main",
                  GITHUB_RUN_ID="99", GITHUB_RUN_ATTEMPT="1", CHECKER_ATTEMPT="2" if case == "wrong_attempt" else "1",
                  GITHUB_EVENT_NAME=trigger, GITHUB_SHA=tested, CHECKER_ARTIFACT="12")
    for key, value in fields.items():
        monkeypatch.setenv(key, value)
    if case == "changed_history":
        live["/data/inks/changes.json"] = [{"to":"sold_out"}]
    if case == "changed_ink":
        live["/data/inks/stock.json"] = STOCK
    dest = tmp_path / "promoted"
    def promote():
        guard.accept(tmp_path / "in.tar", dest, "checker_job", "success", "main", "99",
                     tested, START, END, trigger_event=trigger)
    if case != "matching":
        with pytest.raises(guard.DeployRefused):
            promote()
        assert not dest.exists()
        return
    promote()
    guard.older_than_live(dest, live_stock=STOCK, fetch=live.__getitem__)
    live["/data/inks/changes.json"] = [{"to":"preorder"}]
    with pytest.raises(guard.DeployRefused):
        guard.older_than_live(dest, live_stock=STOCK, fetch=live.__getitem__)
