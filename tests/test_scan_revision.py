"""Offline tests of main-only release proof, the safety suite and the hand-off."""
import os
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest
import requests
import yaml

from scripts import scan_revision as proof

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40
ENV = dict(GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main",
           GITHUB_REPOSITORY=proof.REPO, GH_TOKEN="dummy", GITHUB_SHA=SHA)
RUN = dict(path=".github/workflows/tests.yml", event="push", head_branch="main",
           head_sha=SHA, repository={"full_name": proof.REPO}, head_repository={"full_name": proof.REPO},
           status="completed", conclusion="success")


@pytest.fixture
def api(monkeypatch):
    get = Mock()
    get.return_value.status_code = 200
    get.return_value.json.return_value = {"workflow_runs": [RUN]}
    monkeypatch.setattr(proof.requests, "get", get)
    monkeypatch.setattr(proof, "git", Mock(return_value=(SHA + "\n").encode()))
    return get


def test_only_the_latest_main_push_for_the_regression_workflow(api):
    assert proof.proven(ENV)
    api.assert_called_once_with(
        "https://api.github.com/repos/Excelsior88/stationery-drop-watch/actions/workflows/tests.yml/runs",
        params={"branch": "main", "event": "push", "per_page": 1},
        headers={"Authorization": "Bearer dummy"}, allow_redirects=False, timeout=(4, 8))
    proof.git.assert_called_once_with("rev-parse", "HEAD")


@pytest.mark.parametrize("diff", [
    {"GITHUB_EVENT_NAME": "push"}, {"GITHUB_EVENT_NAME": "pull_request"},
    {"GITHUB_REF": "refs/heads/topic"}, {"GITHUB_REPOSITORY": "fork/project"}, {"GH_TOKEN": ""},
])
def test_no_proof_request_outside_main_dispatch(api, diff):
    assert not proof.proven({**ENV, **diff})
    api.assert_not_called()


@pytest.mark.parametrize("diff", [
    {"conclusion": "failure"}, {"conclusion": "cancelled"}, {"status": "queued"},
    {"event": "pull_request"}, {"head_repository": None}, {"repository": {"full_name": "fork/repo"}},
    {"head_repository": {"full_name": "fork/repo"}}, {"head_branch": "feature"},
    {"path": ".github/workflows/check-and-deploy.yml"}, {"head_sha": "--help"}, {"head_sha": []},
])
def test_unverified_runs_fail_closed(api, diff):
    api.return_value.json.return_value = {"workflow_runs": [{**RUN, **diff}]}
    assert not proof.proven(ENV)
    proof.git.assert_not_called()


def test_error_or_ambiguous_evidence_requires_full_tests(api):
    for status in (302, 403, 404, 429, 500):
        api.return_value.status_code = status
        assert not proof.proven(ENV)
    api.return_value.status_code = 200
    for result in ({}, {"workflow_runs": []}, {"workflow_runs": [RUN, RUN]}, None):
        api.return_value.json.return_value = result
        assert not proof.proven(ENV)
    api.return_value.json.side_effect = ValueError()
    assert not proof.proven(ENV)
    api.side_effect = requests.Timeout()
    assert not proof.proven(ENV)


def test_wrong_checkout_and_git_errors_require_full_tests(api):
    proof.git.return_value = b"b" * 40
    assert not proof.proven(ENV)
    for exc in (subprocess.TimeoutExpired("git", 1), subprocess.CalledProcessError(1, "git"), OSError()):
        proof.git.side_effect = exc
        assert not proof.proven(ENV)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def commit():
    git("add", "-A")
    git("-c", "user.name=Fixture", "-c", "user.email=test@example.test",
        "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
    return git("rev-parse", "HEAD")


def test_compare_shallow_checkout_without_changing_head(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    monkeypatch.chdir(source)
    git("init", "-q")
    Path("checker.py").write_text("pass")
    initial = commit()
    for name in ("data/stock.json", "data/inks/changes.json", "site/index.html",
                 "site/robots.txt", "site/sitemap.xml", "site/data/stock.json"):
        p = Path(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("snapshot")
    updated = commit()
    dest = tmp_path / "shallow"
    git("clone", "--quiet", "--depth=1", source.as_uri(), str(dest))
    monkeypatch.chdir(dest)
    assert git("rev-list", "--count", "HEAD") == "1"
    assert proof.same_code(initial, updated)
    assert git("rev-parse", "HEAD") == updated


@pytest.mark.parametrize("path", [
    "stores.json", ".github/workflows/tests.yml", "scripts/checker.py", "tests/test.py",
    "requirements.txt", "site/assets/index.html", "site/functions/api.js", "site/_headers",
    "data/surprise.sh", "data/mode.json", "data/link.json", "data/renamed.json",
])
def test_code_and_mode_changes_cannot_inherit_a_pass(tmp_path, monkeypatch, path):
    monkeypatch.chdir(tmp_path)
    git("init", "-q")
    Path("app.py").write_text("pass")
    previous = commit()
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.name == "link.json":
        p.symlink_to("../app.py")
    elif p.name == "renamed.json":
        Path("app.py").rename(p)
    else:
        p.write_text("changed")
        if p.name == "mode.json":
            p.chmod(0o755)
    assert not proof.same_code(previous, commit())


@pytest.fixture
def steps():
    wf = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
    job = wf["jobs"]["test"]
    assert job["permissions"] == {"contents": "read", "actions": "read"}
    assert wf["jobs"]["check"]["needs"] == "test"
    assert not job.get("if") and not job.get("continue-on-error")
    assert all(not s.get("continue-on-error") for s in job["steps"])
    return {s["id"]: s for s in job["steps"] if "id" in s}


def test_dispatch_and_release_branches(steps):
    assert list(steps) == ["proof", "safety", "full", "tested"]
    assert steps["proof"]["if"] == (
        "github.event_name == 'workflow_dispatch' && inputs.test_ping != true && github.ref == 'refs/heads/main'")
    assert steps["proof"]["run"] == "python scripts/scan_revision.py"
    assert steps["safety"]["if"] == "steps.proof.outputs.scan_only == 'true'"
    assert steps["safety"]["run"] == "bash scripts/test_scan.sh"
    assert steps["full"]["if"] == "steps.proof.outputs.scan_only != 'true'"
    assert "python -m pytest tests -q" in steps["full"]["run"]
    assert "node tests/signup_bar_browser_test.mjs" in steps["full"]["run"]
    assert "if" not in steps["tested"]


@pytest.mark.parametrize("choice,evidence,safety,full,expected", [
    ("true", "success", "success", "skipped", True),
    ("true", "success", "failure", "skipped", False),
    ("true", "success", "skipped", "success", False),
    ("true", "failure", "success", "skipped", False),
    ("false", "success", "skipped", "success", True),
    ("", "skipped", "skipped", "success", True),
    ("", "skipped", "skipped", "failure", False),
    ("false", "success", "success", "skipped", False),
])
def test_record_sha_only_after_success(steps, tmp_path, choice, evidence, safety, full, expected):
    script = steps["tested"]["run"]
    for name, result in [("proof.outputs.scan_only", choice), ("proof.outcome", evidence),
                         ("safety.outcome", safety), ("full.outcome", full)]:
        script = script.replace("$" + "{{ steps." + name + " }}", result)
    log = tmp_path / "results"
    result = subprocess.run(["bash", "-e", "-c", script], cwd=ROOT, env={**os.environ, "GITHUB_OUTPUT": str(log)})
    assert (result.returncode == 0) == expected
    assert log.exists() == expected
    if expected:
        assert log.read_text().strip() == "tested_sha=" + git("rev-parse", "HEAD")


def test_safety_command_propagates_failure_and_excludes_page_suites():
    result = subprocess.run(["bash", "-c", 'python() { printf "%s\\n" "$@"; return 9; }; source scripts/test_scan.sh'],
                            cwd=ROOT, text=True, capture_output=True)
    assert result.returncode == 9
    args = result.stdout.splitlines()
    assert args[:3] == ["-m", "pytest", "-q"]
    assert {"tests/test_shop_scan.py", "tests/test_robots_forbidden.py", "tests/test_stock_checkpoint.py",
            "tests/test_unknown_gap_events.py", "tests/test_alert_catalog_guard.py",
            "tests/test_sdw03_tested_revision.py", "tests/test_inventory_snapshot.py::SnapshotTests"} <= set(args)
    assert all(a.startswith("tests/test_") and (ROOT / a.split("::")[0]).is_file() for a in args[3:])
    assert "tests/test_inventory_snapshot.py" not in args
    assert "tests/test_just_restocked_safari_layout.py" not in args
    if (ROOT / "scripts/feed_integrity.py").exists():
        assert "tests/test_feed_integrity.py" in args
    if "def classify_shopify_listing(" in (ROOT / "scripts/checker.py").read_text():
        assert "tests/test_invalid_shop_observations.py" in args
