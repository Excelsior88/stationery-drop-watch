"""SDW-03: publish only the code revision whose regression tests passed."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import require_tested_code as tested  # noqa: E402
import require_fresh_pages_artifact as pages  # noqa: E402

CHECKER = (ROOT / ".github/workflows/check-and-deploy.yml").read_text()
PAGES = (ROOT / ".github/workflows/cloudflare-pages.yml").read_text()
SCRIPT = ROOT / "scripts" / "require_tested_code.py"
CATCH_UP = ROOT / "scripts" / "catch_up_to_main.sh"


def git(repo, *args, check=True):
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return result.stdout.strip()


class TestedRevisionRepoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        git(self.tmp, "init", "-b", "main")
        git(self.tmp, "config", "user.name", "Excelsior88")
        git(self.tmp, "config", "user.email", "owner@example.com")
        (self.tmp / "scripts").mkdir()
        (self.tmp / "scripts" / "build_site.py").write_text("print('tested')\n")
        (self.tmp / "data").mkdir()
        (self.tmp / "data" / "stock.json").write_text('{"products":[]}\n')
        git(self.tmp, "add", "scripts/build_site.py", "data/stock.json")
        git(self.tmp, "commit", "-m", "Ship the checker")
        self.tested_sha = git(self.tmp, "rev-parse", "HEAD")

    def commit_data(self, message="data: stock update 2026-12-28T05:10Z"):
        git(self.tmp, "config", "user.name", "drop-watch-bot")
        (self.tmp / "data" / "stock.json").write_text('{"products":[{"url":"https://shop.example/x"}]}\n')
        git(self.tmp, "add", "data/stock.json")
        git(self.tmp, "commit", "-m", message)
        git(self.tmp, "config", "user.name", "Excelsior88")
        return git(self.tmp, "rev-parse", "HEAD")

    def commit_code(self, message="Ship untested template code"):
        (self.tmp / "scripts" / "build_site.py").write_text("print('untested')\n")
        git(self.tmp, "add", "scripts/build_site.py")
        git(self.tmp, "commit", "-m", message)
        return git(self.tmp, "rev-parse", "HEAD")

    def run_check(self, current="HEAD"):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "check", self.tested_sha, current],
            cwd=self.tmp, capture_output=True, text=True)

    def test_queued_run_rejects_publishing_untested_code(self):
        # A long checker run tested self.tested_sha. While it was queued, main
        # advanced to a newer code revision whose tests have not passed.
        untested = self.commit_code()
        refused = self.run_check(untested)
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertIn("untested code", refused.stderr)
        self.assertIn(untested[:7], refused.stderr)
        newer = tested.check(self.tested_sha, untested, cwd=self.tmp)
        self.assertEqual(len(newer), 1)
        self.assertTrue(newer[0].startswith(untested[:7]))

    def test_failed_newer_code_revision_is_also_rejected(self):
        failed = self.commit_code("Broken template whose regression tests failed")
        refused = self.run_check(failed)
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertIn("Broken template", refused.stderr)

    def test_stock_data_only_change_still_publishes(self):
        data_sha = self.commit_data()
        allowed = self.run_check(data_sha)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(tested.check(self.tested_sha, data_sha, cwd=self.tmp), [])

    def test_matching_tested_sha_still_publishes(self):
        allowed = self.run_check(self.tested_sha)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(tested.check(self.tested_sha, self.tested_sha, cwd=self.tmp), [])

    def test_data_then_code_is_rejected(self):
        self.commit_data()
        self.commit_code()
        refused = self.run_check()
        self.assertEqual(refused.returncode, 2, refused.stderr)

    def test_rejected_push_cannot_retime_an_already_recorded_restock(self):
        # Two runs saw sold_out at checkout. The first recorded a restock, then
        # a code merge landed before the second run could save its later time.
        def record(at):
            change = {"label": "Cousin Avec A5", "at": at, "from": "sold_out", "to": "in_stock"}
            (self.tmp / "data" / "changes.json").write_text(json.dumps([change]))
            git(self.tmp, "add", "data")
            git(self.tmp, "commit", "-m", "data: stock update")

        record("2026-12-29T16:24:42+00:00")
        latest = self.commit_code()
        git(self.tmp, "checkout", "--detach", self.tested_sha)
        record("2026-12-29T16:54:07+00:00")
        run = subprocess.run([sys.executable, str(SCRIPT), "observations", self.tested_sha, latest],
                             cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn("data/changes.json", run.stderr)

    def test_observation_guard_allows_unrelated_edits_and_protects_queue_and_ink(self):
        base = self.commit_data()
        self.commit_code()

        def check():
            return subprocess.run([sys.executable, str(SCRIPT), "observations", base, "HEAD"],
                                  cwd=self.tmp, capture_output=True, text=True)

        self.assertEqual(check().returncode, 0)
        for path in ("data/inks/changes.json", "data/inks/stock.json", "data/pending-webhooks.json"):
            with self.subTest(path=path):
                dest = self.tmp / path
                dest.parent.mkdir(exist_ok=True)
                dest.write_text("[]")
                git(self.tmp, "add", path)
                git(self.tmp, "commit", "-m", "data: update")
                refused = check()
                self.assertEqual(refused.returncode, 1)
                self.assertIn(path, refused.stderr)
                base = git(self.tmp, "rev-parse", "HEAD")

    def test_bot_data_commit_touching_code_is_rejected_by_both_guards(self):
        git(self.tmp, "config", "user.name", "drop-watch-bot")
        (self.tmp / "data" / "stock.json").write_text('{"bot": true}\n')
        (self.tmp / "scripts" / "build_site.py").write_text("print('bot touched code')\n")
        git(self.tmp, "add", "data/stock.json", "scripts/build_site.py")
        git(self.tmp, "commit", "-m", "data: stock update 2026-12-28T05:30Z")
        mixed = git(self.tmp, "rev-parse", "HEAD")
        refused = self.run_check(mixed)
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertFalse(tested.is_data_commit(mixed, cwd=self.tmp))
        commit = {"sha": mixed, "commit": {"message": "data: stock update 2026-12-28T05:30Z",
                                           "author": {"name": "drop-watch-bot"}}}
        self.assertFalse(pages.is_data_commit(commit, ["data/stock.json", "scripts/build_site.py"]))
        newer = pages.newer_code_commits(
            {"status": "ahead", "total_commits": 1, "commits": [commit]},
            lambda sha: ["data/stock.json", "scripts/build_site.py"])
        self.assertEqual(len(newer), 1)

        git(self.tmp, "config", "user.name", "drop-watch-bot")
        functions = self.tmp / "site" / "functions" / "api"
        functions.mkdir(parents=True)
        (functions / "subscribe.js").write_text("export {}\n")
        git(self.tmp, "add", "site/functions/api/subscribe.js")
        git(self.tmp, "commit", "-m", "data: stock update 2026-12-28T05:31Z")
        fn_sha = git(self.tmp, "rev-parse", "HEAD")
        refused = self.run_check(fn_sha)
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertFalse(tested.is_data_commit(fn_sha, cwd=self.tmp))
        self.assertFalse(pages.is_data_commit(commit, ["site/functions/api/subscribe.js"]))

    def test_generated_site_html_in_a_bot_commit_is_still_data(self):
        git(self.tmp, "config", "user.name", "drop-watch-bot")
        (self.tmp / "data" / "stock.json").write_text('{"generated": true}\n')
        (self.tmp / "site").mkdir(exist_ok=True)
        (self.tmp / "site" / "index.html").write_text("<html>stock</html>\n")
        git(self.tmp, "add", "data/stock.json", "site/index.html")
        git(self.tmp, "commit", "-m", "data: stock update 2026-12-28T05:32Z")
        data_sha = git(self.tmp, "rev-parse", "HEAD")
        allowed = self.run_check(data_sha)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertTrue(tested.is_data_commit(data_sha, cwd=self.tmp))

    def test_rename_of_a_code_file_is_not_data(self):
        git(self.tmp, "mv", "scripts/build_site.py", "data/build_site.py")
        git(self.tmp, "commit", "-m", "data: stock update 2026-12-28T05:34Z")
        renamed = git(self.tmp, "rev-parse", "HEAD")
        refused = self.run_check(renamed)
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertFalse(tested.is_data_commit(renamed, cwd=self.tmp))
        self.assertIn("scripts/build_site.py", tested._commit_files(renamed, cwd=self.tmp))

    def test_diverged_shas_are_rejected(self):
        git(self.tmp, "checkout", "-b", "side")
        (self.tmp / "scripts" / "build_site.py").write_text("print('side')\n")
        git(self.tmp, "add", "scripts/build_site.py")
        git(self.tmp, "commit", "-m", "Side branch code")
        side = git(self.tmp, "rev-parse", "HEAD")
        git(self.tmp, "checkout", "main")
        (self.tmp / "data" / "stock.json").write_text('{"main": true}\n')
        git(self.tmp, "add", "data/stock.json")
        git(self.tmp, "commit", "-m", "Main moved separately")
        refused = subprocess.run(
            [sys.executable, str(SCRIPT), "check", side, "HEAD"],
            cwd=self.tmp, capture_output=True, text=True)
        self.assertNotEqual(refused.returncode, 0, refused.stderr)
        self.assertIn("not an ancestor", refused.stderr)
        with self.assertRaises(tested.TestedCodeError):
            tested.check(side, "HEAD", cwd=self.tmp)
        with self.assertRaises(pages.DeployRefused):
            pages.newer_code_commits({"status": "diverged", "commits": []}, lambda sha: [])

    def test_catch_up_refuses_untested_main_and_allows_data_only_main(self):
        origin = self.tmp / "origin.git"
        subprocess.run(["git", "clone", "--bare", str(self.tmp), str(origin)], check=True,
                       capture_output=True, text=True)
        work = self.tmp / "work"
        subprocess.run(["git", "clone", str(origin), str(work)], check=True,
                       capture_output=True, text=True)
        git(work, "config", "user.name", "Excelsior88")
        git(work, "config", "user.email", "owner@example.com")
        env = os.environ.copy()
        env["TESTED_SHA"] = self.tested_sha

        # Data-only commit on origin/main: catch-up may move and keep publishing.
        data_clone = self.tmp / "data-push"
        subprocess.run(["git", "clone", str(origin), str(data_clone)], check=True,
                       capture_output=True, text=True)
        git(data_clone, "config", "user.name", "drop-watch-bot")
        git(data_clone, "config", "user.email", "bot@example.com")
        (data_clone / "data" / "stock.json").write_text('{"checked": true}\n')
        git(data_clone, "add", "data/stock.json")
        git(data_clone, "commit", "-m", "data: stock update 2026-12-28T05:11Z")
        git(data_clone, "push", "origin", "main")
        (work / "scripts").mkdir(exist_ok=True)
        shutil.copy(ROOT / "scripts" / "require_tested_code.py", work / "scripts" / "require_tested_code.py")
        (work / "scripts" / "keep_unseen_catalog_stock.py").write_text("print('stub')\n")
        shutil.copy(CATCH_UP, work / "catch_up_to_main.sh")
        # A dirty checker cannot overlay its in-flight results on another snapshot.
        (work / "data" / "stock.json").write_text('{"checked": "stale"}\n')
        conflict = subprocess.run(["bash", "catch_up_to_main.sh"], cwd=work, env=env,
                                  capture_output=True, text=True)
        self.assertEqual(conflict.returncode, 1)
        self.assertIn("data/stock.json", conflict.stderr)
        self.assertEqual(git(work, "rev-parse", "HEAD"), self.tested_sha)
        git(work, "restore", "data/stock.json")
        allowed = subprocess.run(["bash", "catch_up_to_main.sh"], cwd=work, env=env,
                                 capture_output=True, text=True)
        self.assertEqual(allowed.returncode, 0, allowed.stderr + allowed.stdout)
        self.assertEqual(git(work, "rev-parse", "HEAD"), git(data_clone, "rev-parse", "HEAD"))
        self.assertEqual(json.loads((work / "data" / "stock.json").read_text()), {"checked": True})

        # Newer untested code on origin/main: catch-up must not check it out.
        before = git(work, "rev-parse", "HEAD")
        code_clone = self.tmp / "code-push"
        subprocess.run(["git", "clone", str(origin), str(code_clone)], check=True,
                       capture_output=True, text=True)
        git(code_clone, "config", "user.name", "Excelsior88")
        git(code_clone, "config", "user.email", "owner@example.com")
        (code_clone / "scripts" / "build_site.py").write_text("print('newer untested')\n")
        git(code_clone, "add", "scripts/build_site.py")
        git(code_clone, "commit", "-m", "Untested code landed during the check")
        git(code_clone, "push", "origin", "main")
        refused = subprocess.run(["bash", "catch_up_to_main.sh"], cwd=work, env=env,
                                 capture_output=True, text=True)
        self.assertEqual(refused.returncode, 2, refused.stderr + refused.stdout)
        self.assertIn("did not pass this run's regression tests", refused.stdout)
        self.assertEqual(git(work, "rev-parse", "HEAD"), before)

    def test_catch_up_fails_closed_when_tested_sha_is_missing_or_invalid(self):
        origin = self.tmp / "origin.git"
        subprocess.run(["git", "clone", "--bare", str(self.tmp), str(origin)], check=True,
                       capture_output=True, text=True)
        work = self.tmp / "work"
        subprocess.run(["git", "clone", str(origin), str(work)], check=True,
                       capture_output=True, text=True)
        (work / "scripts").mkdir(exist_ok=True)
        shutil.copy(ROOT / "scripts" / "require_tested_code.py", work / "scripts" / "require_tested_code.py")
        shutil.copy(CATCH_UP, work / "catch_up_to_main.sh")
        before = git(work, "rev-parse", "HEAD")
        data_clone = self.tmp / "data-push"
        subprocess.run(["git", "clone", str(origin), str(data_clone)], check=True,
                       capture_output=True, text=True)
        git(data_clone, "config", "user.name", "drop-watch-bot")
        git(data_clone, "config", "user.email", "bot@example.com")
        (data_clone / "data" / "stock.json").write_text('{"later": true}\n')
        git(data_clone, "add", "data/stock.json")
        git(data_clone, "commit", "-m", "data: stock update 2026-12-28T05:33Z")
        git(data_clone, "push", "origin", "main")

        for value in ("", "not-a-sha", "ABC" + "a" * 37, self.tested_sha.upper()):
            env = os.environ.copy()
            if value:
                env["TESTED_SHA"] = value
            else:
                env.pop("TESTED_SHA", None)
            refused = subprocess.run(["bash", "catch_up_to_main.sh"], cwd=work, env=env,
                                     capture_output=True, text=True)
            self.assertNotEqual(refused.returncode, 0, value)
            self.assertIn("TESTED_SHA is missing or not a 40-character commit sha", refused.stdout)
            self.assertEqual(git(work, "rev-parse", "HEAD"), before, value)

    def test_artifact_records_and_checks_the_tested_sha(self):
        out = self.tmp / "site"
        (out / "data").mkdir(parents=True)
        (out / "data" / "build-source.json").write_text(json.dumps({
            "sha": self.tested_sha, "tested_sha": self.tested_sha}))
        matched = subprocess.run(
            [sys.executable, str(SCRIPT), "artifact", str(out)],
            cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(matched.returncode, 0, matched.stderr)
        untested = self.commit_code()
        (out / "data" / "build-source.json").write_text(json.dumps({
            "sha": untested, "tested_sha": self.tested_sha}))
        refused = subprocess.run(
            [sys.executable, str(SCRIPT), "artifact", str(out)],
            cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(refused.returncode, 2, refused.stderr)


class TestedRevisionWorkflowTests(unittest.TestCase):
    def test_regression_success_is_tied_to_the_published_sha(self):
        wf = yaml.safe_load(CHECKER)
        self.assertEqual(wf["jobs"]["test"]["outputs"]["tested_sha"],
                         "${{ steps.tested.outputs.tested_sha }}")
        self.assertEqual(wf["jobs"]["check"]["env"]["TESTED_SHA"],
                         "${{ needs.test.outputs.tested_sha }}")
        names = [step.get("name") for step in wf["jobs"]["test"]["steps"]]
        self.assertLess(names.index("Run deterministic regression tests"),
                        names.index("Record the tested revision"))
        self.assertIn("require_tested_code.py check", CHECKER)
        self.assertIn("tested_sha", CHECKER)
        self.assertIn("steps.sync.outputs.skip_publish != 'true'", CHECKER)
        self.assertIn("untested code", CHECKER)
        self.assertIn("tested SHA", PAGES)
        self.assertIn("did not pass regression tests",
                      (ROOT / "scripts" / "require_fresh_pages_artifact.py").read_text())

    def test_stale_start_skips_checkers_queue_and_commits(self):
        steps = yaml.safe_load(CHECKER)["jobs"]["check"]["steps"]
        for step in steps:
            name = step.get("name")
            if name and name not in ("Start from the latest main", "Send diagnostic test ping"):
                self.assertIn("steps.sync.outputs.skip_publish != 'true'", step.get("if", ""), name)

    def test_each_retry_guards_the_original_inputs_before_copying_results(self):
        steps = yaml.safe_load(CHECKER)["jobs"]["check"]["steps"]
        retries = [step["run"] for step in steps if "git push origin HEAD:main" in step.get("run", "")]
        self.assertEqual(len(retries), 3)
        for run in retries:
            self.assertLess(run.index("observation_base=$(git rev-parse HEAD)"), run.index("git commit"))
            guard = run.index('require_tested_code.py observations "$observation_base" origin/main')
            self.assertLess(run.index("git fetch"), guard)
            self.assertLess(guard, run.index("git reset --hard origin/main"))
        rebuild = next(step["run"] for step in steps if step.get("id") == "rebuild")
        self.assertLess(rebuild.index("require_tested_code.py observations HEAD origin/main"),
                        rebuild.index("git reset --hard origin/main"))

    def test_publish_steps_skip_when_main_has_untested_code(self):
        wf = yaml.safe_load(CHECKER)
        steps = {step.get("name"): step for step in wf["jobs"]["check"]["steps"]}
        self.assertIn("require_tested_code.py check", steps["Start from the latest main"]["run"])
        self.assertIn("git reset --hard origin/main", steps["Start from the latest main"]["run"])
        self.assertIn("steps.sync.outputs.skip_publish != 'true'", steps["Ping stock restocks"]["if"])
        self.assertIn("steps.sync.outputs.skip_publish != 'true'", steps["Ping ink restocks"]["if"])
        self.assertIn("require_tested_code.py check",
                      steps["Rebuild site if main moved during the check"]["run"])
        self.assertIn("require_tested_code.py check",
                      steps["Record the commit this site was built from"]["run"])
        upload = next(step for step in wf["jobs"]["check"]["steps"]
                      if (step.get("uses") or "").startswith("actions/upload-pages-artifact"))
        self.assertIn("steps.built.outputs.skip_publish != 'true'", upload["if"])
        self.assertIn("exit 2", CATCH_UP.read_text())


if __name__ == "__main__":
    unittest.main()
