"""Cloudflare may publish only a fresh artifact from a successful main checker run."""
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
import datetime as dt
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import require_fresh_pages_artifact as guard  # noqa: E402

RUN_ID = "424242"
HEAD = "30f6067daa191692deec2463fc015be4333f7ecf"
STARTED = dt.datetime(2026, 11, 8, 6, 0, tzinfo=dt.timezone.utc)
UPDATED = dt.datetime(2026, 11, 8, 6, 20, tzinfo=dt.timezone.utc)


def iso(when):
    return when.isoformat()


class FreshArtifactTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def stock(self, started, finished, status="sold_out", marker="artifact"):
        return {
            "run_started": iso(started),
            "run_finished": iso(finished),
            "marker": marker,
            "products": [{
                "url": "https://shop.example/card-black",
                "status": status,
                "label": "Card Size 20th Anniversary Set",
            }],
        }

    def make_tar(self, stock, changes=None, names=None):
        tar_path = self.tmp / f"artifact-{len(list(self.tmp.glob('*.tar')))}.tar"
        with tarfile.open(tar_path, "w") as tar:
            files = {
                "index.html": b"<html>fresh</html>",
                "404.html": b"<html>missing</html>",
                "data/stock.json": json.dumps(stock).encode(),
            }
            if changes is not None:
                files["data/changes.json"] = json.dumps(changes).encode()
            if names is not None:
                files = names
            for name, payload in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
        return tar_path

    def accept(self, tar_path, out=None, **overrides):
        out = out or (self.tmp / "out")
        args = dict(event_name="workflow_run", conclusion="success", branch="main", run_id=RUN_ID,
                    head_sha=HEAD, run_started_at=iso(STARTED), run_updated_at=iso(UPDATED))
        args.update(overrides)
        return guard.accept(tar_path, out, **args)

    def test_success_publishes_the_checker_artifact_not_history(self):
        stock_started = STARTED + dt.timedelta(minutes=2)
        stock_finished = STARTED + dt.timedelta(minutes=8)
        # A historical restock says in stock. The fresh check says sold out. The artifact wins.
        tar_path = self.make_tar(
            self.stock(stock_started, stock_finished, status="sold_out"),
            changes=[{"at": "2026-11-06T23:18:18+00:00", "to": "in_stock", "from": "sold_out",
                      "url": "https://shop.example/card-black"}])
        decoy = self.tmp / "data"
        decoy.mkdir()
        (decoy / "stock.json").write_text(json.dumps(self.stock(STARTED, UPDATED, marker="checkout")))
        finished = self.accept(tar_path)
        self.assertEqual(finished, stock_finished)
        published = json.loads((self.tmp / "out" / "data" / "stock.json").read_text())
        self.assertEqual(published["marker"], "artifact")
        self.assertEqual(published["products"][0]["status"], "sold_out")
        self.assertTrue((self.tmp / "out" / "index.html").is_file())
        self.assertFalse((self.tmp / "out.partial").exists())
        self.assertEqual(json.loads((decoy / "stock.json").read_text())["marker"], "checkout")

    def test_manual_failed_and_non_main_runs_are_refused(self):
        cases = [
            dict(event_name="workflow_dispatch", conclusion="success"),
            dict(event_name="push", conclusion="success"),
            dict(conclusion="failure"),
            dict(conclusion="timed_out"),
            dict(conclusion="cancelled"),
            dict(conclusion="skipped"),
            dict(conclusion="neutral"),
            dict(conclusion=""),
            dict(branch="feature"),
            dict(run_id=""),
            dict(head_sha=""),
            dict(run_started_at="", run_created_at=""),
            dict(run_updated_at=""),
        ]
        for overrides in cases:
            with self.subTest(overrides):
                with self.assertRaises(guard.DeployRefused) as caught:
                    guard.preflight(**{
                        "event_name": "workflow_run", "conclusion": "success", "branch": "main",
                        "run_id": RUN_ID, "head_sha": HEAD,
                        "run_started_at": iso(STARTED), "run_updated_at": iso(UPDATED),
                        **overrides,
                    })
                self.assertIn("refusing deploy", str(caught.exception))

    def test_missing_corrupt_and_stale_artifacts_are_refused(self):
        fresh = self.stock(STARTED + dt.timedelta(minutes=1), STARTED + dt.timedelta(minutes=4))
        stale = self.stock(STARTED - dt.timedelta(days=2), STARTED - dt.timedelta(days=2) + dt.timedelta(minutes=5))
        future = self.stock(UPDATED + dt.timedelta(hours=2), UPDATED + dt.timedelta(hours=3))
        outside = self.stock(STARTED - dt.timedelta(minutes=6), STARTED - dt.timedelta(minutes=5, seconds=1))
        cases = {
            "missing tar": self.tmp / "nope.tar",
            "corrupt": self._bytes_tar(b"this is not a tar"),
            "traversal": self._traversal_tar(),
            "no index": self.make_tar(fresh, names={"404.html": b"x", "data/stock.json": json.dumps(fresh).encode()}),
            "no 404": self.make_tar(fresh, names={"index.html": b"x", "data/stock.json": json.dumps(fresh).encode()}),
            "no stock": self.make_tar(fresh, names={"index.html": b"x", "404.html": b"y"}),
            "bad json": self.make_tar(fresh, names={"index.html": b"x", "404.html": b"y", "data/stock.json": b"{"}),
            "no products": self.make_tar({**fresh, "products": []}),
            "product without status": self.make_tar({**fresh, "products": [{"url": "https://shop.example/x"}]}),
            "stale": self.make_tar(stale),
            "future": self.make_tar(future),
            "just outside the run": self.make_tar(outside),
            "just after the run": self.make_tar(self.stock(
                STARTED + dt.timedelta(minutes=1), UPDATED + guard.SKEW + dt.timedelta(seconds=1))),
        }
        for name, tar_path in cases.items():
            with self.subTest(name):
                out = self.tmp / f"out-{name.replace(' ', '-')}"
                with self.assertRaises(guard.DeployRefused) as caught:
                    self.accept(tar_path, out)
                self.assertIn("refusing deploy", str(caught.exception))
                self.assertFalse(out.exists(), name)
                self.assertFalse(Path(str(out) + ".partial").exists(), name)

    def test_skew_boundary_is_accepted(self):
        self.accept(self.make_tar(self.stock(STARTED - guard.SKEW, UPDATED + guard.SKEW)))

    def test_push_rebuild_accepts_committed_stock_from_before_the_run(self):
        stock_started = STARTED - dt.timedelta(days=3)
        stock_finished = stock_started + dt.timedelta(minutes=6)
        published = self.accept(self.make_tar(self.stock(stock_started, stock_finished)), trigger_event="push")
        self.assertEqual(published, stock_finished)
        # A scrape of that same file is still a stale artifact.
        for trigger in ("", "schedule", "workflow_dispatch"):
            with self.subTest(trigger=trigger):
                out = self.tmp / f"scrape-{trigger or 'default'}"
                with self.assertRaises(guard.DeployRefused) as caught:
                    self.accept(
                        self.make_tar(self.stock(stock_started, stock_finished)),
                        out=out, trigger_event=trigger)
                self.assertIn("outside the checker run", str(caught.exception))

    def test_push_rebuild_still_refuses_a_future_or_empty_stock_file(self):
        future = self.stock(UPDATED + dt.timedelta(hours=1), UPDATED + dt.timedelta(hours=2))
        older = self.stock(STARTED - dt.timedelta(days=1), STARTED - dt.timedelta(days=1) + dt.timedelta(minutes=4))
        cases = {
            "after the run": self.make_tar(future),
            "no products": self.make_tar({**older, "products": []}),
            "corrupt": self._bytes_tar(b"this is not a tar"),
        }
        for name, tar_path in cases.items():
            with self.subTest(name):
                out = self.tmp / f"push-{name.replace(' ', '-')}"
                with self.assertRaises(guard.DeployRefused) as caught:
                    self.accept(tar_path, out, trigger_event="push")
                self.assertIn("refusing deploy", str(caught.exception))
                self.assertFalse(out.exists(), name)

    def test_created_at_covers_a_missing_run_started_at(self):
        self.accept(
            self.make_tar(self.stock(STARTED + dt.timedelta(minutes=1), STARTED + dt.timedelta(minutes=3))),
            run_started_at="", run_created_at=iso(STARTED))

    def test_prefilled_output_directory_is_not_published(self):
        out = self.tmp / "out"
        out.mkdir()
        (out / "index.html").write_text("checked-in snapshot")
        tar_path = self.make_tar(self.stock(STARTED + dt.timedelta(minutes=1), STARTED + dt.timedelta(minutes=2)))
        with self.assertRaises(guard.DeployRefused):
            self.accept(tar_path, out)
        self.assertEqual((out / "index.html").read_text(), "checked-in snapshot")

    def test_traversal_does_not_write_outside_the_deploy_directory(self):
        tar_path = self._traversal_tar()
        outside = self.tmp / "outside.txt"
        with self.assertRaises(guard.DeployRefused) as caught:
            self.accept(tar_path)
        self.assertIn("escapes", str(caught.exception))
        self.assertFalse(outside.exists())

    def test_cli_preflight_and_accept(self):
        script = ROOT / "scripts" / "require_fresh_pages_artifact.py"
        env = os.environ.copy()
        env.update(DEPLOY_EVENT="workflow_dispatch", DEPLOY_CONCLUSION="", DEPLOY_BRANCH="",
                   DEPLOY_RUN_ID="", DEPLOY_HEAD_SHA="", DEPLOY_RUN_STARTED_AT="", DEPLOY_RUN_UPDATED_AT="")
        refused = subprocess.run([sys.executable, str(script), "preflight"], cwd=self.tmp, env=env,
                                 capture_output=True, text=True)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("manual dispatch", refused.stderr)

        stock_finished = STARTED + dt.timedelta(minutes=3)
        tar_path = self.make_tar(self.stock(STARTED + dt.timedelta(minutes=1), stock_finished))
        # A checked-in snapshot beside the command must not become the publish directory.
        snapshot = self.tmp / "site"
        snapshot.mkdir()
        (snapshot / "index.html").write_text("stale site")
        (self.tmp / "data").mkdir()
        (self.tmp / "data" / "stock.json").write_text('{"marker":"checkout"}')
        env.update(DEPLOY_EVENT="workflow_run", DEPLOY_CONCLUSION="success", DEPLOY_BRANCH="main",
                   DEPLOY_RUN_ID=RUN_ID, DEPLOY_HEAD_SHA=HEAD,
                   DEPLOY_RUN_STARTED_AT=iso(STARTED), DEPLOY_RUN_UPDATED_AT=iso(UPDATED))
        accepted = subprocess.run([sys.executable, str(script), "accept", str(tar_path), str(self.tmp / "out")],
                                  cwd=self.tmp, env=env, capture_output=True, text=True)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual((snapshot / "index.html").read_text(), "stale site")
        self.assertIn(b"fresh", (self.tmp / "out" / "index.html").read_bytes())
        self.assertEqual(json.loads((self.tmp / "out" / "data" / "stock.json").read_text())["marker"], "artifact")

    def test_worker_owns_the_only_half_hour_checker_schedule(self):
        workflows = ROOT / ".github/workflows"
        source = (workflows / "check-and-deploy.yml").read_text()
        triggers = yaml.load(source, Loader=yaml.BaseLoader)["on"]
        self.assertNotIn("schedule", triggers)
        self.assertIn("test_ping", triggers["workflow_dispatch"]["inputs"])
        self.assertEqual(triggers["push"]["branches"], ["main"])
        self.assertEqual(triggers["push"]["paths-ignore"], ["data/**"])

        worker = ROOT / "infra/checker-trigger"
        config = tomllib.loads((worker / "wrangler.toml").read_text())
        self.assertEqual(config["triggers"]["crons"], ["17,47 * * * *"])
        code = (worker / config["main"]).read_text()
        self.assertIn('const WORKFLOW = "check-and-deploy.yml"', code)
        self.assertIn('JSON.stringify({ ref: "main" })', code)

    def test_workflow_cannot_fall_back_to_checked_in_stock(self):
        workflow = (ROOT / ".github" / "workflows" / "cloudflare-pages.yml").read_text()
        checker = (ROOT / ".github" / "workflows" / "check-and-deploy.yml").read_text()
        self.assertIn("inputs.result == 'success'", workflow)
        self.assertNotIn("!= 'cancelled'", workflow)
        self.assertNotIn("build_site.py", workflow)
        self.assertNotIn("continue-on-error", workflow)
        self.assertNotIn("Build site from main", workflow)
        self.assertNotIn("cp -r site", workflow)
        self.assertNotIn("github.sha", workflow)
        self.assertIn("require_fresh_pages_artifact.py preflight", workflow)
        self.assertIn("require_fresh_pages_artifact.py accept artifact/artifact.tar out", workflow)
        self.assertIn("DEPLOY_TRIGGER: ${{ github.event_name }}", workflow)
        self.assertIn("artifact-ids: ${{ inputs.artifact_id }}", workflow)
        self.assertNotIn("github.event.workflow_run", workflow)
        self.assertNotIn("run-id: ${{", workflow)
        self.assertIn("python scripts/checker.py", checker)
        self.assertNotIn("checked-in data/stock.json", (ROOT / "scripts" / "require_fresh_pages_artifact.py").read_text())

    # Dec 16, 2026: checker run 49958000491 started on 1ce3165, PR #261 (2dde778) deployed, then the
    # run's artifact put the old code back. An artifact built before a code commit must not deploy.
    def _commit(self, sha, message, author="Excelsior88"):
        return {"sha": sha, "commit": {"message": message, "author": {"name": author}}}

    def _compare(self, *commits, status="ahead"):
        return {"status": status, "total_commits": len(commits), "commits": list(commits)}

    def test_newer_code_commit_on_main_supersedes_the_artifact(self):
        pr = self._commit("2dde7782a2c360c03dea9bcba82f6ffe03fc783c",
                          "Make See inside spreads readable (#261)", author="Excelsior88")
        files = {pr["sha"]: ["scripts/build_site.py", "site/shop/inside/a.jpg"]}
        newer = guard.newer_code_commits(self._compare(pr), files.__getitem__)
        self.assertEqual(len(newer), 1)
        self.assertTrue(newer[0].startswith("2dde778"))

    def test_data_commits_still_deploy(self):
        stock = self._commit("a" * 40, "data: stock update 2026-12-17T02:32Z", author="drop-watch-bot")
        ink = self._commit("b" * 40, "data: ink discovery 2026-12-17T03:00Z", author="drop-watch-bot")
        data_only = self._commit("c" * 40, "Fix a stock row by hand")

        generated = {
            stock["sha"]: ["data/stock.json", "site/index.html", "site/data/stock.json", "site/sitemap.xml"],
            ink["sha"]: ["data/inks/discovery.json", "data/inks/new_finds.json"],
            data_only["sha"]: ["data/stock.json"],
        }

        self.assertEqual(guard.newer_code_commits(self._compare(stock, ink, data_only), generated.__getitem__), [])
        self.assertEqual(guard.newer_code_commits(self._compare(status="identical"), generated.__getitem__), [])

    def test_bot_identity_alone_is_not_a_data_commit(self):
        merge = self._commit("d" * 40, "Merge main; keep the new template", author="drop-watch-bot")
        newer = guard.newer_code_commits(self._compare(merge), lambda sha: ["scripts/build_site.py"])
        self.assertEqual(len(newer), 1)
        disguised = self._commit("e" * 40, "data: stock update 2026-12-28T05:20Z", author="drop-watch-bot")
        newer = guard.newer_code_commits(
            self._compare(disguised), lambda sha: ["data/stock.json", "scripts/build_site.py"])
        self.assertEqual(len(newer), 1)
        functions = self._commit("f" * 40, "data: stock update 2026-12-28T05:21Z", author="drop-watch-bot")
        newer = guard.newer_code_commits(
            self._compare(functions), lambda sha: ["data/stock.json", "site/functions/api/subscribe.js"])
        self.assertEqual(len(newer), 1)

    def test_empty_files_and_renamed_code_are_not_data_commits(self):
        empty = self._commit("1" * 40, "data: stock update 2026-12-28T05:22Z", author="drop-watch-bot")
        newer = guard.newer_code_commits(self._compare(empty), lambda sha: [])
        self.assertEqual(len(newer), 1)
        self.assertFalse(guard.is_data_commit(empty, []))
        renamed = self._commit("2" * 40, "Rename a helper", author="Excelsior88")
        # GitHub reports the new name in filename and the old code path in previous_filename.
        newer = guard.newer_code_commits(
            self._compare(renamed),
            lambda sha: ["data/stock.json", "scripts/build_site.py"])
        self.assertEqual(len(newer), 1)
        self.assertFalse(guard.is_data_commit(renamed, ["site/index.html", "site/functions/_middleware.js"]))

    def test_source_not_on_main_or_unchecked_history_is_refused(self):
        for compare in (self._compare(status="diverged"), self._compare(status="behind"),
                        {"status": "ahead", "total_commits": 300, "commits": []}):
            with self.subTest(compare=compare["status"]):
                with self.assertRaises(guard.DeployRefused):
                    guard.newer_code_commits(compare, lambda sha: [])

    def test_current_reads_the_artifact_source_and_falls_back_to_head_sha(self):
        out = self.tmp / "out"
        (out / "data").mkdir(parents=True)
        built = "e" * 40
        (out / "data" / "build-source.json").write_text(json.dumps({"sha": built, "tested_sha": built}))
        seen = []
        source, newer = guard.current(out, HEAD, compare_fn=lambda sha: seen.append(sha) or self._compare(status="identical"),
                                      files_fn=lambda sha: [])
        self.assertEqual((source, newer, seen), (built, [], [built]))
        bare = self.tmp / "bare"
        bare.mkdir()
        source, _ = guard.current(bare, HEAD, compare_fn=lambda sha: self._compare(status="identical"), files_fn=list)
        self.assertEqual(source, HEAD)
        (out / "data" / "build-source.json").write_text("{")
        with self.assertRaises(guard.DeployRefused):
            guard.current(out, HEAD, compare_fn=lambda sha: self._compare(status="identical"), files_fn=list)
        with self.assertRaises(guard.DeployRefused):
            guard.current(bare, "", compare_fn=lambda sha: self._compare(status="identical"), files_fn=list)

    def test_untested_code_on_the_artifact_is_refused(self):
        out = self.tmp / "out"
        (out / "data").mkdir(parents=True)
        tested = "a" * 40
        built = "b" * 40
        (out / "data" / "build-source.json").write_text(json.dumps({"sha": built, "tested_sha": tested}))
        code = self._commit(built, "Ship a template that this run never tested")
        files = {built: ["scripts/build_site.py"]}
        tested_sha, source, newer = guard.untested_artifact_code(
            out, HEAD, files_fn=files.__getitem__,
            range_compare_fn=lambda base, tip: self._compare(code))
        self.assertEqual((tested_sha, source), (tested, built))
        self.assertEqual(len(newer), 1)
        data = self._commit("c" * 40, "data: stock update 2026-12-28T05:00Z", author="drop-watch-bot")
        (out / "data" / "build-source.json").write_text(json.dumps({"sha": data["sha"], "tested_sha": tested}))
        _, _, newer = guard.untested_artifact_code(
            out, HEAD, files_fn=lambda sha: ["data/stock.json", "site/index.html"],
            range_compare_fn=lambda base, tip: self._compare(data))
        self.assertEqual(newer, [])
        (out / "data" / "build-source.json").write_text(json.dumps({"sha": built}))
        with self.assertRaises(guard.DeployRefused) as caught:
            guard.untested_artifact_code(out, HEAD, range_compare_fn=lambda base, tip: self._compare(status="identical"))
        self.assertIn("tested commit sha", str(caught.exception))

    def test_cli_current_refuses_manual_dispatch(self):
        script = ROOT / "scripts" / "require_fresh_pages_artifact.py"
        env = os.environ.copy()
        env.update(DEPLOY_EVENT="workflow_dispatch", DEPLOY_HEAD_SHA=HEAD)
        refused = subprocess.run([sys.executable, str(script), "current", str(self.tmp)], cwd=self.tmp, env=env,
                                 capture_output=True, text=True)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("manual dispatch", refused.stderr)

    def test_workflows_record_and_check_the_build_source(self):
        workflow = (ROOT / ".github" / "workflows" / "cloudflare-pages.yml").read_text()
        checker = (ROOT / ".github" / "workflows" / "check-and-deploy.yml").read_text()
        self.assertIn("require_fresh_pages_artifact.py current out", workflow)
        self.assertLess(workflow.index("require_fresh_pages_artifact.py current out"),
                        workflow.index("pages deploy out"))
        self.assertEqual(workflow.count("steps.current.outputs.superseded == 'false'"), 3)
        self.assertIn("site/data/build-source.json", checker)
        self.assertIn("tested_sha", checker)
        self.assertLess(checker.index("site/data/build-source.json"), checker.index("upload-pages-artifact"))
        # The full-scan publishers catch up first. The checkpoint instead
        # requires an exact match, both before saving and immediately before upload.
        self.assertEqual(checker.count("bash scripts/catch_up_to_main.sh"), 2)
        self.assertEqual(checker.count("pages deploy out"), 3)
        checkpoint = (ROOT / "scripts/checkpoint_commit.sh").read_text()
        self.assertLess(checkpoint.index('require_tested_code.py check "$TESTED_SHA" origin/main'),
                        checkpoint.index("git push origin HEAD:main"))
        self.assertIn('"$base" != "$(git rev-parse origin/main)"', checkpoint)
        self.assertLess(checker.index("bash scripts/checkpoint_commit.sh save"),
                        checker.index("git ls-remote origin refs/heads/main"))
        self.assertLess(checker.index("git ls-remote origin refs/heads/main"),
                        checker.index("pages deploy out"))
        self.assertIn("require_tested_code.py check", checker)

    def _bytes_tar(self, payload):
        path = self.tmp / "corrupt.tar"
        path.write_bytes(payload)
        return path

    def _traversal_tar(self):
        path = self.tmp / "slip.tar"
        with tarfile.open(path, "w") as tar:
            payload = b"pwned"
            info = tarfile.TarInfo("../outside.txt")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        return path


if __name__ == "__main__":
    unittest.main()
