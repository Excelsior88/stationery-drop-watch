#!/usr/bin/env python3
"""Refuse to publish a code revision that did not pass this run's regression tests.

The checker workflow tests one commit SHA, then may reset onto a newer main.
Stock and ink snapshots (data/ plus the stock bot's "data: ..." commits) can
land after that SHA without changing the tested code. Any other commit on
main after the tested SHA is untested code and must not be published.

Exit codes for `check`:
  0  current code matches the tested revision (same SHA, or data-only commits)
  2  main moved to a code revision this run did not test
  1  the comparison could not be made
"""
import json
import re
import subprocess
import sys
from pathlib import Path

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
BOT_NAME = "drop-watch-bot"
BUILD_SOURCE = Path("data") / "build-source.json"


class TestedCodeError(Exception):
    """The tested-revision check could not be completed."""


def _git(args, cwd=None, check=True):
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and result.returncode != 0:
        err = (result.stderr or result.stdout or "git failed").strip()
        raise TestedCodeError(err)
    return result


def resolve_sha(ref, cwd=None):
    sha = _git(["rev-parse", ref], cwd=cwd).stdout.strip()
    if not SHA_RE.match(sha):
        raise TestedCodeError(f"{ref!r} is not a commit sha")
    return sha


def _have_commit(sha, cwd=None):
    return _git(["cat-file", "-e", f"{sha}^{{commit}}"], cwd=cwd, check=False).returncode == 0


def ensure_history(tested_sha, current_sha, cwd=None):
    """Make both commits and the path between them available in a shallow checkout."""
    for sha in (tested_sha, current_sha):
        if not _have_commit(sha, cwd=cwd):
            fetched = _git(["fetch", "--no-tags", "origin", sha], cwd=cwd, check=False)
            if fetched.returncode != 0 or not _have_commit(sha, cwd=cwd):
                raise TestedCodeError(f"could not fetch commit {sha[:7]}")
    if tested_sha == current_sha:
        return
    for _ in range(12):
        related = _git(["merge-base", tested_sha, current_sha], cwd=cwd, check=False)
        if related.returncode == 0:
            return
        deepened = _git(["fetch", "--no-tags", "--deepen=100", "origin"], cwd=cwd, check=False)
        if deepened.returncode != 0:
            _git(["fetch", "--no-tags", "--unshallow", "origin"], cwd=cwd, check=False)
    raise TestedCodeError(
        f"could not relate tested {tested_sha[:7]} to current {current_sha[:7]}")


def _commit_files(sha, cwd=None):
    out = _git(["diff-tree", "--no-commit-id", "--name-only", "-r", sha], cwd=cwd).stdout
    return [line for line in out.splitlines() if line]


def _commit_identity(sha, cwd=None):
    author = _git(["log", "-1", "--format=%an", sha], cwd=cwd).stdout.strip()
    subject = _git(["log", "-1", "--format=%s", sha], cwd=cwd).stdout.strip()
    return author, subject


def is_data_commit(sha, cwd=None):
    """A stock-bot data commit, or any commit that only touches data/."""
    author, subject = _commit_identity(sha, cwd=cwd)
    if author == BOT_NAME and subject.startswith("data: "):
        return True
    files = _commit_files(sha, cwd=cwd)
    return bool(files) and all(name.startswith("data/") for name in files)


def untested_code_commits(tested_sha, current_sha, cwd=None):
    """Code commits on current that are not on the tested revision. Empty means safe."""
    tested_sha = resolve_sha(tested_sha, cwd=cwd)
    current_sha = resolve_sha(current_sha, cwd=cwd)
    ensure_history(tested_sha, current_sha, cwd=cwd)
    if tested_sha == current_sha:
        return []
    merge = _git(["merge-base", tested_sha, current_sha], cwd=cwd).stdout.strip()
    if merge != tested_sha:
        raise TestedCodeError(
            f"tested {tested_sha[:7]} is not an ancestor of {current_sha[:7]}")
    log = _git(["rev-list", "--reverse", f"{tested_sha}..{current_sha}"], cwd=cwd).stdout
    newer = []
    for sha in log.splitlines():
        sha = sha.strip()
        if not sha or is_data_commit(sha, cwd=cwd):
            continue
        subject = _git(["log", "-1", "--format=%s", sha], cwd=cwd).stdout.strip()
        newer.append(f"{sha[:7]} {subject}")
    return newer


def check(tested_sha, current_ref="HEAD", cwd=None):
    """Return untested code commits between the tested SHA and current_ref."""
    if not tested_sha or not str(tested_sha).strip():
        raise TestedCodeError("missing tested commit sha")
    current_sha = resolve_sha(current_ref, cwd=cwd)
    return untested_code_commits(tested_sha.strip(), current_sha, cwd=cwd)


def artifact_tested_sha(out_dir):
    path = Path(out_dir) / BUILD_SOURCE
    if not path.is_file():
        raise TestedCodeError("artifact has no build-source.json")
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        raise TestedCodeError("artifact build-source.json is corrupt") from None
    tested = data.get("tested_sha")
    source = data.get("sha")
    if not isinstance(tested, str) or not SHA_RE.match(tested):
        raise TestedCodeError("artifact build-source.json has no tested commit sha")
    if not isinstance(source, str) or not SHA_RE.match(source):
        raise TestedCodeError("artifact build-source.json has no commit sha")
    return tested, source


def check_artifact(out_dir, cwd=None):
    tested, source = artifact_tested_sha(out_dir)
    return tested, source, untested_code_commits(tested, source, cwd=cwd)


def main(argv):
    try:
        command = argv[1] if len(argv) > 1 else ""
        if command == "check":
            if len(argv) not in (3, 4):
                raise TestedCodeError("check needs a tested sha and optional current ref")
            current = argv[3] if len(argv) == 4 else "HEAD"
            newer = check(argv[2], current)
            if newer:
                print("untested code: " + "; ".join(newer[:5]), file=sys.stderr)
                return 2
            print(f"Code revision {resolve_sha(current)[:7]} matches tested {resolve_sha(argv[2])[:7]}.")
            return 0
        if command == "artifact":
            if len(argv) != 3:
                raise TestedCodeError("artifact needs the output directory")
            tested, source, newer = check_artifact(argv[2])
            if newer:
                print("untested code: " + "; ".join(newer[:5]), file=sys.stderr)
                return 2
            print(f"Artifact source {source[:7]} matches tested {tested[:7]}.")
            return 0
        raise TestedCodeError("unknown command")
    except TestedCodeError as exc:
        print(f"tested-code check failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
