"""Small cleanups, Nov 16 2026: Actions Node 24 bumps. (The Traveler's size guide and its swipe hint were removed Nov 19, 2026.)"""
import re
import unittest
from pathlib import Path

import yaml

import scripts.build_site as site

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "site/assets/style.css").read_text()


class WorkflowNode24Tests(unittest.TestCase):
    def setUp(self):
        self.check = yaml.safe_load((ROOT / ".github/workflows/check-and-deploy.yml").read_text())
        self.cf = yaml.safe_load((ROOT / ".github/workflows/cloudflare-pages.yml").read_text())

    # Actions are pinned to full commit SHAs (audit Nov 29, 2026). PINS maps each SHA to the release it is.
    PINS = {
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1": "actions/checkout@v7",
        "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0": "actions/setup-python@v7",
        "actions/configure-pages@45bfe0192ca1faeb007ade9deae92b16b8254a0d": "actions/configure-pages@v6",
        "actions/upload-pages-artifact@fc324d3547104276b827a68afc52ff2a11cc49c9": "actions/upload-pages-artifact@v5",
        "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333": "actions/download-artifact@v8",
        "actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1": "actions/setup-node@v7",
    }

    def _major(self, uses):
        self.assertRegex(uses, r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$", "pin actions to a full commit SHA")
        return self.PINS[uses]

    def _uses(self, wf):
        found = []
        for job in wf["jobs"].values():
            for step in job.get("steps", []):
                if "uses" in step:
                    found.append(self._major(step["uses"]))
        return found

    def _step(self, steps, major):
        return next(s for s in steps if s.get("uses") and self._major(s["uses"]) == major)

    def test_actions_run_on_current_node24_majors(self):
        self.assertEqual(self._uses(self.check), [
            "actions/checkout@v7",
            "actions/setup-python@v7",
            "actions/setup-node@v7",
            "actions/checkout@v7",
            "actions/setup-python@v7",
            "actions/configure-pages@v6",
            "actions/upload-pages-artifact@v5",
            "actions/checkout@v7",  # read-only recovery on a fresh runner
        ])
        self.assertNotIn("deploy", self.check["jobs"])
        self.assertNotIn("uses: actions/deploy-pages", (ROOT / ".github/workflows/check-and-deploy.yml").read_text())
        self.assertEqual(self._uses(self.cf), [
            "actions/checkout@v7",
            "actions/download-artifact@v8",
            "actions/setup-node@v7",
        ])

    def test_checker_push_retry_and_split_concurrency(self):
        # Production publication is serialized across scrape, push rebuild, and Pages deploy.
        concurrency = self.check["concurrency"]
        self.assertFalse(concurrency["cancel-in-progress"])
        self.assertEqual(concurrency["group"], "sdw-production-publish")
        steps = self.check["jobs"]["check"]["steps"]
        names = [s.get("name") or s.get("uses") for s in steps]
        self.assertLess(names.index("Start from the latest main"), names.index("Run stock checker"))
        commit = next(s for s in steps if s.get("name", "").startswith("Commit data changes"))["run"]
        self.assertIn("git reset --hard origin/main", commit)
        self.assertIn('cp "$results/stock.json" "$results/changes.json" data/', commit)
        self.assertIn("for i in 1 2 3 4 5; do", commit)
        self.assertNotIn("pull --rebase", commit)
        self.assertEqual(self._step(steps, "actions/setup-python@v7")["with"],
                         {"python-version": "3.12", "cache": "pip"})
        node = self._step(self.cf["jobs"]["deploy"]["steps"], "actions/setup-node@v7")
        self.assertEqual(node["with"]["node-version"], "22")
        download = self._step(self.cf["jobs"]["deploy"]["steps"], "actions/download-artifact@v8")
        self.assertEqual(download["with"]["artifact-ids"], "${{ inputs.artifact_id }}")
        self.assertNotIn("github-token", download["with"])
        self.assertNotIn("run-id", download["with"])
        self.assertEqual(download["with"]["path"], "artifact")


if __name__ == "__main__":
    unittest.main()
