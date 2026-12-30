"""Manage one bot-owned issue per publication outage, using only fixed status codes."""
import http.client
import json
import os
import re
from pathlib import Path

REPO = "Excelsior88/stationery-drop-watch"
WEB = f"https://github.com/{REPO}"
BOT = "github-actions[bot]"
MARKER = "<!-- sdw-publication-incident:v1 -->"
TITLE_PREFIX = "SDW publication alarm | "
OWNER = "@Excelsior88"
LABEL = {"fresh": "Fresh", "lag": "Publication lag", "unverified": "Could not verify"}
PAGE_SIZE = 50


class IncidentError(Exception):
    """Controlled diagnostics only. Do not expose issue text, responses or credentials."""


def github(method, suffix, payload=None):
    """One request. Never follow redirects or retry an ambiguous issue creation."""
    token = os.environ.get("GH_TOKEN")
    if not token:
        raise IncidentError("Missing issue token")
    conn = http.client.HTTPSConnection("api.github.com", timeout=12)
    try:
        conn.request(method, f"/repos/{REPO}/issues{suffix}",
                     body=json.dumps(payload) if payload is not None else None,
                     headers={"Authorization": f"Bearer {token}", "User-Agent": "sdw-publication-monitor",
                              "Accept": "application/vnd.github+json", "Content-Type": "application/json",
                              "X-GitHub-Api-Version": "2026-03-10"})
        response = conn.getresponse()
        if response.status != (201 if method == "POST" else 200):
            raise IncidentError(f"GitHub issue {method} failed (HTTP {response.status})")
        return json.loads(response.read(8 * 1024 * 1024))
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise IncidentError(f"Could not confirm GitHub issue {method}") from None
    finally:
        conn.close()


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


def reconcile(stock, ink, run_id):
    if stock not in LABEL or ink not in LABEL or not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise IncidentError("Missing or invalid probe results or run ID")
    healthy = stock == ink == "fresh"
    issue = current_issue()
    if healthy and issue is None:
        return "healthy", None

    title = f"{TITLE_PREFIX}Stock — {LABEL[stock]} | Ink — {LABEL[ink]}"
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
    attention = f"{OWNER} please check the public feeds.\n\n" if issue is None else ""
    body = (f"{MARKER}\n\n{attention}**Stock** — {LABEL[stock]}  \n**Ink** — {LABEL[ink]}\n\n"
            f"[First observed]({WEB}/actions/runs/{first}) · [Probe details]({run}) · [Monitor history]({WEB}/actions/workflows/publication-lag.yml)\n\n")
    if healthy:
        # Record recovery and close in one write so a retry cannot double-post a comment.
        body += "Recovered. Both public feeds are verifiable and below the 75-minute threshold."
        title = TITLE_PREFIX + "Recovered"
    else:
        body += ("Publication lag means a feed is at least 75 minutes old. Could not verify means "
                 "the feed could not be read or validated after retry. Check dispatches, queue wait, "
                 "publication holds and the last successful Pages Direct Upload.")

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
        action, issue = reconcile(stock, ink, os.getenv("GITHUB_RUN_ID", ""))
    except IncidentError as exc:
        print(f"::error title=Publication incident reporting failed::{exc}")
        return 1

    result = f"Publication monitor {action}. Stock — {LABEL[stock]}. Ink — {LABEL[ink]}."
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
