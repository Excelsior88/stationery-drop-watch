"""No real shop traffic. Exercise the actual host clock and both product readers."""
from collections import defaultdict
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import checker as c
import ink_tracker as ink
import shop_scan as scan


def store(name, count=1):
    url = f"https://{name}.example"
    return dict(name=name, id=name, platform="shopify", url=url,
                products=[dict(label=str(i), type="book", url=f"{url}/products/{i}") for i in range(count)])


def listing(s):
    return dict(store_id=s["id"], ink_id="blue", ink="Blue", brand="Test",
                hidden=False, url=s["url"] + "/products/ink")


def test_real_catalog_is_covered_once():
    cfg, shops, by, _, skip = ink.plan()
    ordered = scan.schedule(shops.values(), by)
    ids = [s["id"] for s in ordered]
    assert len(ids) == len(set(ids))
    assert set(ids) == {sid for sid, s in shops.items()
                        if sid not in skip and s["platform"] in {"shopify", "hobonichi"}}
    assert set(by) <= set(ids)
    assert ids[0] == "1101"
    work = [scan.pages(s, by.get(s["id"], [])) for s in ordered[1:]]
    assert work == sorted(work, reverse=True)
    assert len({c.store_host_base(s) for s in ordered}) == len(ids)


def test_schedule_deduplicates_variants_and_rejects_aliases():
    a, b = store("a"), store("b", 3)
    a["products"] *= 8
    assert scan.schedule([a, b, dict(a, link_only=True)], {}) == [b, a]
    with pytest.raises(ValueError, match="duplicate shop"):
        scan.schedule([a, dict(b, url="https://www.a.example")], {})
    with pytest.raises(ValueError, match="does not belong"):
        scan.schedule([a], {"a": [listing(b)]})


def test_published_contract():
    assert c.DELAY == 2.5 and c.TIMEOUT == 25
    assert c.UA == ("Mozilla/5.0 (compatible; StationeryDropWatch/0.1; Agent/StationeryDropWatch; "
                    "restock tracker; +https://stationerydropwatch.com/; contact: admin@stationerydropwatch.com)")
    workflows = ROOT / ".github/workflows"
    check = yaml.safe_load((workflows / "check-and-deploy.yml").read_text())["jobs"]["check"]
    discovery = yaml.safe_load((workflows / "ink-discovery.yml").read_text())
    assert check["concurrency"] == discovery["concurrency"] == {
        "group": "sdw-retailer-checks", "cancel-in-progress": False, "queue": "max"}
    steps = {s.get("name"): s for s in check["steps"]}
    run = steps["Run stock checker"]["run"]
    assert run.count("python scripts/checker.py") == 1
    assert 'SDW_INK_STAGE="$SDW_INK_STAGE"' in run
    assert set(steps["Run stock checker"]["env"]) == {"SDW_INK_STAGE"}
    assert steps["Run stock checker"]["env"]["SDW_INK_STAGE"] == "${{ runner.temp }}/ink-scan.json"
    assert '--from-scan "$RUNNER_TEMP/ink-scan.json"' in steps["Run ink checker"]["run"]


@pytest.mark.parametrize("rules,delay", [
    ("Crawl-delay: 0.5", 2.5), ("Crawl-delay: 4.5", 4.5),
    ("Request-rate: 3/30", 10), ("Crawl-delay: 9\nRequest-rate: 2/12", 9),
    ("Crawl-delay: 15\nUser-agent: StationeryDropWatch/0.1\nCrawl-delay: 4", 4),
    ("Crawl-delay: 3\nUser-agent: SomeOtherBot\nCrawl-delay: 15", 3),
])
def test_minimum_and_named_rules(rules, delay):
    assert c.Robots(("User-agent: *\n" + rules).splitlines()).delay_for(c.UA) == delay


def setup_scan(monkeypatch, tmp_path, shops, by, robots="User-agent: *\nCrawl-delay: 4"):
    calls = defaultdict(list)
    clock = [100.0]
    class Session:
        def __init__(self):
            self.headers = {}

        def get(self, url, timeout):
            assert self.headers["User-Agent"] == c.UA and timeout == 25
            key, path = url.split(".example")
            calls[key + ".example"].append((clock[0], path))
            return SimpleNamespace(ok=True, status_code=200, text=robots, headers={"content-type": "application/json"},
                                   json=lambda: dict(handle=path.rsplit("/", 1)[1].removesuffix(".js"),
                                                     currency="USD", title="Blue", available=True, tags=[],
                                                     variants=[dict(available=True, id=1, price=500)]))
    monkeypatch.setattr(c, "GuardedSession", Session)
    monkeypatch.setattr(c, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda n: clock.__setitem__(0, clock[0]+n)))
    monkeypatch.setenv("SDW_ROBOTS_CACHE", str(tmp_path / "robots.json"))
    monkeypatch.setattr(ink, "plan", lambda: ({}, {s["id"]: s for s in shops}, by, {}, set()))
    monkeypatch.setattr(ink, "DATA", tmp_path / "inks")
    return calls


def test_one_clock_one_cache_and_no_network_on_fold(tmp_path, monkeypatch):
    a = store("a")
    stores = [a, dict(store("b"), link_only=True)]
    calls = setup_scan(monkeypatch, tmp_path, stores, {"a": [listing(a)]})
    stage = tmp_path / "snapshot"
    rows, hosts = scan.collect({"stores": stores}, c.now(), stage)
    assert [r["store_id"] for r in rows] == ["a"]
    assert list(calls) == [a["url"]]
    assert not (ink.DATA / "stock.json").exists()
    hosts["a"].get(a["products"][0]["url"] + ".js")
    assert ink.check(["--from-scan", str(stage)]) == 0
    assert calls[a["url"]] == [(100, "/robots.txt"), (104, "/meta.json"),
                               (108, "/products/0.js"), (112, "/products/ink.js")]
    data = json.loads((ink.DATA / "stock.json").read_text())
    assert data["products"][0]["status"] == "in_stock"
    assert json.loads((ink.DATA / "changes.json").read_text()) == []
    stage.write_text(json.dumps(dict(started=c.now(), finished=c.now(), rows=[])))
    with pytest.raises(ValueError):
        ink.check(["--from-scan", str(stage)])
    assert len(calls[a["url"]]) == 4


@pytest.mark.parametrize("rules", ["User-agent: *\nAllow: /\nUser-agent: StationeryDropWatch\nDisallow: /",
                                  "User-agent: *\nCrawl-delay: 90"])
def test_block_or_excessive_delay_stops_both_readers(tmp_path, monkeypatch, rules):
    a = store("a")
    calls = setup_scan(monkeypatch, tmp_path, [a], {"a": [listing(a)]}, rules)
    rows, _ = scan.collect({"stores": [a]}, c.now(), tmp_path / "snapshot")
    assert rows[0]["status"] == "unknown"
    assert calls[a["url"]] == [(100, "/robots.txt")]


def test_parallel_stores_stable_order_and_ink_failure(tmp_path, monkeypatch):
    a, b = store("a"), store("b", 2)
    setup_scan(monkeypatch, tmp_path, [a,b], {"a": [listing(a)]})
    both_started = threading.Barrier(2, timeout=4)
    def stock(shop, host):
        both_started.wait()
        return [shop["id"]]
    def failure(*args, **kwargs):
        raise OSError
    monkeypatch.setattr(c, "check_shopify_store", stock)
    monkeypatch.setattr(ink, "check_shop", failure)
    stage = tmp_path / "snapshot"
    stage.write_text("stale")
    rows, _ = scan.collect({"stores":[a,b]}, c.now(), stage)
    assert rows == ["a", "b"] and not stage.exists()
    with pytest.raises(FileNotFoundError):
        ink.check(["--from-scan", str(stage)])


def test_prefix_handoffs_reuse_the_paced_session_without_new_requests(tmp_path, monkeypatch):
    s = store("a", 12)
    inks = [dict(listing(s), url=s["url"] + f"/products/ink-{i}") for i in range(11)]
    calls = setup_scan(monkeypatch, tmp_path, [s], {"a": inks})
    monkeypatch.setenv("SDW_SHOP_RESULTS", str(tmp_path))
    captured = []
    original = scan.handoff

    def observe(path, started, rows):
        captured.append((path.name, len(rows)))
        original(path, started, rows)

    monkeypatch.setattr(scan, "handoff", observe)
    begin = c.now()
    rows, _ = scan.collect({"stores": [s]}, begin, tmp_path / "stage")
    assert captured == [("0.stock", 10), ("0.json", 12), ("0.ink", 10), ("0.ink", 11)]
    assert json.loads((tmp_path / "0.json").read_text()) == dict(started=begin, rows=rows)
    assert len(json.loads((tmp_path / "0.ink").read_text())["rows"]) == 11
    assert len(calls[s["url"]]) == 25  # robots, currency, 12 stock, 11 ink
    assert all(b[0] - a[0] >= 4 for a, b in zip(calls[s["url"]], calls[s["url"]][1:]))
