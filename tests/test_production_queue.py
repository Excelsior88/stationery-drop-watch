"""The full run, including publication, must have exactly one production lock."""
from pathlib import Path
import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def test_production_runs_queue_without_replacing_each_other():
    workflow = yaml.safe_load((WORKFLOWS / "check-and-deploy.yml").read_text())
    concurrency = workflow["concurrency"]
    assert concurrency["group"] == "sdw-production-publish"
    assert concurrency["cancel-in-progress"] is False
    assert concurrency.get("queue", "single") == "max"
    call = workflow["jobs"]["publish"]
    assert call["uses"] == "./.github/workflows/cloudflare-pages.yml"
    assert call["needs"] == ["test", "check"]
    assert "concurrency" not in call
    pages = yaml.load((WORKFLOWS / "cloudflare-pages.yml").read_text(), Loader=yaml.BaseLoader)
    assert list(pages["on"]) == ["workflow_call"]
    assert "concurrency" not in pages and "concurrency" not in pages["jobs"]["deploy"]
