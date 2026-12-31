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

The artifact must also name the commit SHA whose regression tests passed (tested_sha).
Publishing is refused when the built code is not that tested revision. Data-only commits
after the tested SHA are allowed.

Immediately before promotion, stock and ink observation times are compared with the live
release. An older code build must not overwrite fresher stock or ink data.
"""
import json, os, re, shutil, sys, tarfile, urllib.request, datetime as dt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import require_tested_code as tested_code  # noqa: E402

SKEW = dt.timedelta(minutes=5)
BUILD_SOURCE = Path("data") / "build-source.json"  # written by check-and-deploy.yml before the upload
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
    if event_name == "checker_job":
        # Local workflow_call preserves the caller's event and run identity.
        # A failed-job-only rerun must not promote the previous attempt.
        if (os.getenv("GITHUB_REPOSITORY") != "Excelsior88/stationery-drop-watch"
                or os.getenv("GITHUB_WORKFLOW") != "Check stock and deploy site"
                or os.getenv("GITHUB_REF") != "refs/heads/main"
                or trigger_event not in {"workflow_dispatch", "schedule", "push"}
                or trigger_event != os.getenv("GITHUB_EVENT_NAME")
                or not re.fullmatch("[1-9][0-9]*", run_id or "")
                or run_id != os.getenv("GITHUB_RUN_ID")
                or not re.fullmatch("[1-9][0-9]*", os.getenv("CHECKER_ATTEMPT", ""))
                or os.getenv("CHECKER_ATTEMPT") != os.getenv("GITHUB_RUN_ATTEMPT")
                or not re.fullmatch("[1-9][0-9]*", os.getenv("CHECKER_ARTIFACT", ""))
                or not SHA_RE.fullmatch(head_sha or "") or head_sha != os.getenv("GITHUB_SHA")):
            raise DeployRefused("refusing deploy: wrong checker, revision, run or attempt")
    elif event_name != "workflow_run":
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


def _load_ink(ink_path):
    if not ink_path.is_file() or ink_path.stat().st_size == 0:
        return None, None
    try:
        ink = json.loads(ink_path.read_text())
    except (OSError, json.JSONDecodeError):
        raise DeployRefused("refusing deploy: artifact ink stock.json is missing or corrupt") from None
    if not isinstance(ink, dict):
        raise DeployRefused("refusing deploy: artifact ink stock.json is missing or corrupt")
    if ink.get("run_started") is None and ink.get("run_finished") is None:
        return None, None
    started = _parse_time(ink.get("run_started"), "ink run_started")
    finished = _parse_time(ink.get("run_finished"), "ink run_finished")
    if finished < started:
        raise DeployRefused("refusing deploy: ink run_finished is before run_started")
    return started, finished


def _require_site_files(out_dir):
    for name in ("index.html", "404.html"):
        path = out_dir / name
        if not path.is_file() or path.stat().st_size == 0:
            raise DeployRefused(f"refusing deploy: artifact has no {name}")


def _require_stock_time(stock_started, stock_finished, run_started, run_updated, trigger_event, label="stock"):
    """A scrape's stock check must fall inside that run. A push ships the committed check."""
    window_end = run_updated + SKEW
    if trigger_event == "push":
        if stock_started <= window_end and stock_finished <= window_end:
            return
        raise DeployRefused(
            f"refusing deploy: {label} run_finished "
            f"{stock_finished.isoformat()} is after this code deploy "
            f"{run_started.isoformat()}..{run_updated.isoformat()}")
    window_start = run_started - SKEW
    if window_start <= stock_started <= window_end and window_start <= stock_finished <= window_end:
        return
    raise DeployRefused(
        f"refusing deploy: {label} run_finished "
        f"{stock_finished.isoformat()} is outside the checker run "
        f"{run_started.isoformat()}..{run_updated.isoformat()}")


def _carried_ink(out_dir):
    source = Path(out_dir) / BUILD_SOURCE
    if not source.exists():
        return False
    try:
        doc = json.loads(source.read_text())
    except (OSError, ValueError):
        raise DeployRefused("unreadable artifact source") from None
    if not isinstance(doc, dict):
        raise DeployRefused("invalid artifact source")
    return doc.get("ink_outcome") == "failure"


def _verify_carried_ink(out_dir, fetch, live_ink=None):
    """On failure allow only the complete, still live public feed and history."""
    base = Path(out_dir) / "data" / "inks"
    try:
        ink = json.loads((base / "stock.json").read_text())
        history = json.loads((base / "changes.json").read_text())
    except (OSError, ValueError):
        raise DeployRefused("incomplete carried ink snapshot") from None
    if not isinstance(history, list) or not isinstance(ink, dict) or not ink.get("products"):
        raise DeployRefused("invalid carried ink snapshot")
    live = live_ink if live_ink is not None else fetch("/data/inks/stock.json")
    if ink != live or history != fetch("/data/inks/changes.json"):
        raise DeployRefused("carried ink snapshot differs from live observations or history")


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
        ink_started, ink_finished = _load_ink(staging / "data" / "inks" / "stock.json")
        if event_name == "checker_job":
            if _tested_sha(staging) != head_sha or ink_finished is None:
                raise DeployRefused("refusing deploy: missing ink or mismatched checker revision")
            _source_sha(staging, head_sha)
        if ink_finished is not None:
            if _carried_ink(staging):
                # A failed check may carry the last public ink snapshot only.
                # The current stock bounds and the ink upper bound still apply.
                if trigger_event not in ("schedule", "workflow_dispatch"):
                    raise DeployRefused("invalid ink carry-forward")
                _load_stock(staging / "data" / "inks" / "stock.json")
                if ink_finished > run_updated + SKEW:
                    raise DeployRefused("carried ink observation is in the future")
                _verify_carried_ink(staging, fetch_live_json)
            else:
                _require_stock_time(ink_started, ink_finished, run_started, run_updated, trigger_event, label="ink")
        elif _carried_ink(staging):
            raise DeployRefused("missing carried ink timestamp")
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


def _commit_paths(sha):
    """Filenames from the GitHub commit API, including previous_filename on renames."""
    paths = []
    for item in (_github(f"commits/{sha}").get("files") or []):
        name = item.get("filename") or ""
        previous = item.get("previous_filename") or ""
        if name:
            paths.append(name)
        if previous:
            paths.append(previous)
    return paths


def is_data_commit(commit, files):
    """True only when the commit lists paths and every path is data or generated site output.

    Author and subject are ignored: a drop-watch-bot "data: ..." commit that touches
    code is still a code commit. An empty file list is not data-only.
    """
    return tested_code.paths_are_data_only(files)


def newer_code_commits(compare, files_for):
    """Commits on main after the artifact's source that change code. [] means safe to deploy.

    compare is GitHub's compare response for source...main. files_for(sha) lists every
    path the commit changed, including previous_filename on a rename.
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


LIVE_ORIGIN = "https://stationerydropwatch.com"


def _observation_finished(doc, label):
    if not isinstance(doc, dict):
        raise DeployRefused(f"refusing deploy: live {label} is missing or corrupt")
    return _parse_time(doc.get("run_finished"), f"live {label} run_finished")


def fetch_live_json(path, opener=None):
    req = urllib.request.Request(
        LIVE_ORIGIN + path,
        headers={"Cache-Control": "no-cache", "Pragma": "no-cache", "User-Agent": "stationery-drop-watch-deploy-guard"},
    )
    open_ = opener or urllib.request.urlopen
    try:
        with open_(req, timeout=20) as resp:
            return json.load(resp)
    except Exception as exc:
        raise DeployRefused(f"refusing deploy: could not read live {path} ({exc})") from None


def catchup_live_split(changes, fetch=None):
    """Split catch-up events into live-ready and not-yet-published observations.

    Catch-up delivery must not accept or clear an event until the live Pages
    files contain that event's change row and matching stock/ink observation.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import new_in_stock
    return new_in_stock.split_live_ready(changes, fetch=fetch)


def older_than_live(out_dir, live_stock=None, live_ink=None, fetch=None):
    """Refuse an artifact whose stock or ink observation is older than the live release."""
    out_dir = Path(out_dir)
    fetch = fetch or fetch_live_json
    artifact_stock = json.loads((out_dir / "data" / "stock.json").read_text())
    artifact_stock_finished = _parse_time(artifact_stock.get("run_finished"), "artifact stock run_finished")
    live_stock = live_stock if live_stock is not None else fetch("/data/stock.json")
    live_stock_finished = _observation_finished(live_stock, "stock")
    if artifact_stock_finished < live_stock_finished:
        raise DeployRefused(
            "refusing deploy: artifact stock "
            f"{artifact_stock_finished.isoformat()} is older than live stock {live_stock_finished.isoformat()}")
    ink_path = out_dir / "data" / "inks" / "stock.json"
    if ink_path.is_file():
        artifact_ink = json.loads(ink_path.read_text())
        if artifact_ink.get("run_finished"):
            artifact_ink_finished = _parse_time(artifact_ink.get("run_finished"), "artifact ink run_finished")
            live_ink = live_ink if live_ink is not None else fetch("/data/inks/stock.json")
            live_ink_finished = _observation_finished(live_ink, "ink")
            if artifact_ink_finished < live_ink_finished:
                raise DeployRefused(
                    "refusing deploy: artifact ink "
                    f"{artifact_ink_finished.isoformat()} is older than live ink {live_ink_finished.isoformat()}")
    # Early uploads precede the final build-source record.
    if _carried_ink(out_dir) or os.getenv("SDW_INK_CARRIED") == "1":
        _verify_carried_ink(out_dir, fetch, live_ink)
    return artifact_stock_finished


def _tested_sha(out_dir):
    """The commit whose regression tests passed for this artifact."""
    path = Path(out_dir) / BUILD_SOURCE
    if not path.is_file():
        raise DeployRefused("refusing deploy: artifact has no build-source.json")
    try:
        tested = json.loads(path.read_text()).get("tested_sha")
    except (OSError, json.JSONDecodeError, AttributeError):
        raise DeployRefused("refusing deploy: artifact build-source.json is corrupt") from None
    if not isinstance(tested, str) or not SHA_RE.match(tested):
        raise DeployRefused("refusing deploy: artifact build-source.json has no tested commit sha")
    return tested


def untested_artifact_code(out_dir, head_sha, files_fn=None, range_compare_fn=None):
    """Code commits on the artifact source that this run did not test. Empty means safe."""
    source = _source_sha(out_dir, head_sha)
    tested = _tested_sha(out_dir)
    if source == tested:
        return tested, source, []
    files_fn = files_fn or _commit_paths
    range_compare_fn = range_compare_fn or (
        lambda base, tip: _github(f"compare/{base}...{tip}?per_page=250"))
    return tested, source, newer_code_commits(range_compare_fn(tested, source), files_fn)


def current(out_dir, head_sha, compare_fn=None, files_fn=None):
    """Return (source_sha, newer code commits on main). Non-empty means the artifact is superseded."""
    source = _source_sha(out_dir, head_sha)
    compare_fn = compare_fn or (lambda sha: _github(f"compare/{sha}...main?per_page=250"))
    files_fn = files_fn or _commit_paths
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
            tested, source, untested = untested_artifact_code(argv[2], env[4])
            if untested:
                raise DeployRefused(
                    "refusing deploy: artifact code "
                    f"{source[:7]} did not pass regression tests for {tested[:7]} "
                    f"({'; '.join(untested[:5])})")
            source, newer = current(argv[2], env[4])
            superseded = bool(newer)
            if not superseded:
                try:
                    older_than_live(argv[2])
                except DeployRefused as exc:
                    superseded = True
                    print(f"::warning::Not deploying: {exc}")
            if superseded and newer:
                print(f"::warning::Not deploying: this artifact was built from {source[:7]}, and main has "
                      f"newer code ({'; '.join(newer[:5])}). That code's own run deploys it.")
            elif not superseded:
                print(f"Artifact source {source[:7]} matches tested {tested[:7]}, has main's current code, "
                      "and is not older than the live stock or ink.")
            out = os.environ.get("GITHUB_OUTPUT")
            if out:
                with open(out, "a", encoding="utf-8") as fh:
                    fh.write(f"source_sha={source}\n")
                    fh.write(f"superseded={'true' if superseded else 'false'}\n")
        elif command == "live-guard":
            if len(argv) != 3:
                raise DeployRefused("refusing deploy: live-guard needs the site directory")
            older_than_live(argv[2])
            print("Site stock and ink observations are not older than the live release.")
        elif command == "live-events":
            if len(argv) != 3:
                raise DeployRefused("refusing deploy: live-events needs a changes file")
            changes = json.loads(Path(argv[2]).read_text())
            if not isinstance(changes, list):
                raise DeployRefused("refusing deploy: live-events file is not a list of changes")
            ready, unready = catchup_live_split(changes)
            print(json.dumps({"ready": len(ready), "unready": len(unready)}))
            if unready:
                print("live Pages files do not yet show: " + ", ".join(
                    change.get("url") or change.get("label") or "?" for change in unready
                ), file=sys.stderr)
                return 1
            try:
                from restock_latency import report
                report(ready, "live")
            except Exception:
                # Optional timing must not change a successful result.
                pass
        else:
            raise DeployRefused("refusing deploy: unknown command")
    except DeployRefused as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
