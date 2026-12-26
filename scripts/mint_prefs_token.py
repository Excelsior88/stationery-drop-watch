#!/usr/bin/env python3
"""Mint an HMAC-signed /api/email-prefs token. Same format as site/functions/_prefs-token.js.

Used by the box-local restock sender, which currently lives outside this repo.
Requires PREFS_TOKEN_SECRET. Never print the secret. Prints only the opaque token.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def mint(email: str, secret: str, purpose: str = "manage", mode: str = "", ttl: int | None = None) -> str:
    kind = "cadence" if purpose == "cadence" else "manage"
    lifetime = ttl if ttl is not None else (7 * 24 * 3600 if kind == "cadence" else 24 * 3600)
    payload = {
        "v": 1,
        "e": email.strip().lower(),
        "p": kind,
        "exp": int(time.time()) + int(lifetime),
        "n": secrets.token_hex(16),
    }
    if kind == "cadence":
        if mode not in ("daily", "instant"):
            raise SystemExit("cadence tokens need --mode daily or --mode instant")
        payload["m"] = mode
    body = b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = b64url(hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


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
    print(mint(args.email, secret, args.purpose, args.mode, args.ttl))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
