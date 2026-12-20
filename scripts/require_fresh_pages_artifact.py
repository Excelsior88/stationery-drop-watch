#!/usr/bin/env python3
"""Fail closed unless a Cloudflare deploy is the site artifact from one successful run on main.

The only site that may be published is the artifact uploaded by that run. Checked-in
data/ and site/ are not a deploy source. changes.json is a history log and is not availability.

A scrape (schedule or workflow_dispatch) must have checked stock during that run.
A push rebuilds the site from the stock file already committed on main, so that check
is older than the run and is still accepted. A check time after the run is refused
either way.

The artifact must also be built from main's current code. A checker run that started on an
older main (PR #261 incident, Dec 16, 2026) is refused when main has gained a code commit
since the commit the artifact records in data/build-source.json. Data commits by the stock
bot do not count, so they still deploy.
"""
import json, os, re, shutil, sys, tarfile, urllib.request, datetime as dt
from pathlib import Path

SKEW = dt.timedelta(minutes=5)
BUILD_SOURCE = Path("data") / "build-source.json"  # written by check-and-deploy.yml before the upload
BOT_NAME = "drop-watch-bot"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")


class DeployRefused(Exception):
    """The deploy must not continue."""


def _parse_time(value, label):
    if value is None or not str(value).strip():
        raise DeployRefused(f"refusing deploy: missing {label}")
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        raise DeployRefused(f"refusing deploy: {label} is not a timestamp ({value})") from None
    if parsed.tzinfo is None:
        raise DeployRefused(f"refusing deploy: {label} has no timezone")
    return parsed.astimezone(dt.timezone.utc)


def preflight(event_name, conclusion, branch, run_id, head_sha, run_started_at, run_updated_at, run_created_at="", trigger_event=""):
    """Reject every trigger that is not a successful checker run on main.

    The run window starts at run_started_at. created_at is used only when GitHub omits
    run_started_at, and a missing window still refuses the deploy.
    trigger_event is the event that started that run (push, schedule, workflow_dispatch).
    accept() uses it. preflight only checks the run itself, so the value is unused here.
    """
    if event_name != "workflow_run":
        raise DeployRefused("refusing deploy: manual dispatch has no checker artifact")
    if branch != "main":
        raise DeployRefused(f"refusing deploy: checker run is on {branch!r}, not main")
    if conclusion != "success":
        raise DeployRefused(f"refusing deploy: checker run concluded {conclusion!r}, not success")
    if run_id is None or not str(run_id).strip():
        raise DeployRefused("refusing deploy: missing checker run id")
    if not head_sha or not str(head_sha).strip():
        raise DeployRefused("refusing deploy: missing checker head sha")
    started = _parse_time(run_started_at or run_created_at, "checker run start")
    updated = _parse_time(run_updated_at, "checker run update")
    if updated < started:
        raise DeployRefused("refusing deploy: checker run update is before its start")
    return started, updated


def _load_stock(stock_path):
    if not stock_path.is_file() or stock_path.stat().st_size == 0:
        raise DeployRefused("refusing deploy: artifact stock.json is missing or corrupt")
    try:
        stock = json.loads(stock_path.read_text())
    except (OSError, json.JSONDecodeError):
        raise DeployRefused("refusing deploy: artifact stock.json is missing or corrupt") from None
    if not isinstance(stock, dict):
        raise DeployRefused("refusing deploy: artifact stock.json is missing or corrupt")
    products = stock.get("products")
    if not isinstance(products, list) or not products:
        raise DeployRefused("refusing deploy: artifact stock.json has no products")
    for product in products:
        if not isinstance(product, dict) or not product.get("url") or not product.get("status"):
            raise DeployRefused("refusing deploy: artifact stock.json has no products")
    started = _parse_time(stock.get("run_started"), "stock run_started")
    finished = _parse_time(stock.get("run_finished"), "stock run_finished")
    if finished < started:
        raise DeployRefused("refusing deploy: stock run_finished is before run_started")
    return started, finished


def _require_site_files(out_dir):
    for name in ("index.html", "404.html"):
        path = out_dir / name
        if not path.is_file() or path.stat().st_size == 0:
            raise DeployRefused(f"refusing deploy: artifact has no {name}")


def _require_stock_time(stock_started, stock_finished, run_started, run_updated, trigger_event):
    """A scrape's stock check must fall inside that run. A push ships the committed check."""
    window_end = run_updated + SKEW
    if trigger_event == "push":
        if stock_started <= window_end and stock_finished <= window_end:
            return
        raise DeployRefused(
            "refusing deploy: stock run_finished "
            f"{stock_finished.isoformat()} is after this code deploy "
            f"{run_started.isoformat()}..{run_updated.isoformat()}")
    window_start = run_started - SKEW
    if window_start <= stock_started <= window_end and window_start <= stock_finished <= window_end:
        return
    raise DeployRefused(
        "refusing deploy: stock run_finished "
        f"{stock_finished.isoformat()} is outside the checker run "
        f"{run_started.isoformat()}..{run_updated.isoformat()}")


def accept(tar_path, out_dir, event_name, conclusion, branch, run_id, head_sha, run_started_at, run_updated_at, run_created_at="", trigger_event=""):
    """Extract one artifact and require its stock check to match that run.

    A scrape must have checked stock during the run. A push (trigger_event) may
    carry the older committed check. out_dir is created only after the archive
    is valid. A checked-in tree already sitting there is refused, not published.
    """
    run_started, run_updated = preflight(
        event_name, conclusion, branch, run_id, head_sha, run_started_at, run_updated_at, run_created_at, trigger_event)
    tar_path, out_dir = Path(tar_path), Path(out_dir)
    if not tar_path.is_file() or tar_path.stat().st_size == 0:
        raise DeployRefused("refusing deploy: artifact is missing")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise DeployRefused("refusing deploy: output directory is not empty")
    staging = out_dir.with_name(out_dir.name + ".partial")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        try:
            with tarfile.open(tar_path) as tar:
                tar.extractall(staging, filter="data")
        except tarfile.FilterError:
            raise DeployRefused("refusing deploy: artifact escapes the deploy directory") from None
        except tarfile.TarError:
            raise DeployRefused("refusing deploy: artifact is corrupt") from None
        _require_site_files(staging)
        stock_started, stock_finished = _load_stock(staging / "data" / "stock.json")
        _require_stock_time(stock_started, stock_finished, run_started, run_updated, trigger_event)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    if out_dir.exists():
        out_dir.rmdir()
    staging.rename(out_dir)
    return stock_finished


def _source_sha(out_dir, head_sha):
    """The commit the artifact was built from. Older artifacts fall back to the run's head sha."""
    path = Path(out_dir) / BUILD_SOURCE
    if path.is_file():
        try:
            sha = json.loads(path.read_text()).get("sha")
        except (OSError, json.JSONDecodeError, AttributeError):
            raise DeployRefused("refusing deploy: artifact build-source.json is corrupt") from None
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            raise DeployRefused("refusing deploy: artifact build-source.json has no commit sha")
        return sha
    if not head_sha or not SHA_RE.match(str(head_sha).strip()):
        raise DeployRefused("refusing deploy: artifact has no build source and the run has no head sha")
    return str(head_sha).strip()


def _subject(commit):
    return (((commit.get("commit") or {}).get("message") or "").splitlines() or [""])[0]


def _is_bot_data_commit(commit):
    """The stock or ink bot's "data: ..." commit (data/ plus the site/ pages built from it)."""
    author = (((commit.get("commit") or {}).get("author") or {}).get("name")) or ""
    return author == BOT_NAME and _subject(commit).startswith("data: ")


def is_data_commit(commit, files):
    """A bot data commit, or any commit that only touches data/."""
    return _is_bot_data_commit(commit) or all(name.startswith("data/") for name in files)


def newer_code_commits(compare, files_for):
    """Commits on main after the artifact's source that change code. [] means safe to deploy.

    compare is GitHub's compare response for source...main. files_for(sha) lists the files a
    commit changed and is only called for commits that are not bot data commits.
    """
    status = compare.get("status")
    if status == "identical":
        return []
    if status != "ahead":
        raise DeployRefused(f"refusing deploy: artifact source is {status!r} of main, not an ancestor of it")
    commits = compare.get("commits") or []
    if int(compare.get("total_commits") or len(commits)) > len(commits):
        raise DeployRefused("refusing deploy: main is too many commits ahead of the artifact source to check")
    newer = []
    for commit in commits:
        if _is_bot_data_commit(commit):
            continue  # no file lookup needed
        sha = commit.get("sha") or ""
        if not is_data_commit(commit, files_for(sha)):
            newer.append(f"{sha[:7]} {_subject(commit)}")
    return newer


def _github(path):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
        headers={
            "Authorization": f"Bearer {os.environ.get('GH_TOKEN', '')}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "stationery-drop-watch",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except Exception as exc:  # network, HTTP or JSON error: fail closed
        raise DeployRefused(f"refusing deploy: could not compare the artifact source with main ({exc})") from None


def current(out_dir, head_sha, compare_fn=None, files_fn=None):
    """Return (source_sha, newer code commits on main). Non-empty means the artifact is superseded."""
    source = _source_sha(out_dir, head_sha)
    compare_fn = compare_fn or (lambda sha: _github(f"compare/{sha}...main?per_page=250"))
    files_fn = files_fn or (lambda sha: [f.get("filename", "") for f in (_github(f"commits/{sha}").get("files") or [])])
    return source, newer_code_commits(compare_fn(source), files_fn)


def _from_env():
    return (
        os.environ.get("DEPLOY_EVENT", ""),
        os.environ.get("DEPLOY_CONCLUSION", ""),
        os.environ.get("DEPLOY_BRANCH", ""),
        os.environ.get("DEPLOY_RUN_ID", ""),
        os.environ.get("DEPLOY_HEAD_SHA", ""),
        os.environ.get("DEPLOY_RUN_STARTED_AT", ""),
        os.environ.get("DEPLOY_RUN_UPDATED_AT", ""),
        os.environ.get("DEPLOY_RUN_CREATED_AT", ""),
        os.environ.get("DEPLOY_TRIGGER", ""),
    )


def main(argv):
    try:
        command = argv[1] if len(argv) > 1 else ""
        if command == "preflight":
            preflight(*_from_env())
        elif command == "accept":
            if len(argv) != 4:
                raise DeployRefused("refusing deploy: accept needs an artifact tar and an output directory")
            accept(argv[2], argv[3], *_from_env())
        elif command == "current":
            # Run right before the deploy. Exit 0 either way; superseded=true skips the upload.
            if len(argv) != 3:
                raise DeployRefused("refusing deploy: current needs the output directory")
            env = _from_env()
            preflight(*env)
            source, newer = current(argv[2], env[4])
            superseded = bool(newer)
            if superseded:
                print(f"::warning::Not deploying: this artifact was built from {source[:7]}, and main has "
                      f"newer code ({'; '.join(newer[:5])}). That code's own run deploys it.")
            else:
                print(f"Artifact source {source[:7]} has main's current code.")
            out = os.environ.get("GITHUB_OUTPUT")
            if out:
                with open(out, "a", encoding="utf-8") as fh:
                    fh.write(f"superseded={'true' if superseded else 'false'}\n")
        else:
            raise DeployRefused("refusing deploy: unknown command")
    except DeployRefused as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
