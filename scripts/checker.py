#!/usr/bin/env python3
"""Stationery Drop Watch stock checker.

Reads stores.json, checks every product politely, writes:
  data/stock.json    current status of every tracked product (with timestamps)
  data/changes.json  append-only log of status changes between runs

Politeness: identifies itself with a real User-Agent, obeys robots.txt,
waits >= DELAY seconds between requests to the same host, one worker per host.
When a shop's Cloudflare challenges Python requests, that host falls back to curl (see "Cloudflare challenge fallback").

Status values: in_stock | sold_out | preorder | coming_soon | unknown (+ error)

Prices: Shopify listings also record the price from the same .js response (price_cents, and
price_max_cents when the product's variants differ), but only when the shop's own /meta.json
says it sells in USD (currency). Any other shop, a failed /meta.json, or a non-Shopify check
records no price, so pages can say "see price at the shop" instead of guessing.
"""
import json, os, re, shutil, subprocess, sys, tempfile, time, threading, datetime as dt
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse
import requests
from requests.structures import CaseInsensitiveDict

ROOT = Path(__file__).resolve().parent.parent
# "Agent/<name>" token: Laywine's Terms of Service section 14.4(a) asks automated agents to include it.
UA = "Mozilla/5.0 (compatible; StationeryDropWatch/0.1; Agent/StationeryDropWatch; restock tracker; +https://stationerydropwatch.com/; contact: admin@stationerydropwatch.com)"
DELAY = 2.5          # seconds between requests to one host
TIMEOUT = 25
# A paced shop can sleep without taking a network slot. Keep the previous
# ceiling across all shops, including robots reads, redirects and fallbacks.
MAX_IN_FLIGHT = 10
_request_slots = threading.BoundedSemaphore(MAX_IN_FLIGHT)
# Product token in the User-Agent. A robots.txt group with this name is used
# before the "*" group. Matching is case-insensitive and ignores a /version suffix.
ROBOTS_TOKEN = "stationerydropwatch"
# These three hosts 301 www to the apex. Stock history is keyed by URL, so a
# www row and the apex row are the same listing.
APEX_HOSTS = {
    "www.milligram.com": "milligram.com",
    "www.cultpens.com": "cultpens.com",
    "www.goldspot.com": "goldspot.com",
}


# ---- link-only shops -----------------------------------------------------------------------------
# A store with "link_only": true in stores.json is never requested: no listing check, no robots.txt, no
# /meta.json, no ink scan, no sitemap or discovery fetch. Its product rows stay on the site as plain links
# (build_site.py) with no status. To turn a shop back on after it gives written permission, delete its
# "link_only" and "link_only_reason" lines in stores.json. Nothing else needs to change.
class LinkOnlyHostError(RuntimeError):
    """Raised before any network request to a link-only shop's host."""

def link_only_stores(cfg):
    return [s for s in cfg.get("stores", []) if s.get("link_only")]

STORES_PARSE_COUNT = 0  # tests count stores.json parses; production never reads this


def link_only_ids(cfg=None):
    global STORES_PARSE_COUNT
    if cfg is None:
        STORES_PARSE_COUNT += 1
        cfg = json.loads((ROOT / "stores.json").read_text())
    return {s["id"] for s in link_only_stores(cfg)}

def _host_variants(url):
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return set()
    bare = host[4:] if host.startswith("www.") else host
    return {bare, "www." + bare}

def link_only_hosts(cfg=None):
    """Every hostname (with and without www) of every link-only shop, from its shop URL and its listing URLs."""
    cfg = cfg or json.loads((ROOT / "stores.json").read_text())
    hosts = set()
    for s in link_only_stores(cfg):
        hosts |= _host_variants(s["url"])
        for p in s.get("products", []):
            hosts |= _host_variants(p["url"])
    return hosts

LINK_ONLY_HOSTS = link_only_hosts()

class GuardedSession(requests.Session):
    """requests.Session whose every send, redirect hops included, refuses a link-only host."""
    def send(self, request, **kwargs):
        host = (urlparse(request.url).hostname or "").lower()
        if host in LINK_ONLY_HOSTS:
            raise LinkOnlyHostError(f"{host} is link-only: no requests are made to it")
        if getattr(self, "_sending", False):
            # requests follows redirects inside the first send().
            self.before_redirect(request.url)
            return super().send(request, **kwargs)
        self._sending = True
        try:
            return super().send(request, **kwargs)
        finally:
            self._sending = False

# ---- Cloudflare challenge fallback ---------------------------------------------------------------
# Dec 11-12, 2026: from GitHub-hosted (Azure) runner IPs, many shops' Cloudflare answered Python's
# `requests` with HTTP 403 and "cf-mitigated: challenge", robots.txt included. Measured on one runner at
# the same time, with the same User-Agent and the same URLs: python requests 403 (challenge), the curl
# binary 200. Which runner IPs get challenged changes from run to run. When a host challenges requests,
# the rest of that host's requests this run go through curl instead. Same User-Agent, same robots.txt
# rules, same >= DELAY seconds per host, one request at a time; nothing about the identity changes and
# nothing is solved or replayed. If curl is challenged too, the result is the same 403 as before.
CURL_BIN = shutil.which("curl")
CURL_MAX_REDIRECTS = 5

def is_cf_challenge(resp):
    """True for a Cloudflare managed-challenge answer (cf-mitigated: challenge). A bare 403 is not one."""
    return resp.status_code in (403, 429, 503) and resp.headers.get("cf-mitigated", "").strip().lower() == "challenge"

def curl_fetch(url, timeout=TIMEOUT, before_redirect=None):
    """GET url with the system curl and the checker's User-Agent; returns a requests.Response.

    Redirects are followed here, not by curl, so a link-only host is refused on every hop (the same rule
    GuardedSession enforces). A curl failure raises requests.ConnectionError, like a requests failure.
    """
    if not CURL_BIN:
        raise requests.exceptions.ConnectionError("curl is not installed")
    for _ in range(CURL_MAX_REDIRECTS + 1):
        host = (urlparse(url).hostname or "").lower()
        if host in LINK_ONLY_HOSTS:
            raise LinkOnlyHostError(f"{host} is link-only: no requests are made to it")
        proc = subprocess.run(
            [CURL_BIN, "-sS", "--include", "--max-time", str(timeout), "-A", UA, "-H", "Accept: */*", url],
            capture_output=True, timeout=timeout + 10)
        if proc.returncode != 0:
            raise requests.exceptions.ConnectionError(
                f"curl exit {proc.returncode}: {proc.stderr.decode('utf-8', 'replace').strip()[:200]}")
        raw = proc.stdout
        # --include prints one header block per response; skip any interim 1xx blocks.
        while True:
            head, sep, body = raw.partition(b"\r\n\r\n")
            lines = head.decode("iso-8859-1").split("\r\n")
            status_line = lines[0].split(None, 2)
            if not sep or len(status_line) < 2 or not status_line[1].isdigit():
                raise requests.exceptions.ConnectionError("curl: unreadable response headers")
            if status_line[1].startswith("1") and body.startswith(b"HTTP/"):
                raw = body
                continue
            break
        resp = requests.Response()
        resp.status_code = int(status_line[1])
        resp.reason = status_line[2] if len(status_line) > 2 else ""
        resp.url = url
        resp._content = body
        resp.headers = CaseInsensitiveDict()
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                resp.headers[k.strip()] = v.strip()
        m = re.search(r"charset=([\w-]+)", resp.headers.get("content-type", ""), re.I)
        resp.encoding = m.group(1) if m else "utf-8"
        location = resp.headers.get("location")
        if resp.status_code in (301, 302, 303, 307, 308) and location:
            url = urljoin(url, location)
            if before_redirect is not None:
                before_redirect(url)
            continue
        return resp
    raise requests.exceptions.TooManyRedirects(f"more than {CURL_MAX_REDIRECTS} redirects")

PREORDER_RX = re.compile(r"pre[- ]?order|preorder", re.I)
# "coming soon" / "order starts" mean the shop is not taking orders yet.
# "preview" alone does not: Wonder Pens leaves PREVIEW in titles after launch,
# including on in-stock books, and tags sold-out books out-of-stock.
UNRELEASED_RX = re.compile(r"coming[\s_-]?soon|order starts", re.I)
PREVIEW_RX = re.compile(r"\bpreview\b", re.I)
_SOLD_OUT_TAGS = {"out-of-stock", "outofstock", "sold-out", "soldout"}

def now(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

def canonical_stock_url(url):
    """Rewrite a redundant www host to the apex. Every other URL is unchanged.

    The checker looks up the previous stock row by this key, so a www to apex
    move keeps first_seen and status_since and does not open a new listing.
    """
    if not url:
        return url
    parts = urlparse(url)
    host = APEX_HOSTS.get(parts.netloc.lower())
    if not host:
        return url
    return urlunparse(parts._replace(netloc=host))

def normalize_fetch_url(url):
    """Cache key for one HTTP fetch: lowercased scheme and host, no fragment."""
    parts = urlparse(url)
    path = parts.path or "/"
    query = f"?{parts.query}" if parts.query else ""
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{path}{query}"

def _robots_path(url):
    """Path plus query, the part Google matches. The fragment is left out."""
    parts = urlparse(url)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    return path

def _robots_pattern_matches(pattern, path):
    """Google-style match: anchored at the start, * is any sequence, $ ends the path.

    Without a trailing $, the pattern matches a prefix of the path.
    """
    end = pattern.endswith("$")
    body = pattern[:-1] if end else pattern
    pieces = ["^"]
    for ch in body:
        pieces.append(".*" if ch == "*" else re.escape(ch))
    if end:
        pieces.append("$")
    return re.match("".join(pieces), path) is not None

class Robots:
    """RFC 9309 / Google robots.txt rules.

    * and $ are wildcards. The longest matching pattern wins. An Allow and a
    Disallow of the same length: Allow wins. A StationeryDropWatch group is
    used when one is present; otherwise the * group. An empty file allows all.
    """
    def __init__(self, lines):
        self.groups = []
        agents, rules, delays, started = [], [], [], False

        def flush():
            nonlocal agents, rules, delays, started
            if agents:
                self.groups.append((agents, rules, delays))
            agents, rules, delays, started = [], [], [], False

        for raw in lines:
            line = raw.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            key, val = line.split(":", 1)
            key, val = key.strip().lower(), val.strip()
            if key == "user-agent":
                if started:
                    flush()
                agents.append(val)
                continue
            if not agents:
                continue
            started = True
            # These are optional extensions. Never use them to shorten our own delay.
            if key == "crawl-delay" and re.fullmatch(r"[0-9]+(?:[.][0-9]+)?", val):
                delays.append(float(val))
            if key == "request-rate":
                match = re.fullmatch(r"([0-9]+)\s*/\s*([0-9]+)", val)
                if match:
                    count, seconds = map(float, match.groups())
                    delays.append(seconds / count if count else float("inf"))
            if key not in ("allow", "disallow") or not val:
                continue
            rules.append((key == "allow", val))
        flush()

    def _applicable(self, user_agent, *, timing=False):
        specific = "stationerydropwatch" in (user_agent or "").lower()
        named, star, saw_named = [], [], False
        for agents, paths, delays in self.groups:
            rules = delays if timing else paths
            tokens = [a.split("/")[0].strip().lower() for a in agents]
            if specific and ROBOTS_TOKEN in tokens:
                saw_named = True
                named.extend(rules)
            if "*" in tokens:
                star.extend(rules)
        # A named group is used on its own, even when it has no rules.
        return named if saw_named else star

    def _rules_for(self, user_agent):
        return self._applicable(user_agent)

    def delay_for(self, user_agent):
        return max([DELAY] + self._applicable(user_agent, timing=True))

    def rules_text(self, user_agent):
        """The Allow/Disallow lines that apply to user_agent, one per line (for the robots-block record)."""
        return "\n".join(f"{'Allow' if allow else 'Disallow'}: {pattern}" for allow, pattern in self._rules_for(user_agent))

    def allowed(self, user_agent, url):
        path = _robots_path(url)
        best_len, best_allow = -1, True
        for allow, pattern in self._rules_for(user_agent):
            if not _robots_pattern_matches(pattern, path):
                continue
            length = len(pattern)
            if length > best_len or (length == best_len and allow):
                best_len, best_allow = length, allow
        return best_allow

# ---- robots.txt blocks -----------------------------------------------------------------------------
# When a shop's robots.txt starts disallowing our checker, data/robots-blocks.json keeps a dated record
# (first_detected, last_seen, sample URLs, the robots.txt text and the rules that applied to us). It is NOT
# published: build_site.py copies only named files into site/data/. Each new block or clear is also an
# "events" entry with review "pending" for the CEO, who asks the owner about a Transparency entry.
# Nothing is emailed or posted, and the Transparency page is never edited from here.
ROBOTS_DISALLOWED = "disallowed by robots.txt"
ROBOTS_UNAVAILABLE = "robots.txt unavailable"


def failure_reason(exc):
    """Keep diagnostics bounded. Transport errors may echo private request details."""
    if isinstance(exc, PermissionError) and exc.args == (ROBOTS_DISALLOWED,):
        return ROBOTS_DISALLOWED
    if isinstance(exc, (TimeoutError, requests.Timeout)):
        return "TimeoutError: request timed out"
    if isinstance(exc, ValueError):
        return "invalid response"
    return "request failed"

ROBOTS_BLOCKS_FILE = ROOT / "data" / "robots-blocks.json"
def robots_cache_path():
    override = os.environ.get("SDW_ROBOTS_CACHE")
    if override:
        return Path(override)
    if "unittest" in sys.modules or "pytest" in sys.modules:
        return Path(tempfile.gettempdir()) / "sdw-robots-cache.json"
    return ROOT / "data" / "robots-cache.json"


ROBOTS_CACHE_FILE = ROOT / "data" / "robots-cache.json"
ROBOTS_CACHE_TTL = dt.timedelta(hours=24)
# Only an explicitly missing file or a fresh policy can lift an access denial.
ROBOTS_ABSENT = (404, 410)
ROBOTS_DENIED = (401, 403)
ROBOTS_SNAPSHOT_MAX = 20000   # characters of robots.txt kept per record
ROBOTS_SAMPLE_URLS = 5
_robots_lock = threading.Lock()
ROBOTS_HITS = {}              # this run: host base -> {"urls": [...], "robots_txt": str, "rules": str}
ROBOTS_PAUSED = {}            # this run: host base -> reason when permission is uncertain

def note_robots_block(host, url):
    with _robots_lock:
        hit = ROBOTS_HITS.setdefault(host.base, {"urls": [], "robots_txt": getattr(host, "robots_text", "")[:ROBOTS_SNAPSHOT_MAX],
                                                 "rules": host.robots.rules_text(UA)[:ROBOTS_SNAPSHOT_MAX]})
        if url not in hit["urls"] and len(hit["urls"]) < ROBOTS_SAMPLE_URLS:
            hit["urls"].append(url)

def store_host_base(store):
    return "https://www.1101.com" if store.get("platform") == "hobonichi" else store["url"].rstrip("/")

def robots_blocked_now(stores, results, hits):
    """store_id -> this run's block facts, for every checked store with at least one robots-disallowed row."""
    rows = {}
    for r in results:
        rows.setdefault(r["store_id"], []).append(r)
    out = {}
    for st in stores:
        mine = rows.get(st["id"], [])
        bad = [r for r in mine if ROBOTS_DISALLOWED in (r.get("error") or "")]
        if not bad:
            continue
        hit = hits.get(store_host_base(st), {})
        out[st["id"]] = {"store": st["name"], "url": st["url"], "scope": "whole store" if len(bad) == len(mine) else "some listings",
                         "blocked_listings": len(bad), "checked_listings": len(mine),
                         "sample_urls": (hit.get("urls") or [r["url"] for r in bad])[:ROBOTS_SAMPLE_URLS],
                         "robots_txt": hit.get("robots_txt", ""), "rules_for_us": hit.get("rules", "")}
    return out

def update_robots_blocks(doc, blocked, checked_ids, at):
    """Pure: the next robots-blocks document. A new block (or a block after a clear) adds an entry and a
    pending event; a block that continues only moves last_seen (and the counts); a checked store whose rows are
    all allowed again is marked cleared with a pending event. Stores not checked this run are left alone."""
    doc = json.loads(json.dumps(doc or {}))
    doc.setdefault("_note", "Not published. Written by scripts/checker.py. events[].review: pending until the CEO has asked the owner about a Transparency entry; then set it to the decision.")
    blocks, events = doc.setdefault("blocks", {}), doc.setdefault("events", [])
    for sid, b in blocked.items():
        cur = blocks.get(sid)
        if cur and cur.get("status") == "blocked":
            cur.update(last_seen=at, scope=b["scope"], blocked_listings=b["blocked_listings"], checked_listings=b["checked_listings"])
            continue
        entry = {"store_id": sid, "store": b["store"], "url": b["url"], "status": "blocked", "first_detected": at, "last_seen": at,
                 "cleared_at": None, "scope": b["scope"], "blocked_listings": b["blocked_listings"], "checked_listings": b["checked_listings"],
                 "sample_urls": b["sample_urls"], "robots_txt_at_detection": b["robots_txt"], "rules_for_us_at_detection": b["rules_for_us"]}
        if cur and cur.get("cleared_at"):
            entry["previously_cleared_at"] = cur["cleared_at"]
        blocks[sid] = entry
        events.append({"at": at, "kind": "blocked", "store_id": sid, "store": b["store"], "scope": b["scope"],
                       "sample_urls": b["sample_urls"], "review": "pending"})
    for sid, cur in blocks.items():
        if cur.get("status") == "blocked" and sid in checked_ids and sid not in blocked:
            cur.update(status="cleared", cleared_at=at)
            events.append({"at": at, "kind": "cleared", "store_id": sid, "store": cur.get("store"), "review": "pending"})
    return doc

def write_robots_blocks(stores, results, at, path=None):
    path = path or ROBOTS_BLOCKS_FILE
    try:
        old = json.loads(path.read_text()) if path.exists() else {}
        checked = {s["id"] for s in stores if not s.get("link_only") and s.get("platform") in ("shopify", "hobonichi")}
        # A pause is not evidence that a previously observed rule was lifted.
        checked.difference_update(r["store_id"] for r in results if r.get("robots_paused"))
        blocked = robots_blocked_now(stores, results, dict(ROBOTS_HITS))
        new = update_robots_blocks(old, blocked, checked, at)
        if new != old or not path.exists():
            path.write_text(json.dumps(new, indent=1, ensure_ascii=False) + "\n")
        for e in new["events"][len(old.get("events", [])):]:
            print(f"::warning::robots.txt {e['kind']}: {e['store']} ({e['store_id']}) - see data/robots-blocks.json")
    except Exception as exc:  # never let the record stop a stock check
        print(f"robots-blocks record skipped: {failure_reason(exc)}")

def _parse_cache_time(value):
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def load_robots_cache(path=None):
    path = Path(path or robots_cache_path())
    try:
        doc = json.loads(path.read_text()) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}
    return doc if isinstance(doc, dict) else {}


def usable_robots_body(text):
    """An empty or comments-only file is valid. A login page is not a policy."""
    if not isinstance(text, str):
        return False
    has_content = has_directive = False
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.partition("#")[0].strip()
        if not line:
            continue
        if line.startswith("<"):
            return False
        has_content = True
        key, _, value = line.partition(":")
        if key.strip().lower() in ("user-agent", "sitemap") and value.strip():
            has_directive = True
    return not has_content or has_directive


def robots_denied(entry):
    # Legacy checkers saved HTTP denials as an empty allow-all policy.
    return isinstance(entry, dict) and bool(
        entry.get("access_denied") or entry.get("status") in ROBOTS_DENIED)


def cached_robots_policy(base, now=None, path=None):
    """A still-valid cached robots policy, or None."""
    entry = load_robots_cache(path).get(base)
    if not isinstance(entry, dict) or robots_denied(entry):
        return None
    if entry.get("status") != 200 and entry.get("status") not in ROBOTS_ABSENT:
        return None
    if entry["status"] == 200 and not usable_robots_body(entry.get("body")):
        return None  # Older caches could contain a challenge page under HTTP 200.
    fetched = _parse_cache_time(entry.get("fetched_at"))
    if fetched is None:
        return None
    now = now or dt.datetime.now(dt.timezone.utc)
    if now - fetched > ROBOTS_CACHE_TTL:
        return None
    return entry


def remember_robots_policy(base, status, body, path=None):
    """A None status records a pause without inventing a policy or a response."""
    path = Path(path or robots_cache_path())
    with _robots_lock:
        doc = load_robots_cache(path)
        if status is None or status in ROBOTS_DENIED:
            # Preserve the last policy and its original age. A later transient
            # error must not reactivate it after a denial.
            prior = doc.get(base)
            if robots_denied(prior):
                return
            doc[base] = dict(prior if isinstance(prior, dict) else {}, access_denied=True)
        elif status == 200 or status in ROBOTS_ABSENT:
            doc[base] = {
                "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "status": status,
                "body": body if status == 200 else "",
            }
        else:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        # The foreground checkpoint can read this while other shops finish.
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            temp = Path(directory) / path.name
            temp.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
            temp.replace(path)


def robots_lines_from_cache(entry):
    if not entry:
        return []
    if entry.get("status") == 200:
        return str(entry.get("body") or "").lstrip("\ufeff").splitlines()
    return []


class Host:
    """Per-host session, robots.txt, rate limit, and a per-run fetch cache.

    The cache is keyed by the normalized URL. Two listings that share a
    Shopify .js endpoint (or any other exact fetch URL) hit the network once.
    A cache hit does not wait out the host delay and does not retry an error.
    A Cloudflare challenge answer to requests (cf-mitigated: challenge) is tried
    once through curl; if curl gets through, the rest of the host's run uses curl.
    A connection error is tried once more, then that host does not retry again
    this run. There are no connection retries for robots.txt and no retries
    for plain HTTP errors.

    Every unresolved robots.txt pause suspends cached permission for this host.
    A fresh policy or an absent file (404 or 410) clears the pause.
    A transient failure can use a still-valid policy without a later denial.
    During a pause prior observations are history only.
    """
    def __init__(self, base):
        if (urlparse(base).hostname or "").lower() in LINK_ONLY_HOSTS:
            raise LinkOnlyHostError(f"{base} is link-only: no requests are made to it")
        self.base = base
        self.s = GuardedSession()
        self.s.headers["User-Agent"] = UA
        self.s.before_redirect = self.before_redirect
        self.last = None
        self.delay = DELAY
        self.cache = {}
        self.retry_spent = False  # one connection-error retry per host per run
        self.transport = "requests"   # "curl" once this host has challenged requests and curl got through
        self.curl_tried = False       # curl is tried at most once per host per run
        self.robots_paused = False
        self.robots_pause_reason = None
        self.robots_source = "live"
        lines, text = self._read_robots()
        self.robots = Robots(lines)
        self.robots_text = text
        self.delay = self.robots.delay_for(UA)
        if self.delay > TIMEOUT:
            self.pause_for_rate()

    def pause_for_rate(self):
        self._pause_robots("robots.txt rate cannot fit the check budget")

    def _read_robots(self):
        url = f"{self.base}/robots.txt"
        try:
            response = self.get(url, check_robots=False, retry=False)
        except Exception as exc:
            return self._robots_fallback(failure_reason(exc))
        status = response.status_code
        if response.headers.get("cf-mitigated", "").strip().lower() == "challenge":
            return self._pause_robots(f"HTTP {status}")
        if status == 200:
            content_type = response.headers.get("Content-Type", "").lower().split(";")[0].strip()
            text = response.text.lstrip("\ufeff")
            if content_type in ("text/html", "application/xhtml+xml") or not usable_robots_body(text):
                return self._pause_robots("unexpected robots.txt response")
            remember_robots_policy(self.base, 200, text)
            self.robots_source = "live"
            return text.splitlines(), text
        if status in ROBOTS_ABSENT:
            remember_robots_policy(self.base, status, "")
            self.robots_source = "absent"
            return [], ""
        if status == 429 or status >= 500:
            return self._robots_fallback(f"HTTP {status}")
        return self._pause_robots(f"HTTP {status}")

    def _robots_fallback(self, reason):
        cached = cached_robots_policy(self.base)
        if cached:
            self.robots_source = "cache"
            print(f"::notice::{self.base}: robots.txt {reason}; using cached policy from {cached.get('fetched_at')}")
            lines = robots_lines_from_cache(cached)
            return lines, "\n".join(lines)
        return self._pause_robots(reason)

    def _pause_robots(self, reason):
        # Persist the decision, independent of HTTP status. This also covers
        # HTML served as 200 and prevents a later outage reviving a cached allow.
        try:
            remember_robots_policy(self.base, None, "")
        except OSError:
            print(f"::warning::{self.base}: could not save robots.txt denial")
        self.robots_paused = True
        self.robots_pause_reason = reason
        self.robots_source = "paused"
        ROBOTS_PAUSED[self.base] = reason
        print(f"::warning::{self.base}: robots.txt {reason}; pausing checks and keeping the last known stock")
        return ["User-agent: *", "Disallow: /"], ""

    def allowed(self, url):
        if self.robots_paused:
            return False
        return self.robots.allowed(UA, url)

    def before_redirect(self, url):
        target = urlparse(url)
        if (target.hostname or "").lower() in LINK_ONLY_HOSTS:
            raise LinkOnlyHostError("link-only redirect")
        if target.scheme not in ("http", "https") or target.hostname not in _host_variants(self.base):
            raise PermissionError("redirect outside the shop's robots policy")
        if hasattr(self, "robots") and not self.allowed(url):
            note_robots_block(self, url)
            raise PermissionError(ROBOTS_DISALLOWED)
        time.sleep(self.delay)

    def _send(self, url):
        """One HTTP GET. requests first; after a Cloudflare challenge, curl for the rest of this host's run."""
        if self.transport == "curl":
            return curl_fetch(url, before_redirect=self.before_redirect)
        resp = self.s.get(url, timeout=TIMEOUT)
        if self.curl_tried or not CURL_BIN or not is_cf_challenge(resp):
            return resp
        self.curl_tried = True
        host = urlparse(url).hostname
        time.sleep(self.delay)  # the extra request still waits out the per-host delay
        robots = url == f"{self.base}/robots.txt"
        try:
            via_curl = curl_fetch(url, before_redirect=self.before_redirect)
        except Exception:
            # A failed challenge response must not turn a robots denial into
            # a temporary error that could allow use of a cached policy.
            if robots:
                return resp
            raise
        if robots:
            if via_curl.status_code in ROBOTS_DENIED:
                return via_curl
            # Keep the challenge signal on a transient second response too.
            if via_curl.status_code == 429 or via_curl.status_code >= 500:
                return resp
            if resp.status_code == 403 and (
                    via_curl.status_code != 200
                    or via_curl.headers.get("cf-mitigated", "").strip().lower() == "challenge"
                    or "text/html" in via_curl.headers.get("Content-Type", "").lower()):
                return resp
        worked = not is_cf_challenge(via_curl) and via_curl.status_code != 403
        if worked:
            self.transport = "curl"
        print(f"::notice::{host}: python requests got HTTP {resp.status_code} cf-mitigated=challenge "
              f"(cf-ray {resp.headers.get('cf-ray', '?')}); curl with the same User-Agent got HTTP {via_curl.status_code}"
              f"{'; using curl for this host' if worked else '; keeping the requests result'}")
        return via_curl if worked else resp

    def get(self, url, check_robots=True, retry=True):
        key = normalize_fetch_url(url)
        if key in self.cache:
            hit = self.cache[key]
            if isinstance(hit, BaseException):
                raise hit
            return hit
        if self.robots_paused:
            raise PermissionError(f"{ROBOTS_UNAVAILABLE}: {self.robots_pause_reason}")
        if check_robots and not self.allowed(url):
            note_robots_block(self, url)
            raise PermissionError(ROBOTS_DISALLOWED)
        # may_retry is fixed for this call. Spending it on the first failure
        # still lets this call try once more, and stops every later call.
        may_retry = bool(retry) and not self.retry_spent
        last_exc = None
        for attempt in (0, 1):
            wait = 0 if self.last is None else self.last + self.delay - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                with _request_slots:
                    resp = self._send(url)
            except (LinkOnlyHostError, PermissionError) as exc:
                self.cache[key] = exc
                self.last = time.monotonic()
                raise
            except Exception as exc:
                self.last = time.monotonic()
                last_exc = exc
                if attempt == 0 and may_retry:
                    self.retry_spent = True
                    continue
                self.retry_spent = True
                self.cache[key] = exc
                raise
            # 4xx and 5xx come back as a response. They are not retried.
            self.cache[key] = resp
            self.last = time.monotonic()
            return resp
        raise last_exc

def _sold_out_tag(tag):
    return re.sub(r"[\s_]+", "-", str(tag).strip().lower()) in _SOLD_OUT_TAGS

def unavailable_status(text, tags):
    """Status for a Shopify product or variant that cannot be bought.

    An out-of-stock tag wins over a leftover PREVIEW in the title. Wording that
    says the item is not released yet ("coming soon", "order starts") still
    means coming_soon, and a PREVIEW title with no sold-out tag does too.
    """
    tags = [str(t) for t in (tags or [])]
    if UNRELEASED_RX.search(text or "") or any(UNRELEASED_RX.search(t) for t in tags):
        return "coming_soon"
    if any(_sold_out_tag(t) for t in tags):
        return "sold_out"
    if PREVIEW_RX.search(text or "") or any(PREVIEW_RX.search(t) for t in tags):
        return "coming_soon"
    return "sold_out"

def named_variants_disagree(js):
    """True when one Shopify product lists different designs and they are not all available or all unavailable."""
    flags = []
    for v in js.get("variants") or []:
        name = (v.get("public_title") or v.get("title") or "").strip()
        if name and name not in ("Default Title", "-"):
            flags.append(bool(v.get("available")))
    return len(flags) > 1 and len(set(flags)) > 1


def shopify_variant_error(listing):
    """A catalog can specify a variant on a bare URL. An explicit query must agree."""
    vid = listing.get("variant_id")
    query = urlparse(listing["url"]).query
    if vid is None and not query:
        return None
    if type(vid) is not int or vid < 1:
        return "variant ID missing or invalid"
    if query and query != f"variant={vid}":
        return f"variant {vid} does not match the listing URL"
    return None


def classify_shopify_listing(js, listing):
    """A redirect can return valid stock data for a different product."""
    product = re.fullmatch(r"/products/([^/]+)", urlparse(listing["url"]).path)
    if not product or not isinstance(js, dict) or js.get("handle") != product.group(1):
        return None, "Shopify product handle mismatch"
    vid = listing.get("variant_id")
    if vid is None:
        return classify_shopify(js), None
    result = classify_shopify_variant(js, vid)
    if result is None:
        return None, f"variant {vid} no longer on this product"
    return result, None


def shopify_variants(js):
    """Missing fields and strings such as 'false' are never stock evidence."""
    if not isinstance(js, dict) or not isinstance(js.get("title"), str) or not js["title"].strip():
        raise ValueError("missing Shopify product title")
    variants = js.get("variants")
    if (not isinstance(variants, list) or not variants
            or any(not isinstance(v, dict) or type(v.get("available")) is not bool for v in variants)):
        raise ValueError("missing or invalid Shopify variant availability")
    if "available" in js and type(js["available"]) is not bool:
        raise ValueError("invalid Shopify product availability")
    return variants


def classify_shopify(js):
    variants = shopify_variants(js)
    avail = [v for v in variants if v.get("available")]
    if "available" in js and js["available"] != bool(avail):
        raise ValueError("inconsistent Shopify product and variant availability")
    tags = list(js.get("tags") or [])
    text = " ".join([js.get("title", "")] + [v.get("title") or "" for v in variants] + tags)
    if named_variants_disagree(js):
        return "unknown", len(avail), len(variants), re.sub(r"<[^>]+>", "", js.get("title", ""))
    if js.get("available") or avail:
        status = "preorder" if PREORDER_RX.search(text) else "in_stock"
    else:
        status = unavailable_status(text, tags)
    return status, len(avail), len(variants), re.sub(r"<[^>]+>", "", js.get("title", ""))

def variant_own_text(v):
    """The words that belong to this variant only: its title and option values.

    A product can sell an in-stock copy and a preorder copy side by side (Archer and Olive
    "In Stock - Ships Now" next to "Preorder Only - Ships Mid February"). The product title
    is shared, so preorder wording is read from the variant itself.
    """
    return " ".join(str(v.get(k) or "") for k in ("public_title", "title", "option1", "option2", "option3"))

# Shopify's placeholder name for a product that has only one variant. It is not a color or size.
PLACEHOLDER_VARIANT_TITLES = {"default title", "default"}

def variant_display_name(v):
    """The variant name a visitor should see, or "" when Shopify only sent its placeholder."""
    name = (v.get("public_title") or v.get("title") or "").strip()
    return "" if name.lower() in PLACEHOLDER_VARIANT_TITLES else name

def classify_shopify_variant(js, vid):
    """One size/paper option of a multi-variant product (e.g. a notebook sold in A5 and B5).
    Returns None if the variant id isn't on the product any more."""
    matches = [v for v in shopify_variants(js) if type(v.get("id")) is int and v["id"] == vid]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("duplicate Shopify variant")
    v = matches[0]
    title = re.sub(r"<[^>]+>", "", js.get("title", ""))
    vname = variant_display_name(v)
    if vname:
        title = title + " · " + vname
    tags = list(js.get("tags") or [])
    own = variant_own_text(v)
    if v.get("available"):
        status = "preorder" if PREORDER_RX.search(own) else "in_stock"
    else:
        status = unavailable_status(title + " " + own + " " + " ".join(tags), tags)
    return status, int(bool(v.get("available"))), 1, title

def shopify_price(js, vid=None):
    """(price_cents, price_max_cents) from one product .js, or None. Prices are integer cents.
    For one tracked variant, that variant's price. For a whole product, the available
    variants' prices (all variants when none is available)."""
    variants = js.get("variants") or []
    if vid:
        vs = [v for v in variants if v.get("id") == vid]
    else:
        vs = [v for v in variants if v.get("available")] or variants
    cents = [v["price"] for v in vs if isinstance(v.get("price"), int) and v["price"] > 0]
    if not cents: return None
    return min(cents), max(cents)

def shop_currency(h, base):
    """The shop's selling currency from its public /meta.json, or None if it can't be read."""
    try:
        r = h.get(f"{base}/meta.json")
        cur = r.json().get("currency") if r.ok else None
        return cur if isinstance(cur, str) and re.fullmatch(r"[A-Z]{3}", cur) else None
    except Exception:
        return None

class _ProductMarkup(HTMLParser):
    """Read JSON-LD only. A badge, recommendation, comment or JS string cannot prove stock."""
    def __init__(self):
        super().__init__()
        self.reading = False
        self.products = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.reading = (dict(attrs).get("type") or "").lower() == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == "script":
            self.reading = False

    def handle_data(self, text):
        if not self.reading:
            return
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            return
        for node in data if isinstance(data, list) else [data]:
            if not isinstance(node, dict) or node.get("@context") not in (
                    "https://schema.org", "https://schema.org/", "http://schema.org", "http://schema.org/"):
                continue
            nodes = node.get("@graph", [node])
            if isinstance(nodes, list):
                self.products.extend(p for p in nodes if isinstance(p, dict) and p.get("@type") == "Product")


def classify_html(page, product):
    """Use only explicit offers for the requested listing on its own product page."""
    target = canonical_stock_url(product["url"])
    base = target.split("?")[0]
    vid = product.get("variant_id")
    if vid is not None and (type(vid) is not int or vid < 1):
        return None
    if target != (f"{base}?variant={vid}" if vid else base):
        return None
    if (page.status_code != 200 or canonical_stock_url(getattr(page, "url", "")) != base
            or page.headers.get("content-type", "").split(";")[0].strip().lower() != "text/html"):
        return None
    parser = _ProductMarkup()
    parser.feed(page.text)
    parser.close()
    states = set()
    availability = {"InStock": "in_stock", "LimitedAvailability": "in_stock", "PreOrder": "preorder",
                    "BackOrder": "preorder", "OutOfStock": "sold_out", "SoldOut": "sold_out"}
    for item in parser.products:
        if item.get("url") != base:
            continue
        offers = item.get("offers")
        for offer in offers if isinstance(offers, list) else [offers]:
            if not isinstance(offer, dict) or offer.get("@type") != "Offer":
                return None
            link = offer.get("url")
            if link != target:
                if vid and isinstance(link, str) and re.fullmatch(re.escape(base) + r"\?variant=[1-9][0-9]*", link):
                    continue  # another specific option of this product
                return None
            value = offer.get("availability")
            if not isinstance(value, str):
                return None
            status = availability.get(re.sub(r"^https?://schema\.org/", "", value))
            if status is None:
                return None
            states.add(status)
    return states.pop() if len(states) == 1 else None

# ---- gone listings (dead links) --------------------------------------------------------------------
# A Shopify listing whose page AND .js both answer 404/410 is "gone": the shop took the product down or the URL was
# never right (Nov 23, 2026: 7 rows sat as "Couldn't check" for 5 to 12 days before anyone looked). A gone row keeps
# status "unknown", so every visitor-facing page keeps its existing "Couldn't check" wording and no restock email,
# recap or change event can treat it as news. It only gains three internal fields:
#   gone (true) · first_seen_gone (first run that saw it gone) · gone_confirmed (true from the 2nd gone run in a row)
# A confirmed gone row is recorded in data/dead-links.json (never published) with candidate replacement URLs found in
# the same shop's own product feed. Candidates are suggestions for the owner to approve; nothing is ever swapped.
GONE_CODES = (404, 410)
DEAD_LINKS_FILE = ROOT / "data" / "dead-links.json"


def dead_links_path():
    """Resolve at call time so tests that patch ROOT never write the repo's real data/dead-links.json."""
    return ROOT / "data" / "dead-links.json"
CANDIDATE_MAX = 5
CANDIDATE_PAGES = 10          # product-feed pages (250 products each) read per shop when looking for candidates
CANDIDATE_RECHECK_HOURS = 24  # a standing alert re-searches the shop's feed at most once a day

def note_gone(old, rec):
    """Finish one row's gone fields from this run's internal gone_now flag and the previous row. Always removes the flag."""
    now_gone = rec.pop("gone_now", False)
    if rec.get("robots_paused"):
        return rec
    for k in ("gone", "first_seen_gone", "gone_confirmed"):
        rec.pop(k, None)
    if (not now_gone and rec.get("status") == "unknown" and old and old.get("gone_confirmed")
            and old.get("store_id") == rec.get("store_id") and old.get("canonical") == rec.get("canonical")):
        # A failed observation neither proves recovery nor refreshes the removal date.
        rec.update(gone=True, gone_confirmed=True, first_seen_gone=old["first_seen_gone"])
        return rec
    if not now_gone or rec.get("status") != "unknown":
        return rec
    was = bool(old and old.get("gone"))
    rec["gone"] = True
    rec["first_seen_gone"] = old.get("first_seen_gone") or old.get("checked_at") or rec["checked_at"] if was else rec["checked_at"]
    rec["gone_confirmed"] = was   # 2 or more gone runs in a row
    return rec

_JAN_RX = re.compile(r"(?<!\d)(\d{13})(?!\d)")
_EDITION = {"eng": "en", "english": "en", "jpn": "jp", "japanese": "jp"}

def _tokens(text):
    return re.findall(r"[a-z0-9]+", (text or "").lower().replace("&", " and "))

def listing_jan(url, title=""):
    """The 13-digit JAN/EAN at the end of a Minimaru-style handle, or None."""
    m = _JAN_RX.findall(urlparse(url).path)
    return m[-1] if m else None

def listing_design(label):
    """The design part of a tracker label ('Weeks · Liberty Fabrics: Floral Remedy' -> 'floral remedy')."""
    part = re.split(r"[:·]", label or "")[-1]
    return " ".join(_tokens(part))

def mismatch_flags(source_title, cand_title):
    """Reasons a candidate may not be the same product (edition or size differ). Empty list: nothing visibly differs."""
    a, b = set(_tokens(source_title)), set(_tokens(cand_title))
    flags = []
    ea, eb = {_EDITION[t] for t in a if t in _EDITION}, {_EDITION[t] for t in b if t in _EDITION}
    if ea and eb and ea != eb: flags.append("edition differs")
    for values, field in (({"a4", "a5", "a6", "b5", "b6", "mega"}, "size"),
                          ({"hardcover", "softcover", "flexcover"}, "binding"),
                          ({"squared", "dotted", "lined", "plain"}, "ruling")):
        if a & values != b & values:
            flags.append(f"{field} differs")
    if {t for t in a if re.fullmatch("20[0-9]{2}", t)} != {t for t in b if re.fullmatch("20[0-9]{2}", t)}:
        flags.append("year differs")
    for kind in ("weeks", "cover", "planner", "notebook"):
        if (kind in a or kind + "s" in a) != (kind in b or kind + "s" in b):
            flags.append("product type differs")
            break
    return flags

def shopify_catalog(store, host=None, pages=CANDIDATE_PAGES):
    """Product dicts from the shop's own public feed: its tracked collections first, then /products.json. Polite (Host)."""
    base = store["url"].rstrip("/"); h = host or Host(base); seen, out = set(), []
    for feed in [f"/collections/{c}/products.json" for c in store.get("cols", [])] + ["/products.json"]:
        for page in range(1, pages + 1):
            try:
                r = h.get(f"{base}{feed}?limit=250&page={page}")
                ps = r.json().get("products", []) if r.ok else []
            except Exception:
                break
            for p in ps:
                if p.get("handle") not in seen:
                    seen.add(p.get("handle")); out.append(p)
            if len(ps) < 250: break
        if out and feed != "/products.json":
            break          # a tracked collection answered: that is the right neighbourhood, skip the whole-store feed
    return out

def find_candidates(store, row, catalog, limit=CANDIDATE_MAX):
    """Suggested replacement URLs for one gone row, best first. Pure: `catalog` is a list of Shopify product dicts.
    A variant must keep its exact ID. Otherwise match JAN/SKU/barcode or every design word.
    Candidates that are already tracked at this shop, or are the dead URL, are left out. Never auto-applied."""
    base = store["url"].rstrip("/")
    query = urlparse(row["url"]).query
    if query and not re.fullmatch(r"variant=[1-9][0-9]*", query):
        return []
    if "variant_id" in row and query != f"variant={row['variant_id']}":
        return []
    variant = query.removeprefix("variant=")
    jan = listing_jan(row["url"])
    design = listing_design(row.get("label"))
    dtoks = set(design.split())
    tracked = {canonical_stock_url(p["url"]).split("?")[0] for p in store.get("products", [])}
    src = row.get("title") or row.get("label") or ""
    stoks = set(_tokens(src))
    found = []
    for p in catalog:
        handle = p.get("handle")
        if not isinstance(handle, str) or not re.fullmatch(r"[\w-]+", handle):
            continue
        url = f"{base}/products/{handle}"
        if url == row["url"].split("?")[0] or url in tracked:
            continue
        variants = p.get("variants") or []
        if not isinstance(variants, list) or any(not isinstance(v, dict) for v in variants):
            continue
        if not isinstance(p.get("title") or "", str):
            continue
        ids = {str(v.get(k) or "").strip() for v in variants for k in ("sku", "barcode")}
        title = re.sub(r"<[^>]+>", "", p.get("title") or "")
        ttoks = set(_tokens(title + " " + (p.get("handle") or "")))
        evidence = {}
        if variant:
            variants = [v for v in variants if str(v.get("id")) == variant]
            if len(variants) != 1 or type(variants[0].get("available")) is not bool:
                continue
            url += f"?variant={variant}"
            evidence["variant_id"] = variant
            how = "variant ID match"
        elif jan and jan in ids:
            evidence["jan"] = jan
            how = "JAN/SKU match"
        elif dtoks and dtoks <= ttoks:
            how = "design name match"
        else:
            continue
        flags = mismatch_flags(src, title)
        if how == "design name match" and title and not (stoks & ttoks) - dtoks:
            flags.append("only design words match")
        score = len(stoks & set(_tokens(title))) / max(1, len(stoks | set(_tokens(title))))
        found.append(dict(url=url, title=title, available=any(v.get("available") is True for v in variants),
                          matched_on=how, flags=flags, **evidence, _s=(how == "JAN/SKU match", -len(flags), score)))
    found.sort(key=lambda c: c["_s"], reverse=True)
    for c in found: c.pop("_s")
    return found[:limit]

def update_dead_links(doc, results, stores, at, catalog_for=None, recheck_hours=CANDIDATE_RECHECK_HOURS,
                      *, unverified=()):
    """Pure-ish: the next data/dead-links.json document.
    A row confirmed gone (2 gone runs in a row) opens an entry and a pending "gone" event for the CEO; its candidates come
    from the shop's own feed (catalog_for(store) -> product list; searched at most once per recheck_hours). An entry whose
    row is no longer gone (back, or removed from stores.json) is marked cleared with a "cleared" event.
    Link-only shops never appear: they are never requested. Nothing is emailed or posted from here."""
    doc = json.loads(json.dumps(doc or {}))
    doc.setdefault("_note", "Not published. Written by scripts/checker.py. events[].review: pending until the CEO has told the owner; "
                            "candidates are suggestions only and are never applied without the owner's yes.")
    entries, events = doc.setdefault("listings", {}), doc.setdefault("events", [])
    by_store = {s["id"]: s for s in stores}
    gone = {r["url"]: r for r in results if r.get("gone_confirmed") and r.get("store_id") in by_store}
    checked = {r["url"] for r in results}
    paused = {r["url"] for r in results if r.get("robots_paused")} | set(unverified)
    catalogs = {}
    def cands(store, row):
        if store.get("platform") != "shopify" or catalog_for is None: return []
        if store["id"] not in catalogs:
            try: catalogs[store["id"]] = catalog_for(store)
            except Exception: catalogs[store["id"]] = []
        return find_candidates(store, row, catalogs[store["id"]])
    for url, r in gone.items():
        if url in paused:
            continue  # No new evidence and no catalog requests from a paused shop.
        store = by_store[r["store_id"]]; cur = entries.get(url)
        if cur and cur.get("status") == "gone":
            cur.update(last_seen_gone=at, error=r.get("error"))
            try: age = (dt.datetime.fromisoformat(at) - dt.datetime.fromisoformat(cur["candidates_checked_at"])).total_seconds() / 3600
            except Exception: age = recheck_hours + 1
            if age >= recheck_hours:
                cur.update(candidates=cands(store, r), candidates_checked_at=at)
            continue
        entries[url] = {"url": url, "store_id": r["store_id"], "store": r["store"], "canonical": r.get("canonical"), "label": r["label"],
                        "source_title": r.get("title"), "status": "gone", "first_seen_gone": r["first_seen_gone"], "confirmed_at": at,
                        "last_seen_gone": at, "error": r.get("error"), "cleared_at": None,
                        "candidates": cands(store, r), "candidates_checked_at": at}
        events.append({"at": at, "kind": "gone", "store_id": r["store_id"], "store": r["store"], "label": r["label"], "url": url,
                       "first_seen_gone": r["first_seen_gone"], "candidates": [c["url"] for c in entries[url]["candidates"]], "review": "pending"})
    for url, cur in entries.items():
        if cur.get("status") == "gone" and url not in gone and url not in paused:
            why = "listing no longer gone" if url in checked else "listing removed from stores.json"
            cur.update(status="cleared", cleared_at=at, cleared_because=why)
            events.append({"at": at, "kind": "cleared", "store_id": cur.get("store_id"), "store": cur.get("store"), "label": cur.get("label"),
                           "url": url, "because": why, "review": "pending"})
    return doc

def write_dead_links(stores, results, at, path=None, catalog_for=shopify_catalog, *, unverified=()):
    path = path or dead_links_path()
    try:
        old = json.loads(path.read_text()) if path.exists() else {}
        new = update_dead_links(old, results, stores, at, catalog_for=catalog_for, unverified=unverified)
        if new != old or not path.exists():
            if new.get("listings") or path.exists():
                path.write_text(json.dumps(new, indent=1, ensure_ascii=False) + "\n")
        for e in new["events"][len(old.get("events", [])):]:
            if e["kind"] == "gone":
                n = len(e["candidates"])
                print(f"::warning::dead link: {e['store']} \"{e['label']}\" returned 404 on its page and .js for 2+ runs since {e['first_seen_gone']} "
                      f"({e['url']}); {n} candidate replacement{'s' if n != 1 else ''} in data/dead-links.json")
            else:
                print(f"::notice::dead link cleared: {e['store']} \"{e['label']}\" ({e['because']})")
        open_n = sum(1 for v in new.get("listings", {}).values() if v.get("status") == "gone")
        if open_n: print(f"{open_n} listing(s) confirmed gone (404): see data/dead-links.json")
    except Exception as exc:  # never let the record stop a stock check
        print(f"dead-links record skipped: {failure_reason(exc)}")

def paused_store_rows(store, reason, checked_at=None):
    """Placeholder rows for a host whose robots.txt permission is uncertain. The prior observation is kept as history only."""
    checked_at = checked_at or now()
    rows = []
    for p in store["products"]:
        rows.append(dict(store_id=store["id"], store=store["name"], canonical=p.get("canonical"), label=p["label"],
                         type=p["type"], url=p["url"], checked_at=checked_at, status="unknown", method=None,
                         available_variants=None, total_variants=None, title=p.get("source_title"),
                         error=f"{ROBOTS_UNAVAILABLE}: {reason}"[:200],
                         robots_paused=True,
                         **({"section": p["section"]} if p.get("section") else {})))
    return rows


def restore_paused_rows(results, prev, key_fn=None):
    """Use the current identity and attempt time. A pause cannot confirm stock or a missing page."""
    key_fn = key_fn or (lambda row: canonical_stock_url(row["url"]))
    restored = []
    for rec in results:
        if rec.get("robots_paused"):
            rec = dict(rec, status="unknown")
            old = prev.get(key_fn(rec)) or {}
            # note_transition carries the prior state across unknown reads for alert continuity.
            for key in ("gone", "gone_confirmed", "first_seen_gone"):
                if key in old:
                    rec[key] = old[key]
        restored.append(rec)
    return restored


def check_shopify_store(store, host=None, *, progress=None):
    base = store["url"].rstrip("/"); h = host or Host(base); out = []
    if getattr(h, "robots_paused", False):
        return paused_store_rows(store, h.robots_pause_reason)
    currency = shop_currency(h, base)  # prices are recorded only for USD shops
    for p in store["products"]:
        rec = dict(store_id=store["id"], store=store["name"], canonical=p.get("canonical"), label=p["label"],
                   type=p["type"], url=p["url"], checked_at=None, status="unknown", method=None,
                   available_variants=None, total_variants=None, title=p.get("source_title"), error=None,
                   **({"section": p["section"]} if p.get("section") else {}))
        try:
            vid = p.get("variant_id")   # optional: track one size/paper option, not the whole product
            reason = shopify_variant_error(p)
            if reason:
                rec.update(checked_at=now(), error=reason)
            else:
                r = h.get(p["url"].split("?")[0] + ".js"); rec["checked_at"] = now()
                if r.ok and r.headers.get("content-type", "").startswith(("application/json", "text/javascript", "application/javascript")):
                    js = r.json()
                    res, rec["error"] = classify_shopify_listing(js, p)
                    if res:
                        st, a, t, title = res
                        rec.update(status=st, available_variants=a, total_variants=t, title=title, method="shopify .js variant" if vid else "shopify .js")
                        pr = shopify_price(js, vid) if currency == "USD" else None
                        if pr:
                            rec.update(currency="USD", price_cents=pr[0], **({"price_max_cents": pr[1]} if pr[1] != pr[0] else {}))
                        if not vid and named_variants_disagree(js):
                            rec["error"] = "named variants do not share one availability"
                elif r.status_code in (401, 403, 429, 503) or (vid and r.status_code not in GONE_CODES):
                    rec["error"] = f"HTTP {r.status_code} on .js"
                else:
                    # The same page request already used to distinguish a missing endpoint from a gone page.
                    r2 = h.get(p["url"].split("?")[0] if vid else p["url"]); rec["checked_at"] = now()
                    st = classify_html(r2, p)
                    if st:
                        rec.update(status=st, method="html schema.org variant" if vid else "html schema.org")
                    else:
                        reason = "no matching variant offer" if vid else "no unambiguous product offer"
                        rec["error"] = f"HTTP {r.status_code} on .js, HTTP {r2.status_code} on page, {reason}"
                        if r.status_code in GONE_CODES and r2.status_code in GONE_CODES: rec["gone_now"] = True
        except Exception as e:
            rec["checked_at"] = now(); rec["error"] = failure_reason(e)
        out.append(rec)
        if progress and len(out) % 10 == 0:
            progress(out)
    return out

# Short notes from Hobonichi's own items.json, shown on sold-out official rows. Our wording, not theirs.
# Real feed values (Nov 19, 2026, all 745 items): message_lineup.en is 0 (no message), "Restock Coming",
# "Restock Undecided", "No Restock Planned", or an edition-only variant such as "Restock coming for the
# English edition" (seen only on items that are still partly on sale). sales_termination was 0 on every item;
# 1 is treated as ended in case Hobonichi starts using it. Edition-only messages get no note.
HOBO_NOTE_RESTOCK = "Official store notes a restock is planned"
HOBO_NOTE_UNDECIDED = "Restock undecided at official store"
HOBO_NOTE_ENDED = "Sales ended at official store"

def hobonichi_note(item, status):
    """The optional official_note for one 1101.com row, or None. Only for sold-out rows; never changes status."""
    if status != "sold_out" or not item:
        return None
    lineup = item.get("message_lineup")
    lineup = (lineup.get("en") or "") if isinstance(lineup, dict) else ""
    if not isinstance(lineup, str):
        return None
    if item.get("sales_termination") == 1 or lineup.strip().lower() == "no restock planned":
        return HOBO_NOTE_ENDED
    if item.get("sales_termination") == 0 and lineup.strip().lower() == "restock coming":
        return HOBO_NOTE_RESTOCK
    if item.get("sales_termination") == 0 and lineup.strip().lower() == "restock undecided":
        return HOBO_NOTE_UNDECIDED
    return None

def check_hobonichi(store):
    """Official 1101.com store: one public JSON feed covers every 2027 item."""
    h = Host("https://www.1101.com"); out = []
    if getattr(h, "robots_paused", False):
        return paused_store_rows(store, h.robots_pause_reason)
    try:
        response = h.get("https://www.1101.com/store/techo/2027/items.json")
        if getattr(response, "ok", True) is False:
            raise ValueError("unsuccessful official catalog response")
        feed = response.json()["items"]
        if not isinstance(feed, dict):
            raise ValueError("invalid official catalog")
        err = None
    except Exception as e:
        feed, err = {}, failure_reason(e)
    t = now()
    for p in store["products"]:
        rec = dict(store_id=store["id"], store=store["name"], canonical=p.get("canonical"), label=p["label"],
                   type=p["type"], url=p["url"], checked_at=t, status="unknown", method="1101 items.json",
                   available_variants=None, total_variants=None, title=p.get("source_title"), error=err,
                   **({"section": p["section"]} if p.get("section") else {}))
        it = feed.get(p["source_key"])
        if it is not None:
            sales_by_key = it.get("sales") if isinstance(it, dict) else None
            if (not isinstance(sales_by_key, dict) or not sales_by_key
                    or it.get("soldout") not in (0, 1)
                    or any(not isinstance(key, str) or not isinstance(sale, dict)
                           or any(sale.get(flag) not in (0, 1) for flag in ("soldout", "unreleased"))
                           for key, sale in sales_by_key.items())):
                rec["error"] = "invalid official item or availability"
                out.append(rec)
                continue
            suffix = p.get("sale_key_suffix")  # e.g. "_me": read only the English-edition sale keys for this row
            if suffix:
                sales_by_key = {k: v for k, v in sales_by_key.items() if k.endswith(suffix)}
            sales = list(sales_by_key.values())
            live = [s for s in sales if not s.get("soldout") and not s.get("unreleased")]
            rec["available_variants"], rec["total_variants"] = len(live), len(sales)
            if it.get("soldout") or (sales and all(s.get("soldout") for s in sales)): rec["status"] = "sold_out"
            elif sales and all(s.get("unreleased") for s in sales): rec["status"] = "coming_soon"
            elif live: rec["status"] = "in_stock"
            note = hobonichi_note(it, rec["status"])
            if note: rec["official_note"] = note
        elif not err:
            rec["error"] = "item key not in feed"
        if it is not None and p.get("sale_key_suffix") and not rec["total_variants"] and not err:
            rec["status"], rec["error"] = "unknown", f"no {p['sale_key_suffix']} sale key in feed"
        out.append(rec)
    return out

REAL_STATUSES = ("in_stock", "sold_out", "preorder", "coming_soon")  # everything a check can read except "unknown"


def last_real_status(old):
    """The last status a check actually read for this row, or None.

    A failed check ("unknown") keeps the status it interrupted in status_held, through any number of failed checks
    in a row. Rows with no real read yet (brand new, or unknown since before status_held existed) have none.
    """
    if not old:
        return None
    if old.get("status") != "unknown":
        return old.get("status")  # a read status, judged exactly as before
    held = old.get("status_held")
    return held if held in REAL_STATUSES else None


def note_transition(old, rec, changes, link_only=None):
    """Record one listing against its previous row.

    A first observation only sets first_seen. A later real status change is appended
    with no product, cover, or Weeks filter. Unknown reads do not become events.
    Changes are judged against the last real status, so failed checks in between do not
    hide one: sold_out, unknown, unknown, in_stock logs sold_out -> in_stock, exactly like
    sold_out -> in_stock. The same status coming back after a gap is not a change, and
    keeps the earlier status_since. A row with no real read yet never logs a change,
    and neither does a row coming back from gone.
    """
    ids = link_only if link_only is not None else link_only_ids()
    if rec.get("store_id") in ids:
        return changes  # link-only shops never log restock events (owner t1866u, Nov 23, 2026)
    rec["first_seen"] = old.get("first_seen", rec["checked_at"]) if old else rec["checked_at"]
    rec["status_since"] = old.get("status_since") if old and old["status"] == rec["status"] else rec["checked_at"]
    prior = last_real_status(old)
    if rec["status"] == "unknown" and old:
        success = old.get("checked_at") if old.get("status") in REAL_STATUSES else old.get("last_successful_at")
        if success:
            rec["last_successful_at"] = success
    if rec["status"] == "unknown":
        if prior:
            rec["status_since"] = old.get("status_since")  # transient failure: don't reset the clock
            if not rec.get("gone"):
                # Remember the status that clock belongs to. A gone row (the shop's page is missing, see note_gone)
                # is not a transient failure: it drops the held status, so coming back is never announced.
                rec["status_held"] = prior
    elif prior and prior != rec["status"]:
        # Every real status change is logged. coming_soon -> sold_out is one of
        # those changes. It is not a restock: alerts and the restock feed share
        # restock_rule.is_restock_event (sold_out/coming_soon -> in_stock/preorder).
        # "from" is always a real status, never unknown.
        # status_since is this check's time (set above), which the drop-alert gate matches against "at".
        changes.append(dict(at=rec["checked_at"], store_id=rec["store_id"], store=rec["store"], label=rec["label"],
                            url=rec["url"], **({"section": rec["section"]} if rec.get("section") else {}),
                            **{"from": prior, "to": rec["status"]}))
    elif prior and old["status"] == "unknown":
        rec["status_since"] = old.get("status_since") or rec["checked_at"]  # same status back after a gap
    if rec.get("status") != "unknown":
        rec.pop("status_held", None)
    # Remember the status before a single, unconfirmed gone run, separately from status_held:
    # recovering from gone still logs no new change, but an unsent alert for that same status
    # needs its original status_since to pass the live-data check (SDW-23).
    rec.pop("status_before_gone", None)
    before_gone = old.get("status_before_gone") if old else None
    if rec.get("status") == "unknown":
        if not (rec.get("gone") and rec.get("gone_confirmed")):
            if rec.get("gone") and prior:
                rec["status_before_gone"] = prior
            elif before_gone in REAL_STATUSES:
                rec["status_before_gone"] = before_gone
                rec["status_since"] = old.get("status_since")
    elif before_gone in ("in_stock", "preorder") and rec.get("status") == before_gone:
        rec["status_since"] = old.get("status_since") or rec["checked_at"]
    return changes


def check_store(store):
    if store.get("link_only"): return []  # link-only: not requested at all (see LINK_ONLY_HOSTS)
    if store["platform"] == "shopify": return check_shopify_store(store)
    if store["platform"] == "hobonichi": return check_hobonichi(store)
    return []  # blocked / robots-disallowed stores are link-only

def main(ink_stage=None):
    cfg = json.loads((ROOT / "stores.json").read_text())
    started = now()
    ROBOTS_PAUSED.clear()
    link_only = link_only_ids(cfg)
    catalog_for = shopify_catalog
    if ink_stage is None:
        with ThreadPoolExecutor(max_workers=8) as ex:
            results = [r for rs in ex.map(check_store, cfg["stores"]) for r in rs]
    else:
        from shop_scan import collect
        results, hosts = collect(cfg, started, ink_stage)
        # Candidate lookups also use this shop's clock, robots policy and cache.
        def catalog_for(store):
            return shopify_catalog(store, host=hosts[store["id"]])
    data_dir = ROOT / "data"; data_dir.mkdir(exist_ok=True)
    stock_f, changes_f = data_dir / "stock.json", data_dir / "changes.json"
    prev = {}
    if stock_f.exists():
        for old in json.loads(stock_f.read_text())["products"]:
            prev[canonical_stock_url(old["url"])] = old
    results = restore_paused_rows(results, prev)
    # Do not refresh or clear the dead-link ledger, or fetch candidates, on a failed read.
    unverified = {r["url"] for r in results if r["status"] == "unknown" and not r.get("gone_now")}
    changes = json.loads(changes_f.read_text()) if changes_f.exists() else []
    for r in results:
        note_gone(prev.get(canonical_stock_url(r["url"])), r)
        note_transition(prev.get(canonical_stock_url(r["url"])), r, changes, link_only=link_only)
    summary = {k: sum(1 for r in results if r["status"] == k) for k in ("in_stock", "preorder", "coming_soon", "sold_out", "unknown")}
    blocked = [dict(id=s["id"], name=s["name"], url=s["url"], reason=s.get("note")) for s in cfg["stores"] if s["platform"] not in ("shopify", "hobonichi")]
    link_only_rows = [dict(id=s["id"], name=s["name"], url=s["url"], reason=s.get("link_only_reason")) for s in link_only_stores(cfg)]
    stock_f.write_text(json.dumps(dict(run_started=started, run_finished=now(), summary=summary,
                                       not_checked=blocked, link_only=link_only_rows, products=results), indent=1, ensure_ascii=False))
    changes = [c for c in changes if c.get("store_id") not in link_only]  # self-heals if a stale copy brings old link-only events back
    changes_f.write_text(json.dumps(changes, indent=1, ensure_ascii=False))
    write_robots_blocks(cfg["stores"], results, now())
    write_dead_links(cfg["stores"], results, now(), catalog_for=catalog_for, unverified=unverified)
    ok = len(results) - summary["unknown"]
    print(f"checked {len(results)} products: {ok} classified, {summary['unknown']} failed -> {summary}")
    for r in results:
        if r["status"] == "unknown": print("  FAIL", r["store_id"], r["url"], r["error"])
    print(f"new status changes this run: {sum(1 for c in changes if c['at'] >= started)}")

if __name__ == "__main__":
    import argparse
    # ink_tracker imports checker too. Use this instance for robots records and locks.
    sys.modules["checker"] = sys.modules[__name__]
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage-ink", type=Path, default=os.environ.get("SDW_INK_STAGE"))
    main(parser.parse_args().stage_ink)
