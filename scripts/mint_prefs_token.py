#!/usr/bin/env python3
"""Mint an opaque /api/email-prefs token and store the subscriber record in Cloudflare KV.

Used by the box-local restock sender, which currently lives outside this repo.
The printed token is a random 32-byte hex reference. The email address is written
only to KV, never to stdout, the token, or a URL.

Requires:
  PREFS_TOKEN_SECRET
  CLOUDFLARE_API_TOKEN (or CF_API_TOKEN)
  CLOUDFLARE_ACCOUNT_ID (or CF_ACCOUNT_ID)
  PREFS_KV_NAMESPACE_ID

Never print the secret, the API token, the email, or the KV payload.
Prints only the opaque token. Store write failures exit non-zero.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

TOKEN_TTL_SEC = {"manage": 24 * 3600, "cadence": 7 * 24 * 3600}
KEY_PREFIX = "prefs:"
KV_API = "https://api.cloudflare.com/client/v4/accounts/{account}/storage/kv/namespaces/{namespace}/values/{key}"


class PrefsMintError(SystemExit):
    """Fail-loud mint error. Never falls back to an email-bearing token."""


def kv_ttl(ttl: int) -> int:
    return max(60, int(ttl))


def store_config() -> dict[str, str]:
    token = (os.environ.get("CLOUDFLARE_API_TOKEN") or os.environ.get("CF_API_TOKEN") or "").strip()
    account = (os.environ.get("CLOUDFLARE_ACCOUNT_ID") or os.environ.get("CF_ACCOUNT_ID") or "").strip()
    namespace = (os.environ.get("PREFS_KV_NAMESPACE_ID") or "").strip()
    missing = [
        name
        for name, value in (
            ("CLOUDFLARE_API_TOKEN", token),
            ("CLOUDFLARE_ACCOUNT_ID", account),
            ("PREFS_KV_NAMESPACE_ID", namespace),
        )
        if not value
    ]
    if missing:
        raise PrefsMintError("PREFS KV store is not configured: missing " + ", ".join(missing))
    return {"token": token, "account": account, "namespace": namespace}


def put_kv(key: str, value: str, ttl: int, config: dict[str, str] | None = None) -> None:
    cfg = config or store_config()
    query = urllib.parse.urlencode({"expiration_ttl": str(kv_ttl(ttl))})
    url = KV_API.format(
        account=urllib.parse.quote(cfg["account"], safe=""),
        namespace=urllib.parse.quote(cfg["namespace"], safe=""),
        key=urllib.parse.quote(key, safe=""),
    ) + "?" + query
    request = urllib.request.Request(
        url,
        data=value.encode("utf-8"),
        method="PUT",
        headers={
            "Authorization": "Bearer " + cfg["token"],
            "Content-Type": "text/plain; charset=utf-8",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read()
            status = getattr(response, "status", 200)
    except urllib.error.HTTPError as exc:
        raise PrefsMintError(f"PREFS KV store write failed: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise PrefsMintError("PREFS KV store write failed: network error") from exc
    except TimeoutError as exc:
        raise PrefsMintError("PREFS KV store write failed: timeout") from exc
    if status < 200 or status >= 300:
        raise PrefsMintError(f"PREFS KV store write failed: HTTP {status}")
    if raw:
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PrefsMintError("PREFS KV store write failed: unreadable response") from exc
        if isinstance(payload, dict) and payload.get("success") is False:
            raise PrefsMintError("PREFS KV store write failed: Cloudflare rejected the write")


def get_kv(key: str, config: dict[str, str] | None = None) -> str | None:
    cfg = config or store_config()
    url = KV_API.format(
        account=urllib.parse.quote(cfg["account"], safe=""),
        namespace=urllib.parse.quote(cfg["namespace"], safe=""),
        key=urllib.parse.quote(key, safe=""),
    )
    request = urllib.request.Request(
        url,
        method="GET",
        headers={"Authorization": "Bearer " + cfg["token"]},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read()
            status = getattr(response, "status", 200)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise PrefsMintError(f"PREFS KV store read failed: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise PrefsMintError("PREFS KV store read failed: network error") from exc
    except TimeoutError as exc:
        raise PrefsMintError("PREFS KV store read failed: timeout") from exc
    if status == 404:
        return None
    if status < 200 or status >= 300:
        raise PrefsMintError(f"PREFS KV store read failed: HTTP {status}")
    return raw.decode("utf-8")


def read_back_kv(key: str, expected: str, config: dict[str, str] | None = None) -> None:
    delays = (0.04, 0.08, 0.12)
    last = None
    for delay in (0.0,) + delays:
        if delay:
            time.sleep(delay)
        last = get_kv(key, config)
        if last == expected:
            return
    raise PrefsMintError("PREFS KV store read-back failed")


def mint(
    email: str,
    secret: str,
    purpose: str = "manage",
    mode: str = "",
    ttl: int | None = None,
    store=None,
) -> str:
    if not str(secret or "").strip():
        raise PrefsMintError("PREFS_TOKEN_SECRET is unset")
    kind = "cadence" if purpose == "cadence" else "manage"
    lifetime = ttl if ttl is not None else TOKEN_TTL_SEC[kind]
    normalized = email.strip().lower()
    if not normalized:
        raise PrefsMintError("email is required")
    if kind == "cadence" and mode not in ("daily", "instant"):
        raise PrefsMintError("cadence tokens need --mode daily or --mode instant")
    token = secrets.token_hex(32)
    record = {
        "v": 1,
        "e": normalized,
        "p": kind,
        "exp": int(time.time()) + int(lifetime),
        "n": secrets.token_hex(16),
    }
    if kind == "cadence":
        record["m"] = mode
    writer = store or put_kv
    payload = json.dumps(record, separators=(",", ":"))
    key = KEY_PREFIX + token
    try:
        writer(key, payload, int(lifetime))
        if store is None:
            read_back_kv(key, payload)
    except PrefsMintError:
        raise
    except Exception as exc:
        raise PrefsMintError("PREFS KV store write failed") from exc
    return token


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--purpose", choices=("manage", "cadence"), default="manage")
    parser.add_argument("--mode", choices=("daily", "instant"), default="")
    parser.add_argument("--ttl", type=int, default=None)
    args = parser.parse_args()
    secret = os.environ.get("PREFS_TOKEN_SECRET", "")
    if not secret.strip():
        print("PREFS_TOKEN_SECRET is unset", file=sys.stderr)
        return 2
    try:
        print(mint(args.email, secret, args.purpose, args.mode, args.ttl))
    except PrefsMintError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
