"""SDW-19 / SDW-22: test jobs stay read-only with dummy contacts, and CI runs every test."""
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
    "Ping stock restocks",
    "Ping ink restocks",
    "Build site",
    "Commit data changes (skip timestamp-only updates)",
    "IndexNow page fingerprints",
    "Rebuild site if main moved during the check",
)


def load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def job_text(path, job_name):
    text = path.read_text(encoding="utf-8")
    wf = load(path)
    jobs = list(wf["jobs"])
    start = text.index(f"\n  {job_name}:")
    later = [text.index(f"\n  {name}:") for name in jobs if text.index(f"\n  {name}:") > start]
    end = min(later) if later else len(text)
    return text[start:end]


class WorkflowPermissionAndSecretTests(unittest.TestCase):
    def test_regression_jobs_are_read_only_and_use_dummy_contacts(self):
        for path in (CHECK, TESTS):
            wf = load(path)
            job = wf["jobs"]["test"]
            perms = job.get("permissions") or wf.get("permissions") or {}
            self.assertEqual(perms.get("contents"), "read", path.name)
            for scope, value in perms.items():
                self.assertNotEqual(value, "write", (path.name, scope))
            env = job.get("env") or {}
            for key, dummy in DUMMY.items():
                self.assertEqual(str(env.get(key)), dummy, (path.name, key))
            blob = job_text(path, "test")
            self.assertNotIn("secrets.", blob, path.name)
            self.assertNotIn("${{ secrets.", blob, path.name)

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
        self.assertNotIn("SDW_DMCA_AGENT_NAME", wf["jobs"]["check"].get("env") or {})
        steps = {step.get("name"): step for step in wf["jobs"]["check"]["steps"]}
        for name in DMCA_STEPS:
            env = steps[name].get("env") or {}
            for key in DUMMY:
                self.assertEqual(env.get(key), "${{ secrets.%s }}" % key, name)
        upload = next(step for step in wf["jobs"]["check"]["steps"]
                      if (step.get("uses") or "").startswith("actions/upload-pages-artifact"))
        self.assertTrue(upload)
        configure = next(step for step in wf["jobs"]["check"]["steps"]
                         if (step.get("uses") or "").startswith("actions/configure-pages"))
        self.assertTrue(configure)

    def test_ci_does_not_deselect_or_skip_pytest(self):
        for path in (CHECK, TESTS):
            text = path.read_text(encoding="utf-8")
            self.assertIn("python -m pytest tests -q", text, path.name)
            self.assertNotIn("--deselect", text, path.name)
            self.assertNotIn("--ignore", text, path.name)
            self.assertNotRegex(text, r"pytest[^\n]*\s-k\s", path.name)
            self.assertNotIn("pytest.mark.skip", text, path.name)


if __name__ == "__main__":
    unittest.main()
