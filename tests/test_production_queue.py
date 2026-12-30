"""A new stock check must not displace a waiting Pages publication, or vice versa."""
from pathlib import Path

import pytest
import yaml


WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


@pytest.mark.parametrize("name", ["check-and-deploy.yml", "cloudflare-pages.yml"])
def test_production_runs_queue_without_replacing_each_other(name):
    workflow = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    concurrency = workflow["concurrency"]
    # The arriving workflow controls whether it replaces an existing pending run.
    assert concurrency["group"] == "sdw-production-publish"
    assert concurrency["cancel-in-progress"] is False
    assert concurrency.get("queue", "single") == "max"
