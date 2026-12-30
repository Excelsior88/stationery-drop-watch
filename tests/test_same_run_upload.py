"""Same-run publication, job provenance, lag and no replay after partial reruns."""
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import require_fresh_pages_artifact as guard
import confirm_publication as live

HEAD = "7" * 40
START = "2026-12-30T08:00:00+00:00"
END = "2026-12-30T08:14:00+00:00"


def workflow(file):
    return yaml.safe_load((ROOT / ".github/workflows" / file).read_text())


def test_only_successful_main_checks_can_publish():
    checker = workflow("check-and-deploy.yml")
    call = checker["jobs"]["publish"]
    pages = workflow("cloudflare-pages.yml")
    assert call["permissions"] == pages["permissions"] == {"contents": "read"}
    for condition in ("success()", "needs.check.result == 'success'", "needs.test.result == 'success'",
                      "inputs.test_ping != true", "github.ref == 'refs/heads/main'",
                      "needs.check.outputs.artifact_id != ''"):
        assert condition in call["if"]
    assert call["with"]["tested_sha"] == "${{ needs.test.outputs.tested_sha }}"
    assert call["with"]["result"] == "${{ needs.check.result }}"
    assert set(call["secrets"]) == {"CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"}
    job = pages["jobs"]["deploy"]
    assert "github.workflow == 'Check stock and deploy site'" in job["if"]
    assert "github.ref == 'refs/heads/main'" in job["if"]
    assert job["env"]["DEPLOY_TRIGGER"] == "${{ github.event_name }}"
    assert "CLOUDFLARE_API_TOKEN" not in job["env"]
    assert [s["name"] for s in job["steps"] if "CLOUDFLARE_API_TOKEN" in s.get("env", {})] == [
        "Check Cloudflare secrets", "Deploy (Direct Upload)"]
    runs = [s.get("run", "") for s in job["steps"]]
    order = [next(i for i, command in enumerate(runs) if fragment in command)
             for fragment in (" preflight", " accept ", " current out", "pages deploy out", "confirm_publication.py")]
    assert order == sorted(order)
    assert "steps.current.outputs.source_sha" in runs[order[3]]
    assert sum("pages deploy out" in r for r in runs) == 1
    download = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/download-artifact@"))
    assert download["with"]["artifact-ids"] == "${{ inputs.artifact_id }}"
    assert {"github-token", "run-id", "repository"}.isdisjoint(download["with"])


@pytest.mark.parametrize("status", [0, 1])
def test_confirmation_failure_requires_manual_inspection_without_replay(tmp_path, status):
    steps = workflow("cloudflare-pages.yml")["jobs"]["deploy"]["steps"]
    command = next(step["run"] for step in steps if "confirm_publication.py" in step.get("run", ""))
    summary = tmp_path / "summary"
    calls = tmp_path / "calls"
    # Only a stub is available. No provider, network access or deployment CLI.
    stub = 'python() { echo "$*" >> "$CALLS"; return "$RESULT"; }\n'
    proc = subprocess.run(["/bin/bash", "-e", "-c", stub + command], cwd=tmp_path,
                          env={"PATH": str(tmp_path), "GITHUB_STEP_SUMMARY": str(summary),
                               "CALLS": str(calls), "RESULT": str(status)})
    assert proc.returncode == status
    assert calls.read_text().splitlines() == ["scripts/confirm_publication.py out"]
    if status:
        notice = summary.read_text()
        assert "before any retry" in notice
        for name in live.FILES:
            assert "https://stationerydropwatch.com/" + name in notice
        assert "tested_sha" in notice and "run_finished" in notice
    else:
        assert not summary.exists()


def verify(monkeypatch, changes, trigger="workflow_dispatch"):
    env = dict(GITHUB_REPOSITORY="Excelsior88/stationery-drop-watch", GITHUB_WORKFLOW="Check stock and deploy site",
               GITHUB_REF="refs/heads/main", GITHUB_EVENT_NAME=trigger, GITHUB_SHA=HEAD, GITHUB_RUN_ID="456",
               GITHUB_RUN_ATTEMPT="3", CHECKER_ATTEMPT="3", CHECKER_ARTIFACT="789")
    for key, value in {**env, **changes}.items():
        monkeypatch.setenv(key, value)
    return guard.preflight("checker_job", "success", "main", "456", HEAD, START, END, trigger_event=trigger)


@pytest.mark.parametrize("trigger", ["workflow_dispatch", "push", "schedule"])
def test_checker_context(monkeypatch, trigger):
    assert verify(monkeypatch, {}, trigger) == (dt.datetime.fromisoformat(START), dt.datetime.fromisoformat(END))


@pytest.mark.parametrize("changes", [
    {"GITHUB_REPOSITORY": "other/repo"}, {"GITHUB_WORKFLOW": "Another job"}, {"GITHUB_REF": "refs/tags/main"},
    {"GITHUB_EVENT_NAME": "pull_request"}, {"GITHUB_SHA": "0" * 40}, {"GITHUB_RUN_ID": "455"},
    {"CHECKER_ATTEMPT": ""}, {"GITHUB_RUN_ATTEMPT": "4"}, {"CHECKER_ARTIFACT": "1,2"}, {"CHECKER_ARTIFACT": ""},
])
def test_wrong_attempt_revision_artifact_or_caller_is_rejected(monkeypatch, changes):
    with pytest.raises(guard.DeployRefused):
        verify(monkeypatch, changes)


def fixture(directory):
    docs = {"/data/build-source.json": dict(sha="b"*40, tested_sha=HEAD),
            "/data/stock.json": dict(run_finished=END, products=[dict(status="in_stock")]),
            "/data/inks/stock.json": dict(run_finished=START, products=[dict(status="sold_out")])}
    for name, value in docs.items():
        path = directory / name.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
    return docs


@pytest.mark.parametrize("bad", list(live.FILES))
def test_green_upload_with_stale_build_or_either_feed_is_not_success(tmp_path, bad):
    docs = fixture(tmp_path)
    docs["/" + bad]["diff"] = "stale"
    waits = []
    with pytest.raises(guard.DeployRefused):
        live.confirm(tmp_path, read=docs.__getitem__, sleep=waits.append)
    assert waits == [3, 5, 8, 12, 16, 20, 20, 20]


def test_publication_timing_waits_for_the_public_data(tmp_path):
    docs = fixture(tmp_path)
    waits = []
    def read(name):
        if not waits:
            raise guard.DeployRefused("temporary failure")
        return docs[name]
    times = live.confirm(tmp_path, read=read, sleep=waits.append,
                         clock=lambda: dt.datetime.fromisoformat(END) + dt.timedelta(seconds=44))
    assert waits == [3, 3]
    assert times == {"data/stock.json": 44, "data/inks/stock.json": 884}


def test_stale_start_cannot_open_or_seal_a_publication_window():
    steps = workflow("check-and-deploy.yml")["jobs"]["check"]["steps"]
    ids = [step.get("id") for step in steps]
    assert ids.index("sync") < ids.index("window") < ids.index("bundle") < ids.index("seal")
    for key in ("window", "seal"):
        assert "steps.sync.outputs.skip_publish != 'true'" in steps[ids.index(key)]["if"]


def test_confirmation_recovers_after_a_minute_and_a_reverting_edge(tmp_path):
    docs = fixture(tmp_path)
    seconds = 0
    snapshots = []
    def wait(delay):
        nonlocal seconds
        seconds += delay
    def read(path):
        if path.endswith("build-source.json"):
            snapshots.append(seconds)
        # A single matching pass at 16 s, then another stale response.
        if path.endswith("/stock.json") and seconds < 60 and seconds != 16:
            return {"old": True}
        return docs[path]
    live.confirm(tmp_path, read=read, sleep=wait, monotonic=lambda: seconds)
    assert snapshots == [0, 3, 8, 16, 19, 35, 55, 75, 78]


@pytest.mark.parametrize("failure", [False, True])
def test_one_good_sample_never_confirms_a_flapping_feed(tmp_path, failure):
    docs = fixture(tmp_path)
    reads = 0
    def read(path):
        nonlocal reads
        if path == "/data/inks/stock.json":
            reads += 1
            if reads % 2 == 0:
                if failure:
                    raise guard.DeployRefused("edge timeout")
                return {"stale": True}
        return docs[path]
    with pytest.raises(guard.DeployRefused):
        live.confirm(tmp_path, read=read, sleep=lambda _: None)
    assert 2 < reads <= 10


def test_confirmation_deadline_includes_read_time(tmp_path):
    docs = fixture(tmp_path)
    seconds = 0
    def wait(delay):
        nonlocal seconds
        seconds += delay
    def read(path):
        wait(22)
        return docs[path]
    with pytest.raises(guard.DeployRefused):
        live.confirm(tmp_path, read=read, sleep=wait, monotonic=lambda: seconds)
    assert 120 <= seconds <= 142


def test_indexnow_follows_successful_upload_even_if_confirmation_fails():
    steps = workflow("cloudflare-pages.yml")["jobs"]["deploy"]["steps"]
    upload = next(step for step in steps if step.get("name") == "Deploy (Direct Upload)")
    confirm = next(step for step in steps if "confirm_publication.py" in step.get("run", ""))
    ping = next(step for step in steps if "scripts/indexnow.py ping" in step.get("run", ""))
    assert steps.index(upload) < steps.index(confirm) < steps.index(ping)
    assert upload["id"] == "upload"
    assert upload["if"] == confirm["if"] == "success() && steps.current.outputs.superseded == 'false'"
    assert "continue-on-error" not in confirm and "exit 1" in confirm["run"]
    assert ping["if"] == ("${{ !cancelled() && steps.current.outputs.superseded == 'false' "
                          "&& steps.upload.outcome == 'success' }}")
    assert "pages deploy" not in ping["run"] and "deliver_webhook" not in ping["run"]
