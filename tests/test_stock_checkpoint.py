"""Run the stock checkpoint offline, with no Cloudflare, retailer or webhook traffic."""
import copy
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site
import checker
import deliver_webhook as delivery
import new_in_stock as alerts
import shop_scan
import stock_checkpoint as cp

START = "2026-12-30T21:52:19+00:00"
AT = "2026-12-30T21:52:23+00:00"
BEFORE = "2026-12-30T21:25:00+00:00"
NOW = cp.instant(AT) + dt.timedelta(seconds=1)
END = "2026-12-30T22:07:25+00:00"
WF = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
STEPS = {s["name"]: s for s in WF["jobs"]["check"]["steps"] if "name" in s}


def listing(number, sid="fast"):
    return dict(store_id=sid, store="Test", label="Bow & Tie", status="sold_out", type="Weeks",
                url=f"https://{sid}.example/item?variant={number}", checked_at=BEFORE,
                status_since=BEFORE, first_seen=BEFORE)


def shop(sid, products):
    return dict(id=sid, platform="shopify", url=f"https://{sid}.example",
                products=[dict(url=p["url"], label=p["label"]) for p in products])


@pytest.fixture()
def fixture(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    a, b, c = listing(1), listing(2), listing(3, "slow")
    fast, slow = shop("fast", [a, b]), shop("slow", [c])
    stores = {"stores": [fast, slow]}
    monkeypatch.setattr(site, "stores", stores)
    cp.write(Path("stores.json"), stores)
    stock = dict(run_started=BEFORE, run_finished=BEFORE, products=[a, b, c])
    prior = dict(at=BEFORE, store_id="fast", store="Test", url=a["url"], label=a["label"],
                 **{"from": "in_stock", "to": "sold_out"})
    cp.STOCK.parent.mkdir()
    cp.write(cp.STOCK, stock)
    cp.write(cp.HISTORY, [prior])
    cp.write(cp.PENDING, {"events": []})
    scan = tmp_path / "stock-scan"
    (scan / "shops").mkdir(parents=True)
    (scan / "data").mkdir()
    batch = dict(started=START, rows=[dict(a, status="in_stock", checked_at=AT),
                                    dict(b, status="preorder", checked_at=AT)])
    public = {"/data/stock.json": site.public_stock(stock, stores), "/data/changes.json": [prior]}
    return SimpleNamespace(scan=scan, fast=fast, stock=stock, prev={r["url"]: r for r in [a,b,c]},
                           public=public, batch=batch, stores=stores)


def offer(f):
    batch = cp.candidates(f.fast, f.batch, f.prev, NOW)
    cp.write(f.scan / "offer.json", batch)
    return batch


def save(f):
    pairs = offer(f)
    cp.prepare(f.scan, fetch=f.public.__getitem__)
    (f.scan / "saved").touch()
    return pairs


def complete(f, events):
    (f.scan / "exit").write_text("0")
    raw = cp.read(cp.STOCK)
    raw.pop("checkpoint_shops")
    raw.update(run_started=START, run_finished=END)
    cp.write(f.scan / cp.STOCK, raw)
    cp.write(f.scan / cp.HISTORY, f.public["/data/changes.json"] + events)
    cp.write(f.scan / cp.PENDING, {"events": [{"id": "worker-must-never-own-queue"}]})


def test_observed_to_batch_does_not_wait_for_slow_shop(fixture, monkeypatch):
    f = fixture
    ready, release = threading.Event(), threading.Event()
    monkeypatch.setenv("SDW_SHOP_RESULTS", str(f.scan / "shops"))
    monkeypatch.setattr(shop_scan.ink_tracker, "plan", lambda: ({}, {}, {}, {}, set()))
    monkeypatch.setattr(shop_scan.checker, "Host", lambda *a: SimpleNamespace(robots_paused=False, delay=2.5))
    calls = []

    def check(store, host):
        calls.append(store["id"])
        if store["id"] == "slow":
            ready.set()
            assert release.wait(10)
            return [listing(3, "slow")]
        return f.batch["rows"]

    monkeypatch.setattr(shop_scan.checker, "check_shopify_store", check)
    with shop_scan.ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(shop_scan.collect, f.stores, START, f.scan / "ink.json")
        try:
            assert ready.wait(5)
            with patch.object(cp, "BATCH_SECONDS", 0):
                batch = cp.collect(f.scan, sleep=lambda _: threading.Event().wait(0.01))
            assert not running.done()
            assert [event["to"] for event, _ in batch] == ["in_stock", "preorder"]
            assert len({alerts.event_id(event) for event, _ in batch}) == 2
            assert all(event["at"] == AT for event, _ in batch)
        finally:
            release.set()
        assert len(running.result()[0]) == 3
        assert sorted(calls) == ["fast", "slow"]


@pytest.mark.parametrize("case", [
    "missing", "duplicate", "link_only", "paused", "wrong_shop", "wrong_label", "future",
    "no_prior", "gone", "buyable_switch", "stale", "blocked", "partial", "catalog", "hold",
])
def test_no_speculative_alerts(fixture, case, monkeypatch):
    f = fixture
    rows = f.batch["rows"]
    if case == "missing":
        rows.clear()
    elif case == "duplicate":
        rows[1] = rows[0]
    elif case == "link_only":
        f.fast["link_only"] = True
    elif case == "paused":
        rows[1]["robots_paused"] = True
    elif case == "wrong_shop":
        rows[1]["store_id"] = "other"
    elif case == "wrong_label":
        rows[1]["label"] = "Another edition"
    elif case == "future":
        rows[1]["checked_at"] = END
    elif case == "stale":
        rows[1]["checked_at"] = BEFORE
    elif case == "no_prior":
        f.prev.clear()
    elif case == "gone":
        for old in f.prev.values():
            old.update(status="unknown", gone=True, status_before_gone="in_stock")
    elif case == "buyable_switch":
        for old in f.prev.values():
            old.update(status="preorder")
    elif case == "blocked":
        for row in rows:
            row.update(status="unknown")
    elif case == "partial":
        rows.pop()
    elif case == "catalog":
        Path("stores.json").write_text("{}")
    elif case == "hold":
        monkeypatch.setattr(alerts, "held", lambda change: True)
    assert offer(f) == []
    assert not delivery.pending_changes(cp.PENDING)


def test_checkpoint_is_only_a_delta_and_unacknowledged_event_survives(fixture):
    f = fixture
    pairs = save(f)
    events = [c for c, _ in pairs]
    snap = cp.read(cp.STOCK)
    assert snap["run_finished"] == BEFORE and snap["run_started"] == BEFORE
    assert snap["products"][2] == f.stock["products"][2]
    assert snap["products"][:2] == [r for _, r in pairs]
    assert "checkpoint_shops" not in site.public_stock(snap, f.stores)
    assert cp.read(cp.HISTORY) == f.public["/data/changes.json"] + events
    assert delivery.pending_changes(cp.PENDING) == events
    assert alerts.recheck_pending(events, cp.PENDING) == events
    # Interrupted before publication. A restarted checker sees the same status
    # and retries exactly these IDs instead of generating new ones.
    repeat = cp.candidates(f.fast, dict(f.batch, rows=[dict(r, checked_at=END) for _, r in pairs]),
                           {r["url"]:r for r in snap["products"]}, cp.instant(END))
    assert not repeat
    complete(f, events)
    cp.finish(f.scan)
    assert delivery.pending_changes(cp.PENDING) == events
    assert cp.read(cp.STOCK)["run_finished"] == END


@pytest.mark.parametrize("problem", ["status", "history", "missing", "already_pending", "exhausted"])
def test_changed_baseline_or_prior_pending_falls_back(fixture, problem):
    f = fixture
    pairs = offer(f)
    if problem == "status":
        f.public["/data/stock.json"]["products"][-1]["status"] = "coming_soon"
    elif problem == "history":
        f.public["/data/changes.json"].clear()
    elif problem == "missing":
        f.public["/data/stock.json"]["products"].pop()
    else:
        queue = delivery.hold_unsent({"events":[]}, [pairs[0][0]])
        queue["events"][0]["exhausted"] = problem == "exhausted"
        cp.write(cp.PENDING, queue)
    before = [p.read_bytes() for p in (cp.STOCK, cp.HISTORY, cp.PENDING)]
    with pytest.raises(cp.DeployRefused):
        cp.prepare(f.scan, fetch=f.public.__getitem__)
    assert before == [p.read_bytes() for p in (cp.STOCK, cp.HISTORY, cp.PENDING)]


def test_acknowledged_early_batch_never_reappears_and_other_event_survives(fixture, monkeypatch):
    f = fixture
    events = [c for c, _ in save(f)]
    seen = []

    def accept(request, timeout):
        seen.append(json.loads(request.data))
        response = SimpleNamespace(status=200)
        from contextlib import nullcontext
        return nullcontext(response)

    old = cp.read(cp.HISTORY)
    assert alerts.wait_until_live("stock", events, fetch=lambda url: f.public["/data/" + url.split("/")[-1]],
                                  timeout_s=0)
    assert not alerts.wait_until_live("stock", events, fetch=lambda url: cp.read(Path("data") / url.split("/")[-1]),
                                      timeout_s=0)
    assert delivery.deliver(alerts.webhook_body(events, AT), "https://fixture.invalid", "fake",
                            pending_path=cp.PENDING, opener=accept)[0]
    assert len(seen) == 1
    assert not delivery.pending_changes(cp.PENDING)
    other = dict(events[0], store_id="slow", url=listing(3, "slow")["url"])
    complete(f, [other] + events)
    cp.finish(f.scan)
    assert cp.read(cp.HISTORY) == old + [other]
    assert not delivery.pending_changes(cp.PENDING)
    monkeypatch.setattr(alerts, "load_changes", lambda *args: (old, cp.read(cp.HISTORY)))
    assert alerts.fresh_changes("stock", cp.PENDING) == [other]


def test_disagreement_at_join_never_replaces_durable_evidence(fixture):
    f = fixture
    save(f)
    before = cp.read(cp.HISTORY)
    complete(f, [])
    with pytest.raises(ValueError, match="reproduce"):
        cp.finish(f.scan)
    assert cp.read(cp.HISTORY) == before
    assert len(delivery.pending_changes(cp.PENDING)) == 2


def test_no_window_after_complete_scan_or_when_worker_fails(fixture):
    f = fixture
    cp.write(f.scan / "shops/0.json", f.batch)
    (f.scan / "exit").write_text("1")
    assert not cp.collect(f.scan)
    with pytest.raises(SystemExit, match="worker failed"):
        cp.finish(f.scan)


def test_workflow_credentials_and_order():
    names = list(STEPS)
    window = names[names.index("Run stock checker"):names.index("Stock mass-block check")]
    steps = [STEPS[n] for n in window]
    assert [s["id"] for s in steps if "id" in s] == [
        "checkpoint", "checkpointstage", "checkpointsave", "checkpointpublish", "checkpointping"]
    assert not steps[-1].get("continue-on-error")
    for i, step in enumerate(steps):
        cond = step["if"]
        assert "inputs.test_ping != true" in cond and "steps.sync.outputs.skip_publish != 'true'" in cond
        if i not in (0, len(steps)-1):
            assert "github.event_name == 'workflow_dispatch'" in cond
        subprocess.run(["bash","-n"], input=step["run"], text=True, check=True)
    for key, names in [("CLOUDFLARE_API_TOKEN", ["checkpointpublish"]),
                       ("DROP_WEBHOOK_KEY", ["checkpointping"]),
                       ("SDW_DMCA_PHONE", ["checkpointstage"])]:
        assert [s["id"] for s in steps if key in s.get("env",{})] == names
    ping = next(s for s in steps if s.get("id")=="checkpointping")
    assert "steps.checkpointpublish.outputs.published == 'true'" in ping["if"]
    assert ping["run"].index("--live-ready") < ping["run"].index("deliver_webhook.py")


def test_local_remote_checkpoint_then_receipt_and_new_main_refusal(fixture, monkeypatch):
    """Exercise the actual git guards with a disposable file-only origin."""
    f = fixture
    root = Path.cwd()
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("RUNNER_TEMP", str(root))
    monkeypatch.setenv("GITHUB_OUTPUT", str(root / "output"))
    Path("scripts").mkdir()
    shutil.copy(ROOT / "scripts/require_tested_code.py", "scripts")

    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    git("init", "-b", "main")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.invalid")
    git("add", "data", "scripts")
    git("commit", "-m", "initial")
    git("init", "--bare", "mock.git")
    git("remote", "add", "origin", str(root / "mock.git"))
    git("push", "origin", "HEAD:main")
    monkeypatch.setenv("TESTED_SHA", git("rev-parse", "HEAD"))
    batch = offer(f)
    cp.prepare(f.scan, fetch=f.public.__getitem__)
    helper = ["bash", str(ROOT / "scripts/checkpoint_commit.sh")]
    subprocess.run([*helper, "save"], check=True)
    stamp = git("rev-parse", "origin/main")
    assert stamp == (f.scan / "saved").read_text().strip()
    assert set(git("diff", "--name-only", "HEAD~", "HEAD").splitlines()) == {
        "data/stock.json", "data/changes.json", "data/pending-webhooks.json"}
    durable = json.loads(git("show", "origin/main:data/pending-webhooks.json"))
    assert [r["change"] for r in durable["events"]] == [e for e,_ in batch]
    delivery.drop_pending(durable, [e for e,_ in batch])
    delivery.save_pending(durable, cp.PENDING)
    subprocess.run([*helper, "receipt"], check=True)
    assert git("diff", "--name-only", "HEAD~", "origin/main") == "data/pending-webhooks.json"
    # A superseding code commit must never receive the old checkpoint.
    Path("scripts/new.py").write_text("pass")
    git("add", "scripts")
    git("commit", "-m", "new code")
    git("push", "origin", "HEAD:main")
    git("checkout", "--detach", "HEAD~")
    cp.write(cp.PENDING, {"events":[{"id":"must-not-be-pushed"}]})
    assert subprocess.run([*helper, "save"]).returncode != 0
    assert not json.loads(git("show", "origin/main:data/pending-webhooks.json"))["events"]


def test_runner_keeps_one_worker_across_steps_and_never_exports_deploy_credentials(tmp_path):
    # Run the actual shell, substituting a local checker that records its environment.
    for name in ("scripts", "data"):
        (tmp_path / name).mkdir()
    for name in ("stores.json", "inks.json"):
        (tmp_path / name).write_text("{}")
    (tmp_path / "scripts/checker.py").write_text("""
import json,os,time,pathlib
p = pathlib.Path(os.environ["SDW_SHOP_RESULTS"])
assert not any(key in os.environ for key in ("DROP_WEBHOOK_KEY", "GITHUB_TOKEN", "CLOUDFLARE_API_TOKEN"))
assert not pathlib.Path(".git").exists()
(p / "done").touch()
for _ in range(100):
    if (p / "continue").exists():
        pathlib.Path(os.environ["SDW_INK_STAGE"]).write_text("fold once")
        break
    time.sleep(0.05)
else:
    raise RuntimeError("did not overlap")
""")
    env = dict(os.environ, RUNNER_TEMP=str(tmp_path), DROP_WEBHOOK_KEY="dummy", GITHUB_TOKEN="dummy",
               CLOUDFLARE_API_TOKEN="dummy", SDW_INK_STAGE=str(tmp_path / "inks-stage"))
    subprocess.run(["bash", "-e", "-c", STEPS["Run stock checker"]["run"]],
                   cwd=tmp_path, env=env, check=True, timeout=10)
    scan = tmp_path / "stock-scan"
    def wait(path):
        for _ in range(100):
            if path.exists():
                return
            threading.Event().wait(0.05)
        pytest.fail((scan / "log").read_text())
    wait(scan / "shops/done")
    assert not (scan / "exit").exists()
    (scan / "shops/continue").touch()
    wait(scan / "exit")
    assert (scan / "exit").read_text().strip() == "0"
    assert (tmp_path / "inks-stage").read_text() == "fold once"


def test_aggregate_outage_defers_even_if_fast_shop_looks_good(fixture):
    f = fixture
    cp.write(f.scan / "shops/0.json", f.batch)
    cp.write(f.scan / "shops/1.json", dict(started=START, rows=[
        dict(listing(i, "slow"), status="unknown", checked_at=AT) for i in range(3)]))
    clock = [0]
    assert not cp.collect(f.scan, clock=lambda: clock[0], sleep=lambda n: clock.__setitem__(0, clock[0]+n))
    assert clock[0] == cp.BATCH_SECONDS
    assert not delivery.pending_changes(cp.PENDING)


def test_late_scan_falls_through_without_a_second_scan(fixture):
    t = [0]
    assert not cp.collect(fixture.scan, clock=lambda: t[0], sleep=lambda n: t.__setitem__(0, t[0]+n))
    assert t[0] == cp.WINDOW_SECONDS


def test_checkpoint_does_not_ping_when_upload_visible_but_history_missing(tmp_path):
    step = STEPS["Notify only for verified live checkpoint events"]
    run = """
python() {
    echo "$*" >> "$LOG"
    case "$*" in
        *"--live-ready stock"*) return 1 ;;
    esac
}
""" + step["run"]
    log = tmp_path / "invocations"
    child = subprocess.run(["/bin/bash","-e","-c",run], cwd=tmp_path,
                           env=dict(PATH=str(tmp_path), LOG=str(log), RUNNER_TEMP=str(tmp_path),
                                    DROP_WEBHOOK_URL="test", DROP_WEBHOOK_KEY="test"))
    assert child.returncode != 0
    assert "--live-ready stock" in log.read_text()
    assert "deliver_webhook" not in log.read_text()


def test_handoff_precedes_optional_row_processing_and_survives_spool_failure(fixture):
    f = fixture
    def finish(store, rows):
        rows[0]["finished"] = True
        return rows

    rows = f.batch["rows"]
    wrapped = shop_scan.checkpoint_writer(f.scan / "shops", f.stores["stores"], START, finish)
    assert wrapped(f.fast, rows)[0]["finished"]
    assert "finished" not in cp.read(f.scan / "shops/0.json")["rows"][0]
    failed = shop_scan.checkpoint_writer(f.scan / "absent", f.stores["stores"], START, finish)
    assert failed(f.fast, copy.deepcopy(rows))[0]["finished"]


def test_failed_webhook_keeps_id_and_attempt_at_join(fixture):
    f = fixture
    events = [c for c, _ in save(f)]

    def unavailable(req, timeout):
        raise TimeoutError("offline")

    ok, _, _ = delivery.deliver(alerts.webhook_body(events, AT), "https://fixture.invalid", "fake",
                                pending_path=cp.PENDING, opener=unavailable, sleeper=lambda _: None)
    assert not ok
    complete(f, events)
    cp.finish(f.scan)
    attempts = cp.read(cp.PENDING)["events"]
    assert all(e["attempts"] > 0 for e in attempts)
    assert [e["id"] for e in attempts] == [alerts.event_id(c) for c in events]
    assert alerts.recheck_pending(delivery.pending_changes(cp.PENDING), cp.PENDING) == [
        dict(c, id=alerts.event_id(c)) for c in events]
