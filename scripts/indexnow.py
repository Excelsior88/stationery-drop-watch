"""IndexNow for stationerydropwatch.com: tell search engines which pages changed in a deploy.

Stock checks rebuild the site about every 30 minutes. Those rebuilds must never ping IndexNow,
so pages are compared by a *content fingerprint*, not by their served HTML:

  fingerprint  Copy the repo to a temp dir, replace every checker-written value (statuses, prices,
               variant counts, check and restock times, the restock feed) with one fixed value,
               build the site there, and hash each sitemap page's <title>, meta description,
               canonical and <main>, with <time> elements removed. A stock-only run gives the same
               hashes as the run before it. A template, generator, guide, content or listing change
               gives a new hash for each page it touches; a new sitemap page is a new key.
               Writes site/data/indexnow-pages.json, which ships with the site.
  changed      Compare two fingerprint files and print the URLs that are new, changed or removed.
  ping         Same comparison, then POST those URLs to api.indexnow.org (or print them with --dry-run).
               Exits 0 on any network or HTTP error: a ping must never fail a deploy.
  fetch        Download the live /data/indexnow-pages.json (the previous deploy's fingerprints).
               Retries transient errors. Always exits 0: a miss is a baseline, never a failed deploy.
  preserve     Mid-run restock publishes rebuild site/ without fingerprints (the file is never
               committed). Copy the live manifest into the upload so that publish does not 404
               the next Pages deploy's fetch. If the live file is already gone, fingerprint this
               build so the file is present. Always exits 0.

Standard library only (the deploy job has no pip install).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = "stationerydropwatch.com"
BASE = f"https://{HOST}/"
KEY = "e17e837930352dd6bc6624c25bca8822"   # public by design; served at /<key>.txt
KEY_LOCATION = f"{BASE}{KEY}.txt"
ENDPOINT = "https://api.indexnow.org/indexnow"
MANIFEST_REL = "data/indexnow-pages.json"
LIVE_MANIFEST_URL = f"{BASE}{MANIFEST_REL}"
VERSION = 1
MAX_URLS = 200       # the site has ~95 sitemap pages; more than this in one deploy means something is off
FIXED_TIME = "2026-01-01T00:00:00+00:00"
FETCH_ATTEMPTS = 4
FETCH_TIMEOUT = 20

# Checker-written fields that change between stock runs and are not page content.
VOLATILE_ROW_FIELDS = {
    "checked_at": FIXED_TIME, "status_since": FIXED_TIME, "first_seen": FIXED_TIME,
    "status": "in_stock", "available_variants": 1, "total_variants": 1,
    "error": None, "method": "fixed", "price_cents": None,
}


def _normalize_rows(rows):
    for r in rows:
        for k, v in VOLATILE_ROW_FIELDS.items():
            if k in r:
                r[k] = v


def normalize_stock_file(path):
    """Overwrite a checker stock file (data/stock.json or data/inks/stock.json) with fixed volatile values."""
    if not path.exists():
        return
    s = json.loads(path.read_text())
    for k in ("run_started", "run_finished"):
        if k in s:
            s[k] = FIXED_TIME
    if isinstance(s.get("summary"), dict):
        s["summary"] = {k: 0 for k in s["summary"]}
    # not_checked lists shops that are listed but never stock-checked (JetPens). It holds no
    # checker status, and the Christmas guide requires every posted shop id to be a listed shop,
    # so it is kept: clearing it made the normalized build fail once JetPens posted a cutoff (Dec 21, 2026).
    _normalize_rows(s.get("products", []))
    path.write_text(json.dumps(s, indent=1, ensure_ascii=False) + "\n")


def normalize_data(root):
    """Make a repo copy's checker data stock-independent. Listings (which rows exist) are kept."""
    normalize_stock_file(root / "data/stock.json")
    normalize_stock_file(root / "data/inks/stock.json")
    for rel in ("data/changes.json", "data/inks/changes.json"):
        p = root / rel
        if p.exists():
            p.write_text("[]\n")


_TIME = re.compile(r"<time\b[^>]*>.*?</time>", re.S)
_WS = re.compile(r"\s+")


def page_fingerprint(html):
    """Hash of what a search engine should re-read: title, description, canonical and <main>, minus <time>."""
    parts = []
    for pat in (r"<title>(.*?)</title>",
                r'<meta name="description" content="([^"]*)"',
                r'<link rel="canonical" href="([^"]*)"',
                r"<main\b.*?</main>"):
        m = re.search(pat, html, re.S)
        parts.append(m.group(0) if m else "")
    text = _WS.sub(" ", _TIME.sub("", "\n".join(parts))).strip()
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def sitemap_urls(site):
    return re.findall(r"<loc>([^<]+)</loc>", (site / "sitemap.xml").read_text())


def url_to_file(site, url):
    path = url[len(BASE):] if url.startswith(BASE) else url.split("/", 3)[-1]
    if path == "" or path.endswith("/"):
        path += "index.html"
    return site / path


def fingerprint_site(site):
    pages = {}
    for url in sitemap_urls(site):
        f = url_to_file(site, url)
        if f.is_file():
            pages[url] = page_fingerprint(f.read_text())
    return {"version": VERSION, "host": HOST, "pages": dict(sorted(pages.items()))}


def build_fingerprint(repo=ROOT):
    """Build a stock-normalized copy of the repo in a temp dir and fingerprint its pages."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "repo"
        shutil.copytree(repo, copy, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
        normalize_data(copy)
        env = dict(os.environ)
        env.pop("DROPWATCH_SITE_OUT", None)
        env.pop("DROPWATCH_SHOP_PREVIEW", None)
        subprocess.run([sys.executable, "scripts/build_site.py"], cwd=copy, env=env, check=True,
                       stdout=subprocess.DEVNULL)
        return fingerprint_site(copy / "site")


def changed_urls(old, new):
    """URLs to submit: pages new to the sitemap, pages whose fingerprint changed, and pages that left it.
    No usable previous manifest (first deploy, or a format change) means no URLs: that run is the baseline."""
    if not old or old.get("version") != VERSION or old.get("host") != HOST or not new:
        return []
    o, n = old.get("pages", {}), new.get("pages", {})
    out = [u for u in n if o.get(u) != n[u]]
    out += [u for u in o if u not in n]
    return sorted(set(out))


def load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def usable_manifest(data):
    """True when data is a fingerprint file this deploy can diff against."""
    return (isinstance(data, dict) and data.get("version") == VERSION
            and data.get("host") == HOST and isinstance(data.get("pages"), dict))


def live_manifest_url(run_id=""):
    if run_id:
        return f"{LIVE_MANIFEST_URL}?run={run_id}"
    return LIVE_MANIFEST_URL


def fetch_live_manifest(dest, run_id="", attempts=FETCH_ATTEMPTS, timeout=FETCH_TIMEOUT,
                        opener=None, sleeper=None):
    """Download the live fingerprint file to dest. Returns True on success. Never raises."""
    dest = Path(dest)
    opener = opener or urllib.request.urlopen
    sleeper = sleeper or time.sleep
    url = live_manifest_url(run_id)
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(
                url, headers={"Cache-Control": "no-cache",
                              "User-Agent": "stationery-drop-watch-indexnow"})
            with opener(req, timeout=timeout) as resp:
                raw = resp.read()
            data = json.loads(raw)
            if not usable_manifest(data):
                raise ValueError("live IndexNow manifest is not usable")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw if raw.endswith(b"\n") else raw + b"\n")
            print(f"IndexNow: read live fingerprints ({len(data['pages'])} pages).")
            return True
        except Exception as exc:  # HTTP, network, or bad JSON: retry, then treat as a baseline
            last_error = exc
            print(f"IndexNow: live fingerprints fetch failed "
                  f"({exc.__class__.__name__}: {exc}); attempt {attempt}/{attempts}.")
            if attempt < attempts:
                sleeper(2 ** (attempt - 1))
    if dest.exists():
        dest.unlink()
    print("No live page fingerprints; this deploy is the IndexNow baseline.")
    if last_error is not None:
        print(f"IndexNow: last fetch error was {last_error.__class__.__name__}: {last_error}")
    return False


def preserve_live_baseline(dest, fingerprint_fn=None):
    """Keep /data/indexnow-pages.json on a mid-run restock publish. Never raises.

    Those publishes copy site/ after build_site.py. The fingerprint file is gitignored, so a
    restock deploy would otherwise drop it and the following Pages deploy would read a 404.
    Prefer the live file (the previous Pages deploy's baseline). If that fetch fails, write
    this build's fingerprints so the URL still answers.
    """
    dest = Path(dest)
    if fetch_live_manifest(dest):
        print("IndexNow: kept the live page fingerprints on this restock publish.")
        return True
    try:
        manifest = (fingerprint_fn or build_fingerprint)()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(manifest, indent=1) + "\n")
        print(f"IndexNow: live fingerprints were missing; wrote {len(manifest['pages'])} pages "
              "for this restock publish.")
        return True
    except Exception as exc:
        print(f"::warning::IndexNow fingerprints missing from this restock publish "
              f"({exc.__class__.__name__}: {exc}).")
        return False


def ping(urls, dry_run=False, timeout=20):
    """POST to IndexNow. Returns the HTTP status (0 if not sent). Never raises."""
    if not urls:
        print("IndexNow: no page content changed; nothing sent.")
        return 0
    if len(urls) > MAX_URLS:
        print(f"IndexNow: {len(urls)} changed URLs is over the {MAX_URLS} cap; sending the first {MAX_URLS}.")
        urls = urls[:MAX_URLS]
    body = {"host": HOST, "key": KEY, "keyLocation": KEY_LOCATION, "urlList": urls}
    print(f"IndexNow: {len(urls)} URL(s){' (dry run, not sent)' if dry_run else ''}:")
    for u in urls:
        print("  " + u)
    if dry_run:
        print("POST " + ENDPOINT)
        print(json.dumps(body, indent=1))
        return 0
    req = urllib.request.Request(ENDPOINT, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status = r.status
    except urllib.error.HTTPError as e:
        status = e.code
    except Exception as e:  # network trouble must not fail the deploy
        print(f"IndexNow: request failed ({e.__class__.__name__}: {e}); not retried.")
        return 0
    print(f"IndexNow responded HTTP {status}")
    return status


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fingerprint")
    f.add_argument("--out", default=str(ROOT / "site" / MANIFEST_REL))
    fetch = sub.add_parser("fetch")
    fetch.add_argument("--out", required=True)
    fetch.add_argument("--run-id", default="")
    preserve = sub.add_parser("preserve")
    preserve.add_argument("--out", default=str(ROOT / "site" / MANIFEST_REL))
    for name in ("changed", "ping"):
        p = sub.add_parser(name)
        p.add_argument("--old", required=True)
        p.add_argument("--new", required=True)
        if name == "ping":
            p.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "fingerprint":
        m = build_fingerprint()
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(m, indent=1) + "\n")
        print(f"IndexNow fingerprints: {len(m['pages'])} pages -> {a.out}")
        return 0
    if a.cmd == "fetch":
        fetch_live_manifest(a.out, run_id=a.run_id)
        return 0
    if a.cmd == "preserve":
        preserve_live_baseline(a.out)
        return 0
    old, new = load(a.old), load(a.new)
    if old is None:
        print("IndexNow: no previous fingerprints (first deploy or fetch failed); this deploy is the baseline.")
    if new is None:
        print("IndexNow: this deploy has no fingerprints file; nothing sent.")
    urls = changed_urls(old, new)
    if a.cmd == "changed":
        print("\n".join(urls))
        return 0
    ping(urls, dry_run=a.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
