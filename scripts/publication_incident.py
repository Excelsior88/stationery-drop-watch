"""Manage one bot-owned issue per publication outage, using only fixed status codes."""
import datetime as dt
import http.client
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlencode

REPO = "Excelsior88/stationery-drop-watch"
WEB = f"https://github.com/{REPO}"
BOT = "github-actions[bot]"
MARKER = "<!-- sdw-publication-incident:v1 -->"
TITLE_PREFIX = "SDW publication alarm | "
OWNER = "@Excelsior88"
LABEL = {"fresh": "Fresh", "lag": "Publication lag", "unverified": "Could not verify"}
DISPATCH = {"received": "Received", "missing": "No on-time request", "unverified": "Could not verify"}
CHECK = {"published": "Confirmed", "failed": "Failed", "unverified": "Could not verify"}
DISPATCH_GRACE = dt.timedelta(minutes=5)
CHECKER = "check-and-deploy.yml"
PAGE_SIZE = 50
MAX_BYTES = 8 * 1024 * 1024


class IncidentError(Exception):
    """Controlled diagnostics only. Do not expose issue text, responses or credentials."""


def _request(method, path, payload=None):
    """One request. Never follow redirects or retry an ambiguous issue creation."""
    token = os.environ.get("GH_TOKEN")
    if not token:
        raise IncidentError("Missing issue token")
    conn = http.client.HTTPSConnection("api.github.com", timeout=12)
    try:
        conn.request(method, f"/repos/{REPO}/{path}",
                     body=json.dumps(payload) if payload is not None else None,
                     headers={"Authorization": f"Bearer {token}", "User-Agent": "sdw-publication-monitor",
                              "Accept": "application/vnd.github+json", "Content-Type": "application/json",
                              "X-GitHub-Api-Version": "2026-03-10"})
        response = conn.getresponse()
        if response.status != (201 if method == "POST" else 200):
            raise IncidentError(f"GitHub {method} failed (HTTP {response.status})")
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise IncidentError("GitHub response exceeded the size limit")
        return json.loads(raw)
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise IncidentError(f"Could not confirm GitHub {method}") from None
    finally:
        conn.close()


def github(method, suffix, payload=None):
    return _request(method, "issues" + suffix, payload)


def due_slot(now):
    """Most recent :17 or :47 whose five-minute grace has fully elapsed."""
    cutoff = now.astimezone(dt.timezone.utc) - DISPATCH_GRACE
    return cutoff.replace(second=0, microsecond=0) - dt.timedelta(minutes=(cutoff.minute - 17) % 30)


def _request_seen(slot):
    end = slot + DISPATCH_GRACE
    window = f"{slot:%Y-%m-%dT%H:%M:%SZ}..{end:%Y-%m-%dT%H:%M:%SZ}"
    query = urlencode({"event": "workflow_dispatch", "branch": "main", "created": window,
                       "exclude_pull_requests": "true", "per_page": 100})
    result = _request("GET", f"actions/workflows/{CHECKER}/runs?{query}")
    rows = result.get("workflow_runs") if isinstance(result, dict) else None
    # A normal five-minute window has zero or one request. Never infer a miss
    # from truncated history, a partial page or unexpected response data.
    if (not isinstance(rows, list) or type(result.get("total_count")) is not int
            or result["total_count"] != len(rows) or len(rows) > 100):
        raise IncidentError("Incomplete checker history")
    seen = False
    for row in rows:
        if (not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] <= 0
                or not all(isinstance(row.get(k), str) and row[k]
                           for k in ("path", "event", "head_branch", "created_at"))):
            raise IncidentError("Invalid checker record")
        if (row["event"] != "workflow_dispatch" or row["head_branch"] != "main"
                or row["path"] != f".github/workflows/{CHECKER}"):
            continue
        # created_at, unlike run_started_at, cannot move a queue delay or a
        # rerun into another slot. Completion is separate from dispatch.
        stamp = row["created_at"]
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", stamp):
            raise IncidentError("Invalid checker timestamp")
        created = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if slot <= created <= end:
            seen = True
    return seen


def dispatch_check(slot):
    """Repeat a negative or uncertain read once, holding the same slot fixed."""
    for attempt in range(2):
        if attempt:
            time.sleep(10)
        try:
            if _request_seen(slot):
                return "received"
            status = "missing"
        except (IncidentError, ValueError, OverflowError):
            status = "unverified"
    return status


def _confirmed_publication(run_id):
    # A successful workflow can be a test ping, a held snapshot, or a
    # superseded revision. None of those can resolve a previous failure.
    result = _request("GET", f"actions/runs/{run_id}/jobs?filter=latest&per_page=100")
    jobs = result.get("jobs") if isinstance(result, dict) else None
    if (not isinstance(jobs, list) or not jobs or type(result.get("total_count")) is not int
            or len(jobs) != result["total_count"] or not all(isinstance(j, dict) for j in jobs)):
        raise IncidentError("Incomplete checker job history")
    for job in jobs:
        if job.get("name") == "publish" and job.get("conclusion") == "skipped":
            return False
        if job.get("name") != "publish / deploy" or job.get("conclusion") != "success":
            continue
        if not isinstance(job.get("steps"), list):
            raise IncidentError("Incomplete checker steps")
        for step in job["steps"]:
            if isinstance(step, dict) and step.get("name") == "Confirm the live build and measure both feed ages":
                if step.get("conclusion") in ("success", "skipped"):
                    return step["conclusion"] == "success"
    raise IncidentError("Unknown checker publication outcome")


def _checker_result(failed_id):
    # Independent of the due slot. A failure can arrive inside the five-minute
    # grace period, and a new request can arrive while the failure is ongoing.
    limit = 8
    query = urlencode({"event": "workflow_dispatch", "branch": "main",
                       "exclude_pull_requests": "true", "per_page": limit})
    result = _request("GET", f"actions/workflows/{CHECKER}/runs?{query}")
    rows = result.get("workflow_runs") if isinstance(result, dict) else None
    if (not isinstance(rows, list) or type(result.get("total_count")) is not int
            or len(rows) != min(limit, result["total_count"])):
        raise IncidentError("Incomplete checker outcomes")
    for row in rows:
        if (not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] <= 0
                or row.get("path") != f".github/workflows/{CHECKER}"
                or row.get("event") != "workflow_dispatch" or row.get("head_branch") != "main"):
            raise IncidentError("Invalid checker outcome")

    # Newest dispatch wins. A delayed completion notification must not undo
    # a later recovery. Conversely, stale API history must not hide the event.
    for row in sorted(rows, key=lambda r: r["id"], reverse=True):
        if row["id"] < failed_id or (row["id"] == failed_id and row.get("run_attempt") == 1):
            return "failed"
        if row.get("status") in ("queued", "in_progress", "waiting", "pending", "requested"):
            if row.get("run_attempt", 1) != 1 or row["id"] == failed_id:
                return "unverified"
            continue
        if row.get("status") != "completed":
            raise IncidentError("Invalid checker state")
        if row.get("conclusion") in ("failure", "timed_out", "cancelled", "startup_failure",
                                     "action_required", "stale"):
            return "failed"
        if row.get("conclusion") != "success":
            raise IncidentError("Unconfirmed checker result")
        if _confirmed_publication(row["id"]):
            return "published"
    return "failed" if failed_id else "unverified"


def checker_result():
    event_id = os.getenv("FAILED_CHECKER_ID", "")
    if event_id and not re.fullmatch(r"[1-9][0-9]{0,19}", event_id):
        raise IncidentError("Invalid completion event ID")
    for attempt in range(2):
        if attempt:
            time.sleep(10)
        try:
            result = _checker_result(int(event_id or 0))
            if result != "unverified":
                return result
        except IncidentError:
            pass
    return "unverified"


def bot_issue(issue):
    user = issue.get("user")
    return ("pull_request" not in issue and isinstance(user, dict)
            and user.get("login") == BOT and user.get("type") == "Bot")


def marked(issue):
    body = issue.get("body")
    return isinstance(body, str) and body.splitlines()[:1] == [MARKER]


def current_issue():
    # Use the issues list, not the eventually indexed search API. The creator
    # filter is an optimization. Independently verify authorship and marker.
    current = None
    for page in range(1, 11):
        rows = github("GET", f"?state=open&creator=github-actions%5Bbot%5D&per_page={PAGE_SIZE}&page={page}")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise IncidentError("Invalid issue list")
        for issue in rows:
            if not bot_issue(issue) or issue.get("state") != "open":
                continue
            if not marked(issue):
                # A title alone never grants permission to edit or close an issue.
                if str(issue.get("title", "")).startswith(TITLE_PREFIX):
                    raise IncidentError("A possible publication incident lost its marker. Review before writing.")
                continue
            if current is not None:
                raise IncidentError("Multiple open publication incidents. Review them manually.")
            current = issue
        if len(rows) < PAGE_SIZE:
            return current
    raise IncidentError("Issue listing incomplete. Refusing to create a duplicate.")


def number(issue):
    value = issue.get("number")
    if type(value) is not int or value < 1:
        raise IncidentError("Invalid incident number")
    return value


def validate(stock, ink, run_id):
    if stock not in LABEL or ink not in LABEL or not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise IncidentError("Missing or invalid probe results or run ID")


def reconcile(stock, ink, run_id, dispatch, check):
    validate(stock, ink, run_id)
    if dispatch not in DISPATCH:
        raise IncidentError("Invalid dispatch status")
    if check not in CHECK:
        raise IncidentError("Invalid checker result")
    healthy = stock == ink == "fresh" and dispatch == "received" and check == "published"
    issue = current_issue()
    if healthy and issue is None:
        return "healthy", None

    title = f"{TITLE_PREFIX}Stock — {LABEL[stock]} | Ink — {LABEL[ink]}"
    title += f" | Checker request — {DISPATCH[dispatch]}"
    title += f" | Checker result — {CHECK[check]}"
    if issue and not healthy and issue.get("title") == title:
        return "ongoing", number(issue)

    run = f"{WEB}/actions/runs/{run_id}"
    # Preserve the first run link across changes without copying user-editable Markdown.
    first = run_id
    if issue:
        opened = re.search(r"\[First observed\]\(" + re.escape(WEB) + r"/actions/runs/([0-9]+)\)", issue["body"])
        if opened:
            first = opened.group(1)
    # Mention the owner only on creation. Delivery still depends on notification settings.
    attention = f"{OWNER} please check the stock monitor.\n\n" if issue is None else ""
    body = (f"{MARKER}\n\n{attention}**Stock** — {LABEL[stock]}  \n**Ink** — {LABEL[ink]}  \n"
            f"**Checker request** — {DISPATCH[dispatch]}  \n**Checker result** — {CHECK[check]}\n\n"
            f"[First observed]({WEB}/actions/runs/{first}) · [Probe details]({run}) · [Monitor history]({WEB}/actions/workflows/publication-lag.yml)\n\n")
    if healthy:
        # Record recovery and close in one write so a retry cannot double-post a comment.
        body += "Recovered. The checker confirmed publication, the due request arrived and both feeds are fresh."
        title = TITLE_PREFIX + "Recovered"
    else:
        body += "See the run summary for the affected checks."

    payload = {"title": title, "body": body}
    if healthy:
        payload.update(state="closed", state_reason="completed")
    if issue:
        saved = github("PATCH", f"/{number(issue)}", payload)
    else:
        saved = github("POST", "", payload)
    if (not isinstance(saved, dict) or not bot_issue(saved) or not marked(saved)
            or saved.get("title") != title or (attention and attention.strip() not in saved["body"])
            or saved.get("state") != ("closed" if healthy else "open")
            or (issue and number(saved) != number(issue))):
        raise IncidentError("GitHub did not confirm the incident update")
    return ("recovered" if healthy else "updated" if issue else "opened"), number(saved)


def main():
    stock, ink = os.getenv("STOCK_STATUS", ""), os.getenv("INK_STATUS", "")
    try:
        run_id = os.getenv("GITHUB_RUN_ID", "")
        validate(stock, ink, run_id)
        # Always query at report time, including failed-job-only retries.
        slot = due_slot(dt.datetime.now(dt.timezone.utc))
        dispatch = dispatch_check(slot)
        check = checker_result()
        action, issue = reconcile(stock, ink, run_id, dispatch, check)
    except IncidentError as exc:
        print(f"::error title=Publication incident reporting failed::{exc}")
        return 1

    result = f"Publication monitor {action}. Stock — {LABEL[stock]}. Ink — {LABEL[ink]}."
    result += f" Checker request due at {slot:%Y-%m-%d %H:%M} UTC — {DISPATCH[dispatch]}."
    result += f" Checker result — {CHECK[check]}."
    if dispatch == "missing":
        result += " No matching request within five minutes. Check the stock timer and Actions history."
    elif dispatch == "unverified":
        result += " Could not verify Actions history. Check API availability and read access."
    if issue:
        result += f" {WEB}/issues/{issue}"
    if dest := os.getenv("GITHUB_STEP_SUMMARY"):
        Path(dest).write_text(result + "\n", encoding="utf-8")
    if action == "opened":
        print(f"::error title=New publication incident::{result}")
        return 1
    print(f"::notice::{result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
