"""Pin a complete production deployment before a temporary stock upload.

The recovery job runs under the same workflow lock, on a fresh runner. It
cannot upload new files, write to Git, send alerts or undo a newer release.
Only the exact checkpoint of this workflow attempt can be withdrawn.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.request

from confirm_publication import BACKOFF, fetch
from require_fresh_pages_artifact import DeployRefused, SHA_RE

PROJECT = "stationery-drop-watch"
BUILD = "/data/build-source.json"
FEEDS = ("/data/stock.json", "/data/changes.json", "/data/inks/stock.json", "/data/inks/changes.json")
DEPLOYMENT = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def pages(path="", method="GET"):
    """Never forward an API token to a redirect or print a project response."""
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    if not re.fullmatch(r"[0-9a-f]{32}", account):
        raise DeployRefused("invalid Pages account")
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/pages/projects/{PROJECT}{path}"
    request = urllib.request.Request(url, method=method, headers={
        "Authorization": "Bearer " + os.environ["CLOUDFLARE_API_TOKEN"],
        "User-Agent": "stationery-drop-watch-checkpoint",
    })

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=10) as response:
            body = json.load(response)
        if body["success"] is True:
            return body["result"]
    except Exception:
        pass
    raise DeployRefused("Pages request failed. Inspect production before any retry.")


def production(deployment):
    meta = deployment["deployment_trigger"]["metadata"]
    if (deployment["environment"] != "production" or meta["branch"] != "main"
            or deployment["latest_stage"]["status"] != "success"
            or not DEPLOYMENT.fullmatch(deployment["id"]) or not SHA_RE.fullmatch(meta["commit_hash"])):
        raise DeployRefused("unverified production deployment")
    return deployment["id"], meta["commit_hash"], meta.get("commit_message") or ""


def current(api):
    project = api()
    if project["name"] != PROJECT or project["production_branch"] != "main":
        raise DeployRefused("wrong production project")
    return production(project["canonical_deployment"])


def digest(docs):
    return hashlib.sha256(json.dumps(docs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def snapshot(read):
    build = read(BUILD)
    docs = [read(path) for path in FEEDS]
    if (build != read(BUILD) or "stock_checkpoint" in build or not SHA_RE.fullmatch(build["tested_sha"])
            or not SHA_RE.fullmatch(build["sha"]) or not docs[0]["products"] or not docs[2]["products"]):
        raise DeployRefused("live baseline is incomplete or changed")
    return build["sha"], digest([build, *docs])


def pin(prefix, source, expected, *, api=pages, read=fetch):
    """The recovery reference travels with Pages, even if the runner disappears."""
    prior, sha, message = current(api)
    if (message.startswith("SDW checkpoint ") or not SHA_RE.fullmatch(source)
            or sha == source or sha != expected[0]
            or snapshot(read) != tuple(expected) or current(api)[:2] != (prior, sha)):
        raise DeployRefused("production changed before the checkpoint")
    return f"{prefix} {source} {prior} {sha} {expected[1]}"


def recover(prefix, tested, *, api=pages, read=fetch, sleep=time.sleep):
    active = current(api)
    identifier, source, message = active
    if not message.startswith(prefix + " "):
        # Missing or truncated provider metadata must never turn a still-live
        # checkpoint into a silent success or a guess about the rollback ID.
        public = read(BUILD)
        if public.get("attempt") == prefix and public.get("stock_checkpoint") is True:
            raise DeployRefused("checkpoint still visible without matching deployment metadata")
        print("No active checkpoint from this attempt. Leaving production untouched.")
        return False
    recorded, target, sha, fingerprint = message[len(prefix) + 1:].split()
    if (recorded != source or not DEPLOYMENT.fullmatch(target) or identifier == target
            or not SHA_RE.fullmatch(sha) or sha == source or not re.fullmatch("[a-f0-9]{64}", fingerprint)):
        raise DeployRefused("invalid checkpoint recovery reference")
    path = "/deployments/" + target
    prior = production(api(path))
    if prior[:2] != (target, sha) or prior[2].startswith("SDW checkpoint "):
        raise DeployRefused("rollback target is not the pinned full publication")
    # A successful upload can take time to propagate. Never roll back over a
    # replacement deployment, including a full upload with the same Git SHA.
    for delay in (0, *BACKOFF):
        sleep(delay)
        try:
            build = read(BUILD)
        except DeployRefused:
            continue
        if (build.get("stock_checkpoint") is True and build.get("sha") == source
                and build.get("tested_sha") == tested and build.get("attempt") == prefix):
            break
    else:
        raise DeployRefused("could not prove the active public checkpoint")
    if current(api) != active:
        raise DeployRefused("another deployment took over. Refusing rollback.")
    # One request only. A lost response is ambiguous. Never repeat the POST.
    api(path + "/rollback", "POST")
    for delay in (0, *BACKOFF):
        sleep(delay)
        try:
            if current(api)[:2] == (target, sha) and snapshot(read) == (sha, fingerprint):
                print("::warning::Restored and verified the complete pre-checkpoint publication.")
                return True
        except DeployRefused:
            continue
    raise DeployRefused("could not confirm restoration. Inspect the live site before any retry.")


def main(action):
    env = os.environ
    if (env.get("GITHUB_REPOSITORY") != "Excelsior88/stationery-drop-watch"
            or env.get("GITHUB_REF") != "refs/heads/main" or env.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or env.get("GITHUB_WORKFLOW") != "Check stock and deploy site"
            or env.get("TESTED_SHA") != env["GITHUB_SHA"] or not SHA_RE.fullmatch(env["GITHUB_SHA"])):
        raise DeployRefused("unexpected workflow context")
    prefix = f"SDW checkpoint {int(env['GITHUB_RUN_ID'])}/{int(env['GITHUB_RUN_ATTEMPT'])}"
    if action == "pin":
        baseline = Path(env["RUNNER_TEMP"]) / "stock-scan" / "baseline.json"
        print(pin(prefix, env["SOURCE_SHA"], json.loads(baseline.read_text())))
    elif action == "recover":
        if recover(prefix, env["TESTED_SHA"]):
            raise DeployRefused("incomplete scan or publication. The checkpoint was withdrawn.")
    else:
        raise DeployRefused("unknown checkpoint operation")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except DeployRefused as error:
        sys.exit(str(error))
