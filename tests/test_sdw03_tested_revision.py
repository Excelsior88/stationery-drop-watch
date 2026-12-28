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
        allowed = subprocess.run(["bash", "catch_up_to_main.sh"], cwd=work, env=env,
                                 capture_output=True, text=True)
        self.assertEqual(allowed.returncode, 0, allowed.stderr + allowed.stdout)
        self.assertEqual(git(work, "rev-parse", "HEAD"), git(data_clone, "rev-parse", "HEAD"))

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
