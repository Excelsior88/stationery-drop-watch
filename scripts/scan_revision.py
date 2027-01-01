"""Use a smaller preflight only on a dispatch of previously tested main code."""
import os
import re
import subprocess

import requests

if __package__:
    from .require_tested_code import is_allowed_data_path
else:
    from require_tested_code import is_allowed_data_path

REPO = "Excelsior88/stationery-drop-watch"
WORKFLOW = ".github/workflows/tests.yml"
SHA = re.compile("[0-9a-f]{40}")


def latest_push(token):
    # Query by workflow, including failed and unfinished pushes. Never look
    # through a failed release for an older green run or use a PR result.
    response = requests.get(
        f"https://api.github.com/repos/{REPO}/actions/workflows/tests.yml/runs",
        params={"branch": "main", "event": "push", "per_page": 1},
        headers={"Authorization": f"Bearer {token}"}, allow_redirects=False, timeout=(4, 8))
    if response.status_code != 200:
        return None
    runs = response.json()["workflow_runs"]
    if len(runs) != 1:
        return None
    run = runs[0]
    if (run.get("status") == "completed" and run.get("conclusion") == "success"
            and run.get("path") == WORKFLOW and run.get("event") == "push"
            and run.get("head_branch") == "main" and run["repository"]["full_name"] == REPO
            and run["head_repository"]["full_name"] == REPO):
        return run.get("head_sha")
    return None


def git(*args):
    env = {k: v for k, v in os.environ.items() if k != "GH_TOKEN"}
    return subprocess.check_output(["git", *args], timeout=35, stderr=subprocess.DEVNULL, env=env)


def same_code(passed, current):
    """Compare the two trees directly, even on a shallow checkout."""
    if not all(isinstance(s, str) and SHA.fullmatch(s) for s in (passed, current)):
        return False
    if git("rev-parse", "HEAD").decode().strip() != current:
        return False
    if passed == current:
        return True
    try:
        git("cat-file", "-e", passed + "^{commit}")
    except subprocess.CalledProcessError:
        git("fetch", "--no-tags", "--depth=1", "origin", passed)
    # Include BOTH sides of renames and refuse symlinks, submodules and
    # executable files, even in otherwise generated output directories.
    fields = git("diff", "--raw", "--no-renames", "-z", passed, current, "--").split(b"\0")
    if fields.pop() or len(fields) % 2:
        return False
    for header, raw in zip(fields[::2], fields[1::2]):
        if not re.match(rb"^:(000000|100644) (000000|100644) ", header):
            return False
        path = raw.decode()
        if (path != path.strip() or not is_allowed_data_path(path)
                or not path.endswith((".json", ".html", ".txt", ".xml"))):
            return False
    return True


def proven(env):
    if (env.get("GITHUB_EVENT_NAME") != "workflow_dispatch" or env.get("GITHUB_REF") != "refs/heads/main"
            or env.get("GITHUB_REPOSITORY") != REPO or not env.get("GH_TOKEN")):
        return False
    try:
        passed = latest_push(env["GH_TOKEN"])
        return bool(passed and same_code(passed, env["GITHUB_SHA"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError,
            subprocess.SubprocessError, requests.RequestException):
        return False


if __name__ == "__main__":
    reuse = proven(os.environ)
    print("Full release tests verified. Running scan checks." if reuse else
          "No matching successful release test found. Running the full suite.")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        print("scan_only=" + str(reuse).lower(), file=output)
