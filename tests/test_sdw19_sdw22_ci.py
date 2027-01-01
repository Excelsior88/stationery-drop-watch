"""SDW-19 / SDW-22: test jobs stay read-only with dummy contacts, and CI runs every test."""
import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / ".github/workflows/check-and-deploy.yml"
TESTS = ROOT / ".github/workflows/tests.yml"
DUMMY = {
    "SDW_DMCA_AGENT_NAME": "Test Agent",
    "SDW_DMCA_PHONE": "000-000-0000",
    "SDW_DMCA_EMAIL": "test@example.com",
}
DMCA_STEPS = (
    "Build one stock checkpoint over the verified live snapshot",
    "Prepare stock restock site",
    "Prepare ink restock site",
    "Build site",
    "Commit data changes (skip timestamp-only updates)",
    "IndexNow page fingerprints",
    "Rebuild site if main moved during the check",
)


def load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


class WorkflowPermissionAndSecretTests(unittest.TestCase):
    def assert_test_scope(self, wf):
        job = wf["jobs"]["test"]
        # Workflow env is inherited even if a secret is assigned a different name.
        # Inspect parsed values so aliases, step inputs and bracket lookups count too.
        for scope in (wf.get("env"), job):
            self.assertNotRegex(json.dumps(scope), r"(?i)\$\{\{[^}]*\bsecrets\b")
        for key, dummy in DUMMY.items():
            self.assertEqual(job["env"].get(key), dummy, key)
        for step in job["steps"]:
            self.assertFalse(DUMMY.keys() & (step.get("env") or {}).keys())

    def assert_production_scope(self, wf):
        check = wf["jobs"]["check"]
        self.assertNotRegex(json.dumps(wf.get("env")), r"(?i)SDW_DMCA_")
        self.assertNotRegex(json.dumps(check.get("env")), r"(?i)SDW_DMCA_")
        allowed = []
        for step in check["steps"]:
            name = step.get("name")
            env = dict(step.get("env") or {})
            if name in DMCA_STEPS:
                allowed.append(name)
                for key in DUMMY:
                    self.assertEqual(env.pop(key, None), "${{ secrets.%s }}" % key, name)
            # Check the rest of the step, including aliases in env, with and run.
            self.assertNotRegex(json.dumps({**step, "env": env}), r"(?i)SDW_DMCA_", name)
        self.assertCountEqual(allowed, DMCA_STEPS)

    def test_regression_jobs_are_read_only_and_use_dummy_contacts(self):
        for path in (CHECK, TESTS):
            wf = load(path)
            job = wf["jobs"]["test"]
            perms = job.get("permissions") or wf.get("permissions") or {}
            self.assertEqual(perms.get("contents"), "read", path.name)
            for scope, value in perms.items():
                self.assertNotEqual(value, "write", (path.name, scope))
            self.assert_test_scope(wf)

    def test_production_job_keeps_the_scopes_it_uses(self):
        wf = load(CHECK)
        self.assertEqual(wf["permissions"].get("contents"), "read")
        self.assertNotIn("id-token", wf["permissions"])
        check = wf["jobs"]["check"]["permissions"]
        self.assertEqual(check.get("contents"), "write")
        self.assertEqual(check.get("pages"), "write")
        self.assertEqual(check.get("actions"), "read")
        self.assertEqual(check.get("checks"), "read")
        self.assertNotIn("id-token", check)
        self.assertEqual(wf["jobs"]["test"]["outputs"]["tested_sha"],
                         "${{ steps.tested.outputs.tested_sha }}")
        self.assertEqual(wf["jobs"]["check"]["env"]["TESTED_SHA"],
                         "${{ needs.test.outputs.tested_sha }}")
        self.assert_production_scope(wf)
        upload = next(step for step in wf["jobs"]["check"]["steps"]
                      if (step.get("uses") or "").startswith("actions/upload-pages-artifact"))
        self.assertTrue(upload)
        configure = next(step for step in wf["jobs"]["check"]["steps"]
                         if (step.get("uses") or "").startswith("actions/configure-pages"))
        self.assertTrue(configure)

    def assert_pytest_runs(self, wf, *, deploy=False):
        job = wf["jobs"]["test"]
        # The deploy workflow runs Node in the same script. Require pytest as
        # the first command under the runner's fail-fast shell in both workflows.
        steps = [step for step in job["steps"]
                 if step.get("run", "").strip().partition("\n")[0] == "python -m pytest tests -q"]
        self.assertEqual(len(steps), 1, "Expected one full pytest invocation")
        step = steps[0]
        self.assertNotIn("if", job)
        if deploy:
            # Only a proven dispatch may use the scan suite.
            self.assertEqual(step.get("if"), "steps.proof.outputs.scan_only != 'true'")
            self.assertEqual(step.get("id"), "full")
        else:
            self.assertNotIn("if", step)
        for scope in (job, step):
            self.assertIs(scope.get("continue-on-error", False), False)
        for scope in (wf, job, step):
            self.assertNotIn("PYTEST_ADDOPTS", scope.get("env") or {})
            defaults = scope.get("defaults", {}).get("run", {})
            self.assertIn(scope.get("shell", defaults.get("shell")), (None, "bash", "sh"))

    def test_ci_does_not_deselect_or_skip_pytest(self):
        for path in (CHECK, TESTS):
            with self.subTest(workflow=path.name):
                self.assert_pytest_runs(load(path), deploy=path == CHECK)

    def test_rejects_leaked_contacts(self):
        secret = "${{ secrets['SDW_DMCA_PHONE'] }}"
        wf = load(CHECK)
        wf["env"] = {"OTHER": secret}
        with self.assertRaises(AssertionError):
            self.assert_test_scope(wf)
        wf = load(CHECK)
        check = wf["jobs"]["check"]
        check["env"]["SDW_DMCA_EMAIL"] = "${{ secrets.SDW_DMCA_EMAIL }}"
        with self.assertRaises(AssertionError):
            self.assert_production_scope(wf)
        del check["env"]["SDW_DMCA_EMAIL"]
        check["steps"].append({"name": "Another step", "env": {"OTHER": secret}})
        with self.assertRaises(AssertionError):
            self.assert_production_scope(wf)

    def test_rejects_disabled_or_filtered_pytest(self):
        command = "python -m pytest tests -q"
        for override in ({"run": "# " + command}, {"run": command + " -m 'not slow'"},
                         {"if": False}, {"continue-on-error": True}):
            with self.subTest(override=override), self.assertRaises(AssertionError):
                self.assert_pytest_runs({"jobs": {"test": {"steps": [{"run": command, **override}]}}})
        wf = load(TESTS)
        wf["env"] = {"PYTEST_ADDOPTS": "-k smoke"}
        with self.assertRaises(AssertionError):
            self.assert_pytest_runs(wf)


if __name__ == "__main__":
    unittest.main()
