"""A checker run missing the DMCA secrets skips publish instead of going red."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site
import dmca_publish_guard as guard

WF = ROOT / ".github" / "workflows" / "check-and-deploy.yml"


class GuardLogicTests(unittest.TestCase):
    def test_key_names_match_the_build(self):
        self.assertEqual(guard.KEYS, tuple(key for key, _dummy in site.DMCA_ENV))

    def test_missing_and_present(self):
        self.assertEqual(guard.missing_secrets({}), list(guard.KEYS))
        self.assertEqual(guard.missing_secrets({key: "  " for key in guard.KEYS}), list(guard.KEYS))
        self.assertEqual(guard.missing_secrets({guard.KEYS[0]: "Ada"}), list(guard.KEYS[1:]))
        self.assertEqual(guard.missing_secrets({key: "set" for key in guard.KEYS}), [])
        text = guard.notice(["SDW_DMCA_PHONE"])
        self.assertIn("SDW_DMCA_PHONE", text)
        self.assertIn("Skipping publish", text)
        self.assertNotIn("555", text)
        self.assertNotIn("@", text)

    def test_script_exits_2_without_secrets_and_0_with_them(self):
        script = ROOT / "scripts" / "dmca_publish_guard.py"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "github_output"
            env = {k: v for k, v in os.environ.items() if k not in guard.KEYS and k not in ("GITHUB_TOKEN", "GITHUB_RUN_ID")}
            env["GITHUB_OUTPUT"] = str(out)
            missing = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True)
            self.assertEqual(missing.returncode, 2, missing.stderr)
            self.assertIn("::notice::", missing.stdout)
            self.assertIn("Skipping publish", missing.stdout)
            self.assertIn("skip_publish=true", out.read_text())
            for key in guard.KEYS:
                self.assertNotIn(os.environ.get(key, "___not-set___"), missing.stdout)

            out.write_text("")
            env.update({key: "stored-value" for key in guard.KEYS})
            ready = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True)
            self.assertEqual(ready.returncode, 0, ready.stderr)
            self.assertNotIn("::notice::", ready.stdout)
            self.assertIn("skip_publish=false", out.read_text())
            self.assertNotIn("stored-value", ready.stdout)


class WorkflowSkipTests(unittest.TestCase):
    def test_missing_secrets_skip_the_publish_steps(self):
        text = WF.read_text()
        wf = yaml.safe_load(text)
        steps = wf["jobs"]["check"]["steps"]

        def named(name):
            return next(step for step in steps if step.get("name") == name)

        build = named("Build site")
        self.assertEqual(build["id"], "build")
        self.assertIn("python scripts/dmca_publish_guard.py", build["run"])
        self.assertIn('"$code" -eq 2', build["run"])
        self.assertLess(build["run"].index("dmca_publish_guard.py"), build["run"].index("python scripts/build_site.py"))
        self.assertIn("steps.massblock.outputs.blocked != 'true'", build["if"])

        commit = named("Commit data changes (skip timestamp-only updates)")
        self.assertEqual(commit["id"], "commit")
        self.assertIn("steps.build.outputs.skip_publish != 'true'", commit["if"])
        self.assertIn("dmca_publish_guard.py", commit["run"])
        self.assertLess(
            commit["run"].index("git reset --hard origin/main"),
            commit["run"].index("dmca_publish_guard.py"),
        )
        self.assertIn('"$code" -eq 2', commit["run"])

        rebuild = named("Rebuild site if main moved during the check")
        self.assertEqual(rebuild["id"], "rebuild")
        self.assertIn("steps.commit.outputs.skip_publish != 'true'", rebuild["if"])
        self.assertIn("dmca_publish_guard.py", rebuild["run"])
        self.assertLess(rebuild["run"].index("dmca_publish_guard.py"), rebuild["run"].rindex("python scripts/build_site.py"))

        for name in ("Ping drop-alert webhook", "IndexNow page fingerprints"):
            self.assertIn("steps.massblock.outputs.blocked != 'true'", named(name)["if"], name)
            self.assertIn("steps.build.outputs.skip_publish != 'true'", named(name)["if"], name)
            self.assertIn("steps.commit.outputs.skip_publish != 'true'", named(name)["if"], name)

        for step in steps:
            uses = step.get("uses") or ""
            if uses.startswith("actions/configure-pages") or uses.startswith("actions/upload-pages-artifact"):
                self.assertIn("steps.massblock.outputs.blocked != 'true'", step["if"])
                self.assertIn("steps.build.outputs.skip_publish != 'true'", step["if"])
                self.assertIn("steps.commit.outputs.skip_publish != 'true'", step["if"])
                self.assertIn("steps.rebuild.outputs.skip_publish != 'true'", step["if"])

        # The build still refuses to write placeholders if a step calls it in Actions without secrets.
        self.assertIn("def require_dmca_secrets", (ROOT / "scripts" / "build_site.py").read_text())
        self.assertIn('raise SystemExit("DMCA agent secrets missing in this build: "', (ROOT / "scripts" / "build_site.py").read_text())


class RepeatSkipTests(unittest.TestCase):
    """One skip stays green. A second skip in a row on main fails red (exit 3)."""

    ENV = {"GITHUB_TOKEN": "tok-not-printed", "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "300"}

    def fake_api(self, prev_messages, prev_conclusion="success", fail=False):
        calls = []

        def api_get(path, env):
            calls.append(path)
            if fail:
                raise OSError("network down")
            if path == "/repos/o/r/actions/runs/300":
                return {"id": 300, "created_at": "2026-12-14T16:17:00Z"}
            if "/actions/workflows/check-and-deploy.yml/runs" in path:
                self.assertIn("branch=main", path)
                return {"workflow_runs": [
                    {"id": 300, "status": "completed", "conclusion": "success", "created_at": "2026-12-14T16:17:00Z"},
                    {"id": 250, "status": "completed", "conclusion": "cancelled", "created_at": "2026-12-14T15:50:00Z"},
                    {"id": 200, "status": "completed", "conclusion": prev_conclusion, "created_at": "2026-12-14T15:47:00Z"},
                    {"id": 100, "status": "completed", "conclusion": "success", "created_at": "2026-12-14T15:17:00Z"},
                ]}
            if path.startswith("/repos/o/r/actions/runs/200/jobs"):
                return {"jobs": [{"id": 9001, "name": "check"}]}
            if path.startswith("/repos/o/r/check-runs/9001/annotations"):
                return [{"annotation_level": "notice", "message": m} for m in prev_messages]
            raise AssertionError(f"unexpected call {path}")

        return api_get, calls

    def run_main(self, env, api_get):
        import contextlib
        import io
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            env = dict(env, GITHUB_OUTPUT=str(out))
            with contextlib.redirect_stdout(buf):
                code = guard.main(env, api_get)
            output = out.read_text() if out.exists() else ""
        return code, buf.getvalue(), output

    def test_previous_run_picks_newest_earlier_real_conclusion(self):
        runs = [
            {"id": 5, "status": "completed", "conclusion": "success", "created_at": "2026-12-14T10:00:00Z"},
            {"id": 7, "status": "completed", "conclusion": "cancelled", "created_at": "2026-12-14T10:40:00Z"},
            {"id": 6, "status": "completed", "conclusion": "failure", "created_at": "2026-12-14T10:30:00Z"},
            {"id": 9, "status": "completed", "conclusion": "success", "created_at": "2026-12-14T11:30:00Z"},
            {"id": 8, "status": "completed", "conclusion": "success", "created_at": "2026-12-14T11:00:00Z"},
        ]
        self.assertEqual(guard.previous_run(runs, 8, "2026-12-14T11:00:00Z")["id"], 6)
        self.assertIsNone(guard.previous_run(runs[:1], 5, "2026-12-14T10:00:00Z"))

    def test_first_skip_stays_green(self):
        api_get, _ = self.fake_api(["Some other notice"])
        code, stdout, output = self.run_main(self.ENV, api_get)
        self.assertEqual(code, 2)
        self.assertIn("::notice::", stdout)
        self.assertIn(guard.MARKER, stdout)
        self.assertNotIn("::error::", stdout)
        self.assertIn("skip_publish=true", output)

    def test_second_skip_in_a_row_fails_red(self):
        api_get, calls = self.fake_api([guard.notice(list(guard.KEYS))])
        env = dict(self.ENV, SDW_DMCA_PHONE="555-0100-secret")
        code, stdout, output = self.run_main(env, api_get)
        self.assertEqual(code, 3)
        self.assertIn("::error::", stdout)
        self.assertIn(guard.MARKER, stdout)
        self.assertIn("run 200", stdout)
        self.assertIn("SDW_DMCA_AGENT_NAME", stdout)
        self.assertNotIn("555-0100-secret", stdout)
        self.assertNotIn("tok-not-printed", stdout)
        self.assertIn("skip_publish=true", output)
        self.assertTrue(any("check-runs/9001/annotations" in c for c in calls))

    def test_keeps_failing_after_a_red_repeat(self):
        api_get, _ = self.fake_api([guard.repeat_error(list(guard.KEYS), 100)], prev_conclusion="failure")
        code, _stdout, _out = self.run_main(self.ENV, api_get)
        self.assertEqual(code, 3)

    def test_lookup_failure_counts_as_first_skip(self):
        api_get, _ = self.fake_api([], fail=True)
        code, stdout, _out = self.run_main(self.ENV, api_get)
        self.assertEqual(code, 2)
        self.assertIn("::warning::", stdout)
        self.assertNotIn("tok-not-printed", stdout)
        code, stdout, _out = self.run_main({}, api_get)
        self.assertEqual(code, 2)
        self.assertIn("GITHUB_TOKEN is not set", stdout)

    def test_secrets_present_never_calls_the_api(self):
        api_get, calls = self.fake_api([guard.MARKER])
        env = dict(self.ENV, **{key: "set" for key in guard.KEYS})
        code, stdout, output = self.run_main(env, api_get)
        self.assertEqual((code, calls), (0, []))
        self.assertIn("skip_publish=false", output)

    def test_workflow_gives_the_guard_a_read_token_and_fails_on_exit_3(self):
        wf = yaml.safe_load(WF.read_text())
        check = wf["jobs"]["check"]["permissions"]
        self.assertEqual(check.get("actions"), "read")
        self.assertEqual(check.get("checks"), "read")
        self.assertEqual(check.get("contents"), "write")
        steps = {step.get("id"): step for step in wf["jobs"]["check"]["steps"] if step.get("id")}
        for sid in ("build", "commit", "rebuild"):
            self.assertEqual(steps[sid]["env"]["GITHUB_TOKEN"], "${{ github.token }}", sid)
            run = steps[sid]["run"]
            self.assertIn('"$code" -ne 0', run, sid)
            self.assertIn('exit "$code"', run, sid)


if __name__ == "__main__":
    unittest.main()
