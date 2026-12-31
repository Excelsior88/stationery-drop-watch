"""Check the deployed timer contract without a Cloudflare account or token."""
from pathlib import Path
import subprocess
import tomllib


ROOT = Path(__file__).resolve().parents[1]


def test_alarm_timer_is_private_and_independent_of_checker():
    infra = ROOT / "infra"
    worker = tomllib.loads((infra / "publication-alarm-trigger/wrangler.toml").read_text())
    checker = tomllib.loads((infra / "checker-trigger/wrangler.toml").read_text())
    assert worker["name"] == "sdw-publication-alarm-trigger" != checker["name"]
    assert worker["main"] == "worker.mjs"
    assert worker["workers_dev"] is False and worker["preview_urls"] is False
    assert worker.keys().isdisjoint({"route", "routes", "vars", "services"})
    assert worker["observability"]["enabled"] is True
    assert worker["triggers"] == {"crons": ["2,12,22,32,42,52 * * * *"]}
    assert checker["triggers"]["crons"] == ["17,47 * * * *"]


def test_alarm_worker_runtime_supports_redirect_error():
    # Node's mocked fetch accepts redirect="error" even if Workers would reject the request.
    worker = tomllib.loads((ROOT / "infra/publication-alarm-trigger/wrangler.toml").read_text())
    flags = worker.get("compatibility_flags", [])
    assert "no_fetch_redirect_error" not in flags
    assert worker["compatibility_date"] >= "2026-12-22" or "fetch_redirect_error" in flags


def test_alarm_worker_offline():
    subprocess.run(["node", "--test", "tests/publication_alarm_trigger.test.mjs"],
                   cwd=ROOT, check=True, timeout=30)
