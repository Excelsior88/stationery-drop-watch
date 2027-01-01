"""No retailer calls, notifications or production state."""
import copy
from pathlib import Path
import subprocess

import pytest
import yaml

from scripts import retailer_coverage as coverage

ROOT = Path(__file__).resolve().parents[1]


def rows(size, sid="shop"):
    return [dict(store_id=sid, url=f"https://shop.example/products/example?variant={i}",
                 status="sold_out") for i in range(size)]


def compare(before, after):
    return coverage.compare({"products": before}, {"products": after})


@pytest.mark.parametrize("count,total,warn", [(1, 2, False), (2, 10, False), (3, 31, False),
                                             (3, 30, True), (5, 500, True), (1, 1, True)])
def test_common_listing_thresholds_and_recovery(count, total, warn):
    before = rows(total)
    after = [dict(r, status="unknown") for r in before[:count]] + before[count:]
    assert bool(compare(before, after)) == warn
    assert not compare(after, before)
    assert not compare(after, after)


def test_distributed_losses_and_simultaneous_recovery():
    old = [r for i in range(20) for r in rows(3, str(i))]
    new = [dict(r, status="unknown") if i % 3 == 0 else r for i, r in enumerate(old)]
    assert len(compare(old, new)["lost coverage"]) == 20
    before = [dict(r, status="unknown") if i < 5 else r for i, r in enumerate(rows(10))]
    after = [dict(r, status="unknown") if i >= 5 else r for i, r in enumerate(rows(10))]
    assert compare(before, after)["lost coverage"]["shop"] == 5


@pytest.mark.parametrize("fields,label", [
    ({"error": "Shopify product handle mismatch"}, "product mismatch"),
    ({"error": "variant 42 no longer on this product"}, "variant mismatch"),
    ({"error": "variant 123 does not match the listing URL"}, "variant mismatch"),
    ({"error": "variant ID missing or invalid"}, "variant mismatch"),
    ({"gone_confirmed": True}, "confirmed removal"),
    ({"robots_paused": True}, "shop pause"),
])
def test_new_reasons_even_if_already_unknown(fields, label):
    before = rows(2)
    before[0].update(status="unknown")
    after = [dict(before[0], **fields), before[1]]
    assert compare(before, after) == {label: {"shop": 1}}
    assert not compare(after, after)


def test_normal_restock_new_items_delisting_hidden_and_sibling_are_silent():
    before = rows(9)
    after = [dict(before[0], status="in_stock"), dict(before[1], status="preorder"),
             dict(before[2], status="unknown", hidden=True, error="Shopify product handle mismatch"),
             dict(before[3], status="unknown", url="new")]
    assert not compare(before, after)


def test_aggregate_only_both_feeds_no_state_changes_or_untrusted_output(capsys):
    before = {"products": rows(6, "private\n::notice::injection")}
    after = {"products": [dict(r, status="unknown", error="Shopify product handle mismatch")
                           for r in before["products"]]}
    original = copy.deepcopy((before, after))
    seen = []
    def old(base, path):
        seen.append((base, path))
        return before
    coverage.monitor("base", True, load_old=old, load_new=lambda _: after)
    assert seen == [("base", "data/stock.json"), ("base", "data/inks/stock.json")]
    assert original == (before, after)
    lines = capsys.readouterr().out
    for feed in ("stock", "ink"):
        assert feed + " / product mismatch / listings=6, shops=1" in lines
    for private in ("shop.example", "private", "injection", "variant=", "Shopify"):
        assert private not in lines


def test_failed_ink_ignored_missing_baseline_and_bad_input_isolated(capsys):
    def broken(sha, path):
        if "inks/" not in path:
            raise subprocess.TimeoutExpired("private", 5)
        return {"products": rows(1)}
    coverage.monitor("base", False, load_old=broken, load_new=lambda _: pytest.fail("read failed stage"))
    assert capsys.readouterr().out.count("::warning::") == 1
    coverage.monitor("base", True, load_old=broken, load_new=lambda _: {"products": []})
    text = capsys.readouterr().out
    assert text.count("::warning::") == 2 and "private" not in text


def test_summary_is_advisory_and_uses_the_pre_checkpoint_baseline():
    wf = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
    steps = wf["jobs"]["check"]["steps"]
    window = next(s for s in steps if s.get("id") == "window")
    step = next(s for s in steps if "retailer_coverage.py" in s.get("run", ""))
    ink = next(s for s in steps if s.get("id") == "ink")
    assert steps.index(window) < steps.index(ink) < steps.index(step)
    assert steps.index(step) < next(i for i,s in enumerate(steps) if s.get("id") == "massblock")
    assert "observation_base=$(git rev-parse HEAD)" in window["run"]
    assert step["env"] == {"COVERAGE_BASE": "${{ steps.window.outputs.observation_base }}",
                           "INK_OUTCOME": "${{ steps.ink.outcome }}"}
    assert step["continue-on-error"] is True
    assert "github.event_name == 'workflow_dispatch'" in step["if"]
    assert "inputs.test_ping != true" in step["if"]
