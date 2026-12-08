#!/usr/bin/env python3
"""Gate for new listings: every product URL ADDED to stores.json (compared with a base ref) must be live when it is added.

  python scripts/verify_new_listings.py [--base-ref origin/main] [--all]

Why: on Nov 23, 2026 six Minimaru listings were merged that already returned 404, and they sat as "Couldn't check" for
up to 12 days. A Shopify listing must answer HTTP 200 with product JSON on its .js endpoint (for a tracked variant, that
variant must be on the product). A Hobonichi (1101.com) listing must answer 200 on its page. Link-only shops are never
requested (checker.LinkOnlyHostError) and are skipped; blocked shops have nothing to check.

Result per URL:
  ok          200 and, for Shopify, parseable product JSON
  gone        404/410 (the hard failure: exit 1)
  bad         200 but not a product (no JSON / variant missing) (hard failure: exit 1)
  unverified  timeout, connection error, 403/429/5xx after retries, or robots.txt disallows us: a ::warning::, not a failure,
              because a shop having a bad minute is not proof the URL is wrong. Re-run, or open the URL by hand.

Politeness is the checker's: Host() gives the same User-Agent, robots.txt check and 2.5 s per host delay.
Exit 0 when nothing hard-failed (or there was nothing new), 1 otherwise."""
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import checker  # noqa: E402

RETRIES = 3
BACKOFF = 4.0   # seconds, doubled each retry
HARD = ("gone", "bad")


def product_key(store_id, url):
    return (store_id, checker.canonical_stock_url(url))


def added_listings(base_cfg, new_cfg):
    """[(store, product)] present in new_cfg but not in base_cfg (same store id + URL). Link-only and unchecked platforms skipped."""
    old = {product_key(s["id"], p["url"]) for s in (base_cfg or {}).get("stores", []) for p in s.get("products", [])}
    out = []
    for s in new_cfg.get("stores", []):
        if s.get("link_only") or s.get("platform") not in ("shopify", "hobonichi"):
            continue
        for p in s.get("products", []):
            if product_key(s["id"], p["url"]) not in old:
                out.append((s, p))
    return out


def _fetch(host, url, sleep=time.sleep):
    """GET with retries on exceptions and 429/5xx. Returns (response or None, error text or None). 404/403 are final."""
    err = None
    for attempt in range(RETRIES):
        host.cache.pop(checker.normalize_fetch_url(url), None)   # Host caches errors; a retry must really retry
        try:
            r = host.get(url)
            if r.status_code in (429,) or r.status_code >= 500:
                err = f"HTTP {r.status_code}"
            else:
                return r, None
        except PermissionError as e:
            return None, f"robots.txt: {e}"
        except checker.LinkOnlyHostError as e:
            return None, f"link-only: {e}"
        except Exception as e:  # timeouts, resets
            err = f"{type(e).__name__}: {e}"[:160]
        if attempt < RETRIES - 1:
            sleep(BACKOFF * (2 ** attempt))
    return None, err


def verify_listing(store, product, host, sleep=time.sleep):
    """(result, detail) for one listing: result is ok | gone | bad | unverified."""
    url = product["url"]
    if store["platform"] == "shopify":
        js_url = url.split("?")[0] + ".js"
        r, err = _fetch(host, js_url, sleep)
        if r is None:
            return "unverified", err
        if r.status_code in checker.GONE_CODES:
            return "gone", f"HTTP {r.status_code} on {js_url}"
        if r.status_code in (401, 403):
            return "unverified", f"HTTP {r.status_code} on {js_url} (blocked, not proof the URL is wrong)"
        if r.status_code != 200:
            return "unverified", f"HTTP {r.status_code} on {js_url}"
        try:
            js = r.json()
            variants = js["variants"]
        except Exception:
            return "bad", f"HTTP 200 on {js_url} but not Shopify product JSON"
        vid = product.get("variant_id")
        if vid and not any(v.get("id") == vid for v in variants):
            return "bad", f"variant {vid} is not on {js_url}"
        return "ok", f"HTTP 200, {len(variants)} variant(s)"
    r, err = _fetch(host, url, sleep)
    if r is None:
        return "unverified", err
    if r.status_code in checker.GONE_CODES:
        return "gone", f"HTTP {r.status_code} on {url}"
    if r.status_code == 200:
        return "ok", "HTTP 200"
    return "unverified", f"HTTP {r.status_code} on {url}"


def verify_listings(pairs, host_factory=checker.Host, sleep=time.sleep):
    """[(store_id, url, result, detail)] for (store, product) pairs, in input order. One Host per shop.

    Shops are checked in parallel (one worker per shop, as checker.py does), so each shop still sees one request
    every 2.5 s but a large pull request no longer takes 2.5 s x every URL."""
    pairs = list(pairs)
    hosts = {}
    for store, _ in pairs:
        base = checker.store_host_base(store)
        if base not in hosts:
            try:
                hosts[base] = host_factory(base)
            except checker.LinkOnlyHostError:
                hosts[base] = None

    def one(store, product):
        host = hosts.get(checker.store_host_base(store))
        try:
            if host is None:
                raise checker.LinkOnlyHostError(store["id"])
            res, detail = verify_listing(store, product, host, sleep)
        except checker.LinkOnlyHostError as e:
            res, detail = "unverified", f"link-only: {e}"
        return (store["id"], product["url"], res, detail)

    by_base = {}
    for i, (store, product) in enumerate(pairs):
        by_base.setdefault(checker.store_host_base(store), []).append((i, store, product))
    out = [None] * len(pairs)

    def run_base(items):
        for i, store, product in items:
            out[i] = one(store, product)

    with ThreadPoolExecutor(max_workers=max(1, min(12, len(by_base)))) as ex:
        list(ex.map(run_base, by_base.values()))
    return out


def failures(results):
    return [r for r in results if r[2] in HARD]


def _git_show(ref, path):
    r = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True, cwd=ROOT)
    return json.loads(r.stdout) if r.returncode == 0 else None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    base_ref = argv[argv.index("--base-ref") + 1] if "--base-ref" in argv else None
    new_cfg = json.loads((ROOT / "stores.json").read_text())
    if "--all" in argv:
        base_cfg = {}
    else:
        base_cfg = None
        for ref in ([base_ref] if base_ref else ["origin/main", "HEAD~1"]):
            base_cfg = _git_show(ref, "stores.json")
            if base_cfg is not None:
                break
        if base_cfg is None:
            print("::notice::verify_new_listings: no base ref with a stores.json to compare against; nothing checked")
            return 0
    pairs = added_listings(base_cfg, new_cfg)
    print(f"{len(pairs)} new listing URL(s) to verify")
    results = verify_listings(pairs)
    for sid, url, res, detail in results:
        if res == "ok":
            print(f"ok          {sid} {url} ({detail})")
        elif res == "unverified":
            print(f"::warning::unverified {sid} {url}: {detail}")
        else:
            print(f"::error::{res} {sid} {url}: {detail}")
    bad = failures(results)
    if bad:
        print(f"FAIL: {len(bad)} new listing URL(s) are not live. Fix or drop them before merging.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
