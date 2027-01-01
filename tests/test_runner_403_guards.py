"""Dec 11, 2026 runner HTTP 403: don't claim Inkvent is out of stock, and don't publish a mass failure."""
import html as htmllib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site
import mass_block_guard as guard

INKVENT = (site.INKVENT_CAL, site.INKVENT_TEAL)


def visible(doc):
    main = re.search(r"<main.*?</main>", doc, re.S).group(0)
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>", "", main, flags=re.S)))


class InkventUnknownWordingTests(unittest.TestCase):
    def controlled_rows(self):
        rows = [dict(ink_id=ink, store_id=sid, store=sid, label="Mittens", status="sold_out",
                     url=f"https://example.test/{sid}/{ink}")
                for ink in INKVENT for sid in ("atlas", "dromgooles", "penboutique", "goldspot")]
        self.enterContext(patch.object(site, "INK_ROWS", rows))
        self.enterContext(patch.object(site, "INK_RETIRED", {}))
        return rows

    def test_current_data_still_names_the_shops_we_could_read(self):
        cal = [r for r in site.INK_ROWS if r["ink_id"] == site.INKVENT_CAL
               and r["ink_id"] not in site.INK_RETIRED]
        shops = {r["store_id"] for r in cal}
        buy = {r["store_id"] for r in cal if r["status"] in site.BUYABLE}
        checked = {r["store_id"] for r in cal if r["status"] != "unknown"}
        _, doc = site.build_inkvent()
        if buy:
            self.assertIn(f"<strong>{len(buy)} of {len(shops)}</strong>", doc)
            self.assertNotIn("couldn't check any of the", doc)
        elif checked and len(checked) != len(shops):
            self.assertIn(f"none of the {len(checked)} shops we could check", doc)
        elif not checked and shops:
            self.assertIn(site._inkvent_could_not_check(len(shops)), doc)
            site.check_none_claim("where-to-buy-diamine-inkvent-2026/", doc)

    def test_all_unknown_passes_check_none_claim(self):
        rows = self.controlled_rows()
        for row in rows:
            row["status"] = "unknown"
        n_cal = len({r["store_id"] for r in rows if r["ink_id"] == site.INKVENT_CAL})
        n_teal = len({r["store_id"] for r in rows if r["ink_id"] == site.INKVENT_TEAL})
        fname, doc = site.build_inkvent()
        site.check_none_claim(fname, doc)
        text = visible(doc)
        self.assertIn(f"couldn't check any of the {n_cal} shops this run, so availability is unknown", text)
        self.assertIn(f"couldn't check any of the {n_teal} shops this run, so availability is unknown", text)
        self.assertEqual(text.count("couldn't check any of the"), 3)  # summary calendar, summary teal, FAQ
        self.assertNotIn("none of the", text)
        self.assertNotIn("sold out at 0 of", text)
        self.assertNotIn("available at 0", text)
        self.assertNotIn("at least one in stock at", text)
        self.assertIsNone(site._NONE_CLAIM.search(doc))

    def test_partial_unknown_counts_only_shops_we_could_check(self):
        cal = [r for r in self.controlled_rows() if r["ink_id"] == site.INKVENT_CAL]
        shops = sorted({r["store_id"] for r in cal})
        self.assertGreaterEqual(len(shops), 2)
        unknown = set(shops[: len(shops) // 2])
        for row in cal:
            row["status"] = "unknown" if row["store_id"] in unknown else "sold_out"
        checked = len(shops) - len(unknown)
        fname, doc = site.build_inkvent()
        site.check_none_claim(fname, doc)
        text = visible(doc)
        self.assertIn(f"none of the {checked} shops we could check had it in stock or on preorder", text)
        self.assertNotIn(f"none of the {len(shops)} shops we check had it", text)
        self.assertNotIn(f"any of the {len(shops)} shops", text)
        self.assertIn("sold out at", text)  # some shops were actually read as sold out


class MassBlockGuardTests(unittest.TestCase):
    def test_dec11_full_block_trips(self):
        blocked, message = guard.decide(1343, 1478, 353, 353)
        self.assertTrue(blocked)
        self.assertIn("1343/1478", message)
        self.assertIn("353/353", message)
        self.assertIn("exceeds 50%", message)
        self.assertIn("exceeds 80%", message)
        self.assertIn("Skipping rebuild, commit, and deploy", message)

    def test_boundaries_and_one_shop(self):
        self.assertFalse(guard.over_half(739, 1478))   # exactly half of the catalog
        self.assertTrue(guard.over_half(740, 1478))
        self.assertFalse(guard.over_eighty(282, 353))  # 282/353 is under 80%
        self.assertTrue(guard.over_eighty(283, 353))
        self.assertFalse(guard.decide(216, 1478, 98, 353)[0])  # largest stock shop and largest ink shop
        self.assertFalse(guard.decide(0, 1478, 11, 353)[0])    # a healthy stock run, a few ink misses
        self.assertTrue(guard.decide(0, 1478, 353, 353)[0])    # ink fully blocked, stock fine
        self.assertTrue(guard.decide(1343, 1478, 11, 353)[0])  # stock blocked, ink fine
        self.assertTrue(guard.decide(0, 0, 0, 0)[0])
        self.assertTrue(guard.decide(0, 10, 0, 0)[0])
        self.assertTrue(guard.decide(0, 0, 0, 10)[0])

    def test_stock_line_alone_ignores_ink(self):
        clear, message = guard.stock_hold(20, 40)  # small catalog at exactly half
        self.assertFalse(clear)
        self.assertIn("20/40", message)
        self.assertIn("can be alerted", message)
        held, held_message = guard.stock_hold(740, 1478)
        self.assertTrue(held)
        self.assertIn("exceeds 50%", held_message)
        self.assertIn("Not pinging stock restocks", held_message)
        self.assertTrue(guard.stock_hold(0, 0)[0])

    def test_partial_outage_holds_each_feed_independently_then_recovers(self):
        for stock, ink in ((1435, 142), (1435, 8), (92, 142)):
            with self.subTest(stock=stock, ink=ink):
                held, message = guard.decide(stock, 3800, ink, 468)
                self.assertTrue(held)
                self.assertEqual(guard.stock_hold(stock, 3800)[0], stock == 1435)
                if stock == 1435:
                    self.assertIn("exceeds 30%", message)
                if ink == 142:
                    self.assertIn("exceeds 25%", message)
        self.assertFalse(guard.decide(92, 3800, 8, 468)[0])
        self.assertFalse(guard.decide(331 + 92, 3800, 90 + 8, 468)[0])

    def test_partial_boundaries_and_absolute_floor(self):
        self.assertFalse(guard.decide(1140, 3800, 117, 468)[0])
        self.assertTrue(guard.decide(1141, 3800, 117, 468)[0])
        self.assertTrue(guard.decide(1140, 3800, 118, 468)[0])
        self.assertFalse(guard.decide(99, 300, 99, 300)[0])
        self.assertTrue(guard.decide(100, 300, 0, 300)[0])
        self.assertTrue(guard.decide(0, 300, 100, 300)[0])
        self.assertTrue(guard.decide(21, 40, 0, 5)[0])
        self.assertTrue(guard.decide(0, 40, 5, 5)[0])

    def test_script_exits_zero_and_writes_the_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            stock, ink = tmp / "stock.json", tmp / "ink.json"
            stock.write_text(json.dumps({"products": [{"status": "unknown"}] * 3 + [{"status": "sold_out"}]}))
            ink.write_text(json.dumps({"products": [{"status": "in_stock"}]}))
            out = tmp / "github_output"
            env = os.environ.copy()
            env["GITHUB_OUTPUT"] = str(out)
            blocked_run = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "mass_block_guard.py"), str(stock), str(ink)],
                env=env, capture_output=True, text=True)
            self.assertEqual(blocked_run.returncode, 0, blocked_run.stderr)
            self.assertIn("::warning::", blocked_run.stdout)
            self.assertIn("3/4 stock listings unknown", blocked_run.stdout)
            self.assertIn("blocked=true", out.read_text())

            out.write_text("")
            stock.write_text(json.dumps({"products": [{"status": "in_stock"}] * 10 + [{"status": "unknown"}]}))
            clear_run = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "mass_block_guard.py"), str(stock), str(ink)],
                env=env, capture_output=True, text=True)
            self.assertEqual(clear_run.returncode, 0, clear_run.stderr)
            self.assertNotIn("::warning::", clear_run.stdout)
            self.assertIn("blocked=false", out.read_text())

            out.write_text("")
            ink.write_text(json.dumps({"products": [{"status": "unknown"}] * 5}))
            stock_only = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "mass_block_guard.py"), "--stock-only", str(stock)],
                env=env, capture_output=True, text=True)
            self.assertEqual(stock_only.returncode, 0, stock_only.stderr)
            self.assertIn("blocked=false", out.read_text())
            self.assertNotIn("::warning::", stock_only.stdout)
            out.write_text("")
            both = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "mass_block_guard.py"), str(stock), str(ink)],
                env=env, capture_output=True, text=True)
            self.assertEqual(both.returncode, 0, both.stderr)
            self.assertIn("blocked=true", out.read_text())
            self.assertIn("::warning::", both.stdout)

    def test_live_files_follow_the_same_rule_and_exit_zero(self):
        stock_unknown, stock_total = guard.counts(guard.STOCK)
        ink_unknown, ink_total = guard.counts(guard.INK)
        blocked, message = guard.decide(stock_unknown, stock_total, ink_unknown, ink_total)
        self.assertIn(f"{stock_unknown}/{stock_total}", message)
        self.assertIn(f"{ink_unknown}/{ink_total}", message)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "github_output"
            env = os.environ.copy()
            env["GITHUB_OUTPUT"] = str(out)
            run = subprocess.run([sys.executable, str(ROOT / "scripts" / "mass_block_guard.py")],
                                 cwd=ROOT, env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn(f"blocked={'true' if blocked else 'false'}", out.read_text())
            if blocked:
                self.assertIn("::warning::", run.stdout)
            else:
                self.assertNotIn("::warning::", run.stdout)


class WorkflowGuardTests(unittest.TestCase):
    def test_checker_skips_publish_after_a_mass_block(self):
        wf = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
        steps = wf["jobs"]["check"]["steps"]
        names = [s.get("name") or "" for s in steps]
        guard_at = names.index("Skip publish when most checks failed")
        self.assertLess(names.index("Run ink checker"), guard_at)
        self.assertLess(guard_at, names.index("Build site"))
        step = steps[guard_at]
        self.assertEqual(step["id"], "massblock")
        self.assertIn("python scripts/mass_block_guard.py", step["run"])
        publish = (
            "Build site",
            "Collect new in-stock changes",
            "Commit data changes (skip timestamp-only updates)",
            "Ping drop-alert webhook",
            "IndexNow page fingerprints",
        )
        for name in publish:
            found = next(s for s in steps if s.get("name") == name)
            self.assertIn("steps.massblock.outputs.blocked != 'true'", found["if"], name)
            self.assertIn("success()", found["if"], name)
        for step in steps:
            uses = step.get("uses") or ""
            if uses.startswith("actions/configure-pages") or uses.startswith("actions/upload-pages-artifact"):
                self.assertIn("steps.massblock.outputs.blocked != 'true'", step["if"])

    def test_push_rebuilds_from_committed_data_without_a_scrape_or_alert(self):
        text = (ROOT / ".github/workflows/check-and-deploy.yml").read_text()
        wf = yaml.safe_load(text)
        self.assertIn('paths-ignore: ["data/**"]', text)
        self.assertIn("GITHUB_TOKEN", text)
        self.assertIn("does not start on: push", text)
        steps = wf["jobs"]["check"]["steps"]

        def named(name):
            return next(s for s in steps if s.get("name") == name)

        scrape_only = (
            "Run stock checker",
            "Stock mass-block check",
            "Ping stock restocks",
            "Run ink checker",
            "Ping ink restocks",
            "Commit alerted stock when ink checks are held",
            "Collect new in-stock changes",
            "Commit data changes (skip timestamp-only updates)",
            "Ping drop-alert webhook",
            "Rebuild site if main moved during the check",
        )
        for name in scrape_only:
            self.assertIn("github.event_name != 'push'", named(name)["if"], name)
        guard_run = named("Skip publish when most checks failed")["run"]
        self.assertNotIn("push", named("Skip publish when most checks failed")["if"])
        self.assertNotIn("push", guard_run)
        self.assertEqual(guard_run.strip().splitlines()[-1], "python scripts/mass_block_guard.py")
        self.assertEqual(guard_run.count("blocked=false"), 1)
        self.assertIn("inputs.test_ping", guard_run)
        pair = named("Check the effective stock and ink pair before early stock publication")
        self.assertLess(steps.index(named("Discard blocked ink before any publication")), steps.index(pair))
        self.assertLess(steps.index(pair), steps.index(named("Collect early stock restocks")))
        self.assertEqual(pair["run"], "python scripts/mass_block_guard.py")
        self.assertIn("steps.stockblock.outputs.blocked == 'false'", pair["if"])
        self.assertIn("steps.stockpair.outputs.blocked == 'false'", named("Collect early stock restocks")["if"])
        build_if = named("Build site")["if"]
        self.assertIn("steps.massblock.outputs.blocked != 'true'", build_if)
        self.assertNotIn("!= 'push'", build_if)
        self.assertNotIn("git push", named("Build site").get("run", ""))
        self.assertNotIn("git commit", text.split("name: Build site", 1)[1].split("name: Collect new in-stock", 1)[0])

    def test_each_checker_pings_when_it_finishes_and_the_catch_up_does_not_repeat(self):
        wf = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
        steps = wf["jobs"]["check"]["steps"]
        names = [s.get("name") or "" for s in steps]

        def named(name):
            return next(s for s in steps if s.get("name") == name)

        self.assertLess(names.index("Run stock checker"), names.index("Stock mass-block check"))
        self.assertLess(names.index("Stock mass-block check"), names.index("Ping stock restocks"))
        self.assertLess(names.index("Run ink checker"), names.index("Ping stock restocks"))
        self.assertLess(names.index("Skip publish when most checks failed"), names.index("Ping stock restocks"))
        self.assertLess(names.index("Ping stock restocks"), names.index("Ping ink restocks"))
        self.assertLess(names.index("Run ink checker"), names.index("Skip publish when most checks failed"))
        self.assertLess(names.index("Skip publish when most checks failed"), names.index("Ping ink restocks"))
        self.assertLess(names.index("Ping ink restocks"), names.index("Build site"))
        self.assertLess(names.index("Build site"), names.index("Ping drop-alert webhook"))
        self.assertLess(names.index("Ping drop-alert webhook"), names.index("Send diagnostic test ping"))

        stock_block = named("Stock mass-block check")
        self.assertEqual(stock_block["id"], "stockblock")
        self.assertIn("python scripts/mass_block_guard.py --stock-only", stock_block["run"])
        self.assertNotIn("data/inks", stock_block["run"])

        stock_ping = named("Ping stock restocks")
        self.assertEqual(stock_ping["id"], "stockping")
        self.assertTrue(stock_ping.get("continue-on-error"))
        self.assertIn("steps.stockblock.outputs.blocked != 'true'", stock_ping["if"])
        self.assertIn("inputs.test_ping != true", stock_ping["if"])
        self.assertNotIn("massblock", stock_ping["if"])
        stock_stages = ["Collect early stock restocks", "Prepare stock restock site",
                        "Publish stock restock site", "Ping stock restocks"]
        self.assertEqual(sorted(stock_stages, key=names.index), stock_stages)
        stock_run = "\n".join(named(n)["run"] for n in stock_stages)
        self.assertIn("--only stock", stock_run)
        self.assertIn("deliver_webhook.py --payload /tmp/stock_ping.json --fresh /tmp/stock_fresh.json", stock_run)
        self.assertLess(stock_run.index("python scripts/build_site.py"), stock_run.index("indexnow.py preserve"))
        self.assertLess(stock_run.index("indexnow.py preserve"), stock_run.index("live-guard site"))
        self.assertLess(stock_run.index("live-guard site"), stock_run.index("pages deploy"))
        self.assertLess(stock_run.index("pages deploy"), stock_run.index("--live-ready stock"))
        self.assertLess(stock_run.index("--live-ready stock"), stock_run.index("deliver_webhook.py"))
        self.assertLess(stock_run.index('"$count" = "0"'), stock_run.index("pages deploy"))
        self.assertIn("CLOUDFLARE_API_TOKEN", named("Publish stock restock site")["env"])
        self.assertIn('echo "sent=true"', stock_run)

        ink = named("Run ink checker")
        self.assertEqual(ink["id"], "ink")
        self.assertTrue(ink.get("continue-on-error"))
        self.assertIn("python scripts/ink_tracker.py check", ink["run"])

        ink_ping = named("Ping ink restocks")
        self.assertEqual(ink_ping["id"], "inkping")
        self.assertTrue(ink_ping.get("continue-on-error"))
        self.assertIn("steps.massblock.outputs.blocked == 'false'", ink_ping["if"])
        self.assertIn("steps.ink.outcome == 'success'", ink_ping["if"])
        self.assertIn("inputs.test_ping != true", ink_ping["if"])
        ink_stages = ["Collect early ink restocks", "Prepare ink restock site",
                        "Publish ink restock site", "Ping ink restocks"]
        self.assertEqual(sorted(ink_stages, key=names.index), ink_stages)
        ink_run = "\n".join(named(n)["run"] for n in ink_stages)
        self.assertIn("--only ink", ink_run)
        self.assertIn("deliver_webhook.py --payload /tmp/ink_ping.json --fresh /tmp/ink_fresh.json", ink_run)
        self.assertLess(ink_run.index("python scripts/build_site.py"), ink_run.index("indexnow.py preserve"))
        self.assertLess(ink_run.index("indexnow.py preserve"), ink_run.index("live-guard site"))
        self.assertLess(ink_run.index("live-guard site"), ink_run.index("pages deploy"))
        self.assertLess(ink_run.index("pages deploy"), ink_run.index("--live-ready ink"))
        self.assertLess(ink_run.index("--live-ready ink"), ink_run.index("deliver_webhook.py"))

        collect = named("Collect new in-stock changes")
        self.assertIn("--exclude /tmp/pinged_restocks.json", collect["run"])

        keep = named("Commit alerted stock when ink checks are held")
        self.assertEqual(keep["id"], "stockkeep")
        self.assertIn("steps.massblock.outputs.blocked == 'true'", keep["if"])
        self.assertIn("steps.stockblock.outputs.blocked != 'true'", keep["if"])
        self.assertIn("steps.stockping.outputs.sent == 'true'", keep["if"])
        self.assertIn("git checkout HEAD -- data/inks", keep["run"])
        self.assertNotIn("build_site.py", keep["run"])
        self.assertNotIn("git add data/inks", keep["run"])
        self.assertNotIn("git add data/ site/", keep["run"])
        self.assertIn("git add data/stock.json data/changes.json", keep["run"])

    def test_deploy_leaves_the_live_site_when_no_artifact_was_uploaded(self):
        text = (ROOT / ".github/workflows/cloudflare-pages.yml").read_text()
        self.assertNotIn("continue-on-error", text)
        wf = yaml.safe_load(text)
        steps = wf["jobs"]["deploy"]["steps"]
        self.assertIn("inputs.artifact_id != ''", wf["jobs"]["deploy"]["if"])
        checker = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
        publish = checker["jobs"]["publish"]
        self.assertIn("needs.check.outputs.artifact_id != ''", publish["if"])
        self.assertEqual(publish["with"]["artifact_id"], "${{ needs.check.outputs.artifact_id }}")
        self.assertEqual(checker["jobs"]["check"]["outputs"]["artifact_id"], "${{ steps.bundle.outputs.artifact_id }}")
        download = next(s for s in steps if s.get("uses", "").startswith("actions/download-artifact@"))
        self.assertEqual(download["with"]["artifact-ids"], "${{ inputs.artifact_id }}")


if __name__ == "__main__":
    unittest.main()
