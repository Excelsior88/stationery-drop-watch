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
            env = {k: v for k, v in os.environ.items() if k not in guard.KEYS}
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


if __name__ == "__main__":
    unittest.main()
