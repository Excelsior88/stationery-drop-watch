"""Exercise the shared upload shell steps with external commands stubbed."""
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
WF = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
STEPS = {s.get("name"): s for s in WF["jobs"]["check"]["steps"]}


def test_bad_ink_never_reaches_shared_build():
    names = list(STEPS)
    restore = "Discard blocked ink before any publication"
    assert names.index("Skip publish when most checks failed") < names.index(restore) < names.index("Ping stock restocks")
    assert "steps.sync.outputs.skip_publish != 'true'" in STEPS[restore]["if"]
    failed = "Restore prior ink observations on failure"
    assert "steps.ink.outcome == 'failure'" in STEPS[failed]["if"]
    assert names.index(failed) < names.index(restore)
    assert "steps.sync.outputs.skip_publish != 'true'" in STEPS[failed]["if"]
    assert "steps.massblock.outputs.blocked != 'false'" in STEPS[restore]["if"]
    for name in (restore, failed):
        assert "git restore --source=HEAD --worktree -- data/inks/" in STEPS[name]["run"]
        assert "SDW_INK_CARRIED=1" in STEPS[name]["run"]
    ink = STEPS["Ping ink restocks"]
    success = "steps.stockpublish.outcome == 'success' && steps.stockpublish.outputs.published == 'true'"
    assert f"!({success})" in STEPS["Prepare ink restock site"]["if"]
    assert f"(({success}) || (steps.inkpublish.outcome == 'success' && steps.inkpublish.outputs.published == 'true'))" in ink["if"]
    assert "steps.inkearly.outcome == 'success' && steps.inkearly.outputs.found == 'true'" in ink["if"]
    assert "steps.massblock.outputs.blocked == 'false'" in ink["if"]


@pytest.mark.parametrize("uploaded,visible,builds,sends", [
    ("true", True, 0, 1), ("true", False, 0, 0), ("", True, 1, 1), ("", False, 1, 0),
])
def test_ink_reuses_only_a_completed_upload_but_always_checks_live(tmp_path, uploaded, visible, builds, sends):
    # No real git, network, deploy or webhook commands can run in this fixture.
    steps = ["Collect early ink restocks"]
    if uploaded != "true":
        steps += ["Prepare ink restock site", "Publish ink restock site"]
    steps += ["Ping ink restocks"]
    log = tmp_path / "log"
    stage = tmp_path / "tmp"
    stage.mkdir()
    stub = """
python() {
    echo "$*" >> "$LOG"
    case "$*" in
        *"--only ink"*) echo 1 ;;
        *"--live-ready ink"*) test "$VISIBLE" = "yes" ;;
    esac
}
bash() { :; }
git() { echo local; }
mktemp() { echo "$STAGE"; }
mkdir() { :; }
cp() { :; }
mv() { :; }
npx() { echo "fake upload" >> "$LOG"; }
"""
    env = dict(PATH=str(tmp_path), LOG=str(log), STAGE=str(stage), WEBHOOK_CONFIGURED="true",
               VISIBLE="yes" if visible else "no", DROP_WEBHOOK_URL="fixture", DROP_WEBHOOK_KEY="fixture",
               CLOUDFLARE_API_TOKEN="fixture", CLOUDFLARE_ACCOUNT_ID="fixture", GITHUB_OUTPUT=str(tmp_path / "out"))
    env["SOURCE_SHA"] = "fixture"
    for step in steps:
        subprocess.run(["/bin/bash", "-e", "-c", stub + STEPS[step]["run"]], cwd=tmp_path, env=env, check=True)
    outputs = (tmp_path / "out").read_text()
    assert "found=true" in outputs
    assert ("published=true" in outputs) == bool(builds)
    assert ("sent=true" in outputs) == bool(sends)
    calls = log.read_text()
    assert calls.count("fake upload") == builds
    assert calls.count("build_site.py") == builds
    assert calls.count("--live-ready ink") == 1
    assert calls.count("deliver_webhook.py") == sends


def test_early_stock_upload_requires_matching_fallback_ink_and_history(tmp_path, monkeypatch):
    import require_fresh_pages_artifact as guard
    from test_publication_guards import STOCK, INK
    # The early upload only has the build files, without build-source metadata.
    live = {"/data/inks/stock.json": INK, "/data/inks/changes.json": []}
    for relative, value in {**live, "/data/stock.json": STOCK}.items():
        path = tmp_path / relative[1:]
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(json.dumps(value))
    monkeypatch.setenv("SDW_INK_CARRIED", "1")
    guard.older_than_live(tmp_path, live_stock=STOCK, fetch=live.__getitem__)
    live["/data/inks/changes.json"] = [{"to": "preorder"}]
    with pytest.raises(guard.DeployRefused):
        guard.older_than_live(tmp_path, live_stock=STOCK, fetch=live.__getitem__)
