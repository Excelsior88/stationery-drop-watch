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
import checkpoint_recovery as recovery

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
    ink = dict(a, ink_id="blue", hidden=False, checked_at=AT)
    plan = {"fast": [ink]}
    monkeypatch.setattr(cp.ink_tracker, "plan", lambda: ({}, {}, plan, {}, set()))
    cp.write(Path("stores.json"), stores)
    stock = dict(run_started=BEFORE, run_finished=BEFORE, products=[a, b, c])
    prior = dict(at=BEFORE, store_id="fast", store="Test", url=a["url"], label=a["label"],
                 **{"from": "in_stock", "to": "sold_out"})
    cp.STOCK.parent.mkdir()
    cp.write(cp.STOCK, stock)
    Path("data/inks").mkdir()
    cp.write(Path("data/inks/stock.json"), {"products": [dict(ink, checked_at=BEFORE)]})
    cp.write(cp.HISTORY, [prior])
    cp.write(cp.PENDING, {"events": []})
    scan = tmp_path / "stock-scan"
    (scan / "shops").mkdir(parents=True)
    cp.write(scan / "shops/0.ink", dict(started=START, rows=[ink]))
    (scan / "data").mkdir()
    batch = dict(started=START, rows=[dict(a, status="in_stock", checked_at=AT),
                                    dict(b, status="preorder", checked_at=AT)])
    public = {"/data/stock.json": site.public_stock(stock, stores), "/data/changes.json": [prior]}
    public.update({recovery.BUILD: {"sha": "a"*40, "tested_sha": "a"*40},
                   "/data/inks/stock.json": {"products": [dict(c, ink_id="blue")]},
                   "/data/inks/changes.json": []})
    return SimpleNamespace(scan=scan, fast=fast, stock=stock, prev={r["url"]: r for r in [a,b,c]},
                           public=public, batch=batch, stores=stores, plan=plan)


def offer(f):
    batch = cp.candidates(f.fast, f.batch, f.prev, NOW)
    cp.write(f.scan / "shops/0.json", f.batch)
    cp.write(f.scan / "proof.json", {"started": START})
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
    monkeypatch.setattr(shop_scan.ink_tracker, "check_shop", lambda *args, **kw: f.plan["fast"])
    monkeypatch.setattr(shop_scan.checker, "Host", lambda *a: SimpleNamespace(robots_paused=False, delay=2.5))
    calls = []

    def check(store, host, *, progress):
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
        "scan", "checkpoint", "checkpointstage", "checkpointsave", "checkpointpublish", "checkpointping"]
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
    failed = [dict(listing(i, "slow"), status="unknown", checked_at=AT) for i in range(3)]
    f.stores["stores"][1] = shop("slow", failed)
    cp.write(Path("stores.json"), f.stores)
    cp.write(f.scan / "shops/0.json", f.batch)
    cp.write(f.scan / "shops/1.json", dict(started=START, rows=failed))
    clock = [0]
    assert not cp.collect(f.scan, clock=lambda: clock[0], sleep=lambda n: clock.__setitem__(0, clock[0]+n))
    assert clock[0] == cp.WINDOW_SECONDS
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


def test_late_shop_collapse_cannot_follow_an_early_save(fixture, monkeypatch):
    # At t=0 every completed observation looks perfect. The slow shop can
    # still sink the whole pass at t=10, after the original five-second wait.
    f = fixture
    failed = [dict(listing(i, "slow"), status="unknown", checked_at=AT) for i in range(3)]
    f.stores["stores"][1] = shop("slow", failed)
    cp.write(Path("stores.json"), f.stores)
    cp.write(f.scan / "shops/0.json", f.batch)
    before = [p.read_bytes() for p in (cp.STOCK, cp.HISTORY, cp.PENDING)]
    t = [0]

    def tick(n):
        t[0] += n
        if t[0] == 10:
            cp.write(f.scan / "shops/1.json", dict(started=START, rows=failed))
        if t[0] == 12:
            (f.scan / "exit").write_text("0")

    assert not cp.collect(f.scan, clock=lambda: t[0], sleep=tick)
    assert t[0] == 12
    assert not (f.scan / "proof.json").exists()
    (f.scan / "exit").unlink()
    offer(f)
    with pytest.raises(cp.DeployRefused):
        cp.prepare(f.scan, fetch=f.public.__getitem__)
    assert before == [p.read_bytes() for p in (cp.STOCK, cp.HISTORY, cp.PENDING)]


def test_ink_coverage_delays_batch_until_full_guard_is_irreversible(fixture, monkeypatch):
    f = fixture
    (f.scan / "shops/0.ink").unlink()  # replace the one-ink plan with five slow-shop inks
    ink = [dict(listing(i, "slow"), ink_id=f"ink{i}", checked_at=AT, hidden=i == 4) for i in range(5)]
    plan = {"slow": ink}
    monkeypatch.setattr(cp.ink_tracker, "plan", lambda: ({}, {}, plan, {}, set()))
    cp.write(f.scan / "shops/0.json", f.batch)
    t = [0]

    def tick(n):
        t[0] += n
        if t[0] == 8:
            cp.write(f.scan / "shops/1.ink", dict(started=START, rows=ink[:1]))

    # One known ink is necessary and sufficient even if the other four fail.
    assert len(cp.collect(f.scan, clock=lambda: t[0], sleep=tick)) == 2
    assert t[0] == 8
    assert not cp.guard.decide(1, 3, 4, 5)[0]
    assert cp.guard.decide(1, 3, 5, 5)[0]
    for row in ink[1:]:
        row["status"] = "unknown"
    cp.write(f.scan / "shops/1.ink", dict(started=START, rows=ink))
    assert cp.coverage(f.scan, f.stores["stores"], plan, START)


def test_progress_never_nominates_an_alert_or_counts_twice(fixture):
    f = fixture
    cp.write(f.scan / "shops/0.stock", f.batch)
    t = [0]
    assert not cp.collect(f.scan, clock=lambda: t[0], sleep=lambda n: t.__setitem__(0, t[0]+n))
    cp.write(f.scan / "shops/0.json", f.batch)
    slow = [dict(listing(i, "slow"), checked_at=AT) for i in range(4)]
    f.stores["stores"][1] = shop("slow", slow)
    # Both files for the fast shop represent the same two listings.
    assert not cp.coverage(f.scan, f.stores["stores"], f.plan, START)
    cp.write(f.scan / "shops/1.stock", dict(started=START, rows=slow[:1]))
    assert cp.coverage(f.scan, f.stores["stores"], f.plan, START)  # 3/6 exactly
    assert not cp.coverage(f.scan, f.stores["stores"], {}, START)
    for bad in (dict(slow[0], robots_paused=True), dict(slow[0], status="unknown")):
        cp.write(f.scan / "shops/1.stock", dict(started=START, rows=[bad]))
        assert not cp.coverage(f.scan, f.stores["stores"], f.plan, START)
    for wrong in (dict(started=BEFORE, rows=slow), dict(started=START, rows=slow[::-1]),
                  dict(started=START, rows=[slow[0]] * 5)):
        cp.write(f.scan / "shops/1.stock", wrong)
        with pytest.raises(cp.DeployRefused):
            cp.coverage(f.scan, f.stores["stores"], f.plan, START)


def test_partial_limits_apply_to_worst_case_checkpoint_coverage(fixture):
    scan = fixture.scan
    rows = [dict(listing(i), checked_at=AT) for i in range(400)]
    inks = [dict(r, ink_id=f"ink{i}", hidden=False) for i, r in enumerate(rows)]
    shops = [shop("fast", rows)]
    for stock_known, ink_known, safe in ((279, 300, False), (280, 299, False), (280, 300, True)):
        cp.write(scan / "shops/0.stock", dict(started=START, rows=rows[:stock_known]))
        cp.write(scan / "shops/0.ink", dict(started=START, rows=inks[:ink_known]))
        assert cp.coverage(scan, shops, {"fast": inks}, START) is safe


@pytest.mark.parametrize("feed", ["stock", "ink"])
def test_checkpoint_cannot_republish_degraded_base(fixture, feed):
    f = fixture
    offer(f)
    rows = [dict(listing(i), status="unknown" if i < 125 else "sold_out") for i in range(400)]
    if feed == "stock":
        f.stock["products"] = rows
        cp.write(cp.STOCK, f.stock)
        f.public["/data/stock.json"] = site.public_stock(f.stock, f.stores)
    else:
        cp.write(Path("data/inks/stock.json"), {"products": rows})
    assert not cp.collect(f.scan, clock=lambda: pytest.fail("must refuse before polling"))
    with pytest.raises(cp.DeployRefused, match="checkpoint base"):
        cp.prepare(f.scan, fetch=f.public.__getitem__)
    assert cp.read(cp.PENDING) == {"events": []}


def test_proof_bound_for_all_remaining_statuses():
    for total in range(1, 21):
        for known in range(total + 1):
            for line in (cp.guard.over_half, cp.guard.over_eighty):
                if not line(total-known, total):
                    assert all(not line(n, total) for n in range(total-known + 1))


def test_stale_checkpoint_is_never_used_for_a_new_one_or_a_push(fixture):
    f = fixture
    save(f)
    assert not cp.collect(f.scan)
    assert "checkpoint_shops" in STEPS["Start from the latest main"]["run"]
    assert "skip_publish=true" in STEPS["Start from the latest main"]["run"].split("checkpoint_shops")[1]


def test_step_refuses_webhook_if_worker_dies_while_waiting(tmp_path):
    scan = tmp_path / "stock-scan"
    scan.mkdir()
    log = tmp_path / "commands"
    stub = """
python() {
    echo "$*" >> "$LOG"
    case "$*" in
      *"--live-ready stock"*) echo 1 > "$RUNNER_TEMP/stock-scan/exit" ;;
    esac
}
"""
    step = STEPS["Notify only for verified live checkpoint events"]
    p = subprocess.run(["/bin/bash", "-e", "-c", stub + step["run"]], cwd=tmp_path,
                       env=dict(PATH=str(tmp_path), LOG=str(log), RUNNER_TEMP=str(tmp_path),
                                DROP_WEBHOOK_URL="dummy", DROP_WEBHOOK_KEY="dummy"))
    assert p.returncode != 0
    assert "--live-ready" in log.read_text() and "deliver_webhook" not in log.read_text()


PREFIX = "SDW checkpoint 123/1"
OLD_ID, NEW_ID = "11111111-1111-4111-a111-111111111111", "22222222-2222-4222-b222-222222222222"
OLD, NEW, TESTED = "a"*40, "b"*40, "c"*40


def deployment(identifier, sha, message="normal upload"):
    return {"environment": "production", "id": identifier, "latest_stage": {"status": "success"},
            "deployment_trigger": {"metadata": {"branch": "main", "commit_hash": sha, "commit_message": message}}}


class Pages:
    """A fake Pages control plane and an independent simulated CDN."""
    def __init__(self, f):
        self.old = self.active = deployment(OLD_ID, OLD)
        self.before = copy.deepcopy(f.public)
        self.public = copy.deepcopy(f.public)
        self.posts = []
        self.delayed = 0

    def api(self, path="", method="GET"):
        if method == "POST":
            assert path == f"/deployments/{OLD_ID}/rollback"
            self.posts.append(path)
            self.active = self.old
            if not self.delayed:
                self.public = self.before
            return self.old
        if path:
            assert path == f"/deployments/{OLD_ID}"
            return self.old
        return {"canonical_deployment": self.active, "name": recovery.PROJECT, "production_branch": "main"}

    def read(self, path):
        if self.posts and self.delayed:
            self.delayed -= 1
            if self.delayed == 0:
                self.public = self.before
        return self.public[path]

    def upload(self):
        expected = list(recovery.snapshot(self.before.__getitem__))
        msg = recovery.pin(PREFIX, NEW, expected, api=self.api, read=self.read)
        self.active = deployment(NEW_ID, NEW, msg)
        self.public[recovery.BUILD] = dict(sha=NEW, tested_sha=TESTED, stock_checkpoint=True, attempt=PREFIX)
        self.public["/data/stock.json"]["products"][0]["status"] = "in_stock"
        self.public["/data/changes.json"].append({"at": AT})

    def recover(self):
        return recovery.recover(PREFIX, TESTED, api=self.api, read=self.read, sleep=lambda _: None)


@pytest.mark.parametrize("failure", ["crash", "deadline", "join_mismatch", "massblock"])
@pytest.mark.parametrize("ack", [True, False])
def test_failed_pass_restores_last_complete_deployment_without_touching_ids(fixture, failure, ack):
    f = fixture
    pages = Pages(f)
    events = [e for e, _ in save(f)]
    pages.upload()
    if ack:
        doc = delivery.load_pending(cp.PENDING)
        delivery.drop_pending(doc, events)
        delivery.save_pending(doc, cp.PENDING)
    evidence = [p.read_bytes() for p in (cp.STOCK, cp.HISTORY, cp.PENDING)]
    if failure == "massblock":
        assert cp.guard.decide(3, 4, 0, 5)[0]
    else:
        if failure == "crash":
            (f.scan / "exit").write_text("1")
        elif failure == "deadline":
            (f.scan / "deadline").write_text("0")
        else:
            complete(f, [])
        with pytest.raises((SystemExit, ValueError)):
            cp.finish(f.scan)
    pages.delayed = 7
    assert pages.recover()
    assert pages.public == f.public and len(pages.posts) == 1
    assert not pages.recover() and len(pages.posts) == 1
    assert evidence == [p.read_bytes() for p in (cp.STOCK, cp.HISTORY, cp.PENDING)]
    assert delivery.pending_changes(cp.PENDING) == ([] if ack else events)


@pytest.mark.parametrize("change", ["full", "other_attempt", "different_sha", "wrong_target",
                                    "wrong_build", "unconfirmed", "preview", "newer_during_check"])
def test_never_roll_back_an_unrelated_publication(fixture, change):
    pages = Pages(fixture)
    pages.upload()
    if change == "full":
        pages.public[recovery.BUILD] = dict(sha=NEW, tested_sha=TESTED)
        pages.active = deployment(NEW_ID, NEW)
        assert not pages.recover()
    elif change == "other_attempt":
        assert not recovery.recover("SDW checkpoint 123/2", TESTED, api=pages.api, read=pages.read)
    else:
        if change == "different_sha":
            pages.active["deployment_trigger"]["metadata"]["commit_hash"] = "e"*40
        elif change == "wrong_target":
            pages.old = deployment(OLD_ID, "d"*40)
        elif change == "wrong_build":
            pages.public[recovery.BUILD]["tested_sha"] = OLD
        elif change == "unconfirmed":
            pages.active["latest_stage"]["status"] = "failure"
        elif change == "preview":
            pages.old["environment"] = "preview"
        elif change == "newer_during_check":
            def supersede(path):
                pages.active = deployment(NEW_ID, NEW)
                return pages.public[path]
            pages.read = supersede
        with pytest.raises(recovery.DeployRefused):
            pages.recover()
    assert not pages.posts


def test_ambiguous_rollback_response_never_retries(fixture):
    pages = Pages(fixture)
    pages.upload()
    api = pages.api

    def ambiguous(path="", method="GET"):
        result = api(path, method)
        if method == "POST":
            raise recovery.DeployRefused("timeout")
        return result

    pages.api = ambiguous
    with pytest.raises(recovery.DeployRefused, match="timeout"):
        pages.recover()
    assert len(pages.posts) == 1


def test_snapshot_must_match_before_arming_and_after_restoration(fixture):
    pages = Pages(fixture)
    expected = list(recovery.snapshot(pages.read))
    pages.public["/data/inks/changes.json"].append({"at": AT})
    with pytest.raises(recovery.DeployRefused):
        recovery.pin(PREFIX, NEW, expected, api=pages.api, read=pages.read)
    pages.public = copy.deepcopy(fixture.public)
    pages.upload()
    pages.before["/data/changes.json"].clear()
    with pytest.raises(recovery.DeployRefused, match="confirm restoration"):
        pages.recover()
    assert len(pages.posts) == 1


def test_recovery_is_an_independent_restricted_job():
    job = WF["jobs"]["recover"]
    assert job["needs"] == ["test", "check", "publish"]
    assert job["permissions"] == {"contents": "read"}
    assert job["steps"][0]["with"]["persist-credentials"] is False
    for cond in ("!cancelled()", "github.ref == 'refs/heads/main'", "inputs.test_ping != true",
                 "github.repository == 'Excelsior88/stationery-drop-watch'", "needs.test.result == 'success'",
                 "github.event_name == 'workflow_dispatch'", "needs.check.result == 'failure'",
                 "needs.check.outputs.checkpoint_attempted == 'true'"):
        assert cond in job["if"]
    assert set(job["steps"][1]["env"]) == {"TESTED_SHA", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"}
    assert job["steps"][1]["run"] == "python3 scripts/checkpoint_recovery.py recover"
    upload = STEPS["Upload the committed stock checkpoint"]["run"]
    assert upload.index("checkpoint_recovery.py pin") < upload.index("git ls-remote") < upload.index("pages deploy")
    assert '--commit-message="$marker"' in upload
    assert "attempted=true" in upload


def test_missing_metadata_cannot_hide_an_active_checkpoint(fixture):
    pages = Pages(fixture)
    pages.upload()
    pages.active["deployment_trigger"]["metadata"].pop("commit_message")
    with pytest.raises(cp.DeployRefused, match="metadata"):
        pages.recover()
    assert not pages.posts


@pytest.mark.parametrize("context", [
    {"GITHUB_REF": "refs/heads/feature"}, {"GITHUB_REPOSITORY": "other/repo"},
    {"GITHUB_WORKFLOW": "Unexpected"}, {"GITHUB_EVENT_NAME": "push"}, {"TESTED_SHA": OLD},
])
def test_no_recovery_outside_tested_dispatch(context, monkeypatch):
    env = dict(GITHUB_REPOSITORY="Excelsior88/stationery-drop-watch", GITHUB_REF="refs/heads/main",
               GITHUB_WORKFLOW="Check stock and deploy site", GITHUB_EVENT_NAME="workflow_dispatch",
               GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="1", TESTED_SHA=TESTED, GITHUB_SHA=TESTED)
    for k, v in {**env, **context}.items():
        monkeypatch.setenv(k, v)
    with patch.object(recovery, "recover", side_effect=AssertionError):
        with pytest.raises(cp.DeployRefused, match="context"):
            recovery.main("recover")


def test_api_scope_and_response_redaction(monkeypatch):
    account = "a"*32
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", account)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "fixture-token")
    with patch.object(recovery.urllib.request, "build_opener") as build:
        client = build.return_value
        client.open.side_effect = OSError("fixture-token")
        with pytest.raises(cp.DeployRefused) as exc:
            recovery.pages("/deployments/" + OLD_ID + "/rollback", "POST")
        assert "fixture-token" not in str(exc.value)
        assert client.open.call_count == 1
        request = client.open.call_args.args[0]
        assert request.method == "POST"
        assert request.full_url == (f"https://api.cloudflare.com/client/v4/accounts/{account}/pages/"
                                    f"projects/stationery-drop-watch/deployments/{OLD_ID}/rollback")
        assert request.get_header("Authorization") == "Bearer fixture-token"
        assert build.call_args.args[0].redirect_request(None, None, 301, None, {}, "https://other.invalid") is None


@pytest.mark.parametrize("old_name", ["Leuchtturm1917 US", "Leuchtturm1917 US (official)"])
def test_checkpoint_compares_published_shop_names_without_rewriting_history(fixture, old_name):
    f = fixture
    original = dict(cp.read(cp.HISTORY)[0], store=old_name, private_note="private")
    cp.write(cp.HISTORY, [original])
    f.public["/data/changes.json"][0]["store"] = "Leuchtturm1917 (official)"
    pairs = save(f)
    assert cp.read(cp.HISTORY) == [original] + [event for event, _ in pairs]
    assert cp.read(f.scan / "fresh.json") == [event for event, _ in pairs]
    assert len(delivery.pending_changes(cp.PENDING)) == len(pairs) == 2


@pytest.mark.parametrize("field, value", [
    ("store", "Leuchtturm1917 US"), ("store_id", "another-shop"),
    ("at", START), ("to", "preorder"), ("url", "https://fast.example/item?variant=4"),
])
def test_checkpoint_never_normalizes_or_trusts_different_remote_history(fixture, field, value):
    f = fixture
    original = dict(cp.read(cp.HISTORY)[0], store="Leuchtturm1917 US")
    cp.write(cp.HISTORY, [original])
    f.public["/data/changes.json"][0].update(store="Leuchtturm1917 (official)")
    f.public["/data/changes.json"][0][field] = value
    offer(f)
    with pytest.raises(cp.DeployRefused, match="differs from live"):
        cp.prepare(f.scan, fetch=f.public.__getitem__)
    assert cp.read(cp.HISTORY) == [original]
    assert cp.read(cp.STOCK) == f.stock
    assert not delivery.pending_changes(cp.PENDING)
    assert not (f.scan / "fresh.json").exists()
