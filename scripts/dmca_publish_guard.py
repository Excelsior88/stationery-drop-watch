#!/usr/bin/env python3
"""Skip a checker publish when the DMCA agent secrets are not in this run.

Dec 14, 2026, Actions run 49225820971: a push was rejected, the job reset onto
the commit that reads the agent name, phone and email from Actions secrets, and
that already-running job did not have those secrets. build_site.py stopped
instead of writing placeholder contact details, and the job went red.

Exit 0: the secrets are present. Continue the build.
Exit 2: the secrets are missing in this run. skip_publish=true, the job stays
        green. One skip is a race, the next run picks the data up.
Exit 3: the secrets are missing and the previous completed run of this workflow
        on main skipped for the same reason (or already failed for it). Two in a
        row means the secrets are gone, so the job goes red instead of quietly
        never publishing again.

The previous run is found through the GitHub API with the run's GITHUB_TOKEN
(actions: read, checks: read): its "check" job's annotations carry MARKER from
the notice or error this script printed. If the lookup fails, the run stays
green with a warning (one skip is allowed; the next run asks again).
Secret values are never printed.
"""
import json
import os
import sys
import urllib.request

# Same names as DMCA_ENV in scripts/build_site.py. tests/test_dmca_publish_guard.py checks that.
KEYS = ("SDW_DMCA_AGENT_NAME", "SDW_DMCA_PHONE", "SDW_DMCA_EMAIL")

# Printed in every skip notice and every repeat-skip error. The next run looks for it.
MARKER = "[dmca-secrets-skip]"
WORKFLOW_FILE = "check-and-deploy.yml"
JOB_NAME = "check"
# Runs that never got far enough to call this guard do not count as "previous".
IGNORED_CONCLUSIONS = {"cancelled", "skipped", "stale", None, ""}


def missing_secrets(env, keys=KEYS):
    """Names that are unset or blank. Order follows keys."""
    return [key for key in keys if not (env.get(key) or "").strip()]


def notice(missing):
    listed = ", ".join(missing)
    return (f"{MARKER} DMCA agent secrets are not in this run ({listed}). "
            "Skipping publish so placeholder contact details are not deployed.")


def repeat_error(missing, previous_run_id):
    listed = ", ".join(missing)
    return (f"{MARKER} DMCA agent secrets are missing again ({listed}), and the previous "
            f"check-and-deploy run on main (run {previous_run_id}) also skipped publishing for this. "
            "The site and restock emails are not updating. Restore the SDW_DMCA_* repository secrets.")


def write_output(skip, env=None):
    out = (os.environ if env is None else env).get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"skip_publish={'true' if skip else 'false'}\n")


def emit(skip, message, env=None):
    if skip:
        print(f"::notice::{message}")
    else:
        print(message)
    write_output(skip, env)


def _api_get(path, env):
    base = env.get("GITHUB_API_URL") or "https://api.github.com"
    req = urllib.request.Request(base.rstrip("/") + path, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {env['GITHUB_TOKEN']}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "stationery-drop-watch-dmca-guard",
    })
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def previous_run(runs, current_id, current_created_at):
    """The newest completed run on main before this one that reached a real conclusion."""
    earlier = [
        run for run in runs
        if str(run.get("id")) != str(current_id)
        and run.get("status") == "completed"
        and run.get("conclusion") not in IGNORED_CONCLUSIONS
        and (not current_created_at or (run.get("created_at") or "") < current_created_at)
    ]
    earlier.sort(key=lambda run: run.get("created_at") or "", reverse=True)
    return earlier[0] if earlier else None


def annotations_mark_skip(annotations):
    return any(MARKER in (a.get("message") or "") for a in annotations)


def previous_run_skipped(env, api_get=_api_get):
    """(True/False, run id) for the previous run, or (None, reason) if it can't be told."""
    for key in ("GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"):
        if not env.get(key):
            return None, f"{key} is not set"
    repo, run_id = env["GITHUB_REPOSITORY"], env["GITHUB_RUN_ID"]
    try:
        current = api_get(f"/repos/{repo}/actions/runs/{run_id}", env)
        runs = api_get(f"/repos/{repo}/actions/workflows/{WORKFLOW_FILE}/runs"
                       "?branch=main&status=completed&per_page=20", env).get("workflow_runs", [])
        prev = previous_run(runs, run_id, current.get("created_at"))
        if prev is None:
            return False, None
        jobs = api_get(f"/repos/{repo}/actions/runs/{prev['id']}/jobs?per_page=50", env).get("jobs", [])
        for job in jobs:
            if job.get("name") == JOB_NAME:
                notes = api_get(f"/repos/{repo}/check-runs/{job['id']}/annotations?per_page=100", env)
                return annotations_mark_skip(notes), prev["id"]
        return False, prev["id"]
    except Exception as exc:  # network, permissions, unexpected JSON
        return None, f"{type(exc).__name__}: {exc}"


def main(env=None, api_get=_api_get):
    env = os.environ if env is None else env
    missing = missing_secrets(env)
    if not missing:
        emit(False, "DMCA agent secrets are present. Continuing the build.", env)
        return 0
    skipped_before, detail = previous_run_skipped(env, api_get)
    if skipped_before:
        print(f"::error::{repeat_error(missing, detail)}")
        write_output(True, env)
        return 3
    if skipped_before is None:
        print(f"::warning::Could not check whether the previous run also skipped ({detail}). "
              "Treating this as the first skip.")
    emit(True, notice(missing), env)
    return 2


if __name__ == "__main__":
    sys.exit(main())
