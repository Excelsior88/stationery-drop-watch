"""Opaque preference-token minting: no email in the token, fail loud on KV errors."""
from __future__ import annotations

import base64
import io
import json
import os
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
import sys

sys.path.insert(0, str(ROOT / "scripts"))
import mint_prefs_token  # noqa: E402

EMAIL = "Reader.Name+alerts@Example.COM"


def email_needles(email: str) -> list[str]:
    values = {email, email.lower(), email.upper()}
    needles: list[str] = []
    for value in values:
        raw = value.encode("utf-8")
        b64 = base64.b64encode(raw).decode("ascii")
        b64url = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        needles.extend(
            [
                value,
                value.replace("@", "%40"),
                b64,
                b64.rstrip("="),
                b64url,
            ]
        )
    return [n for n in dict.fromkeys(needles) if n]


class MemoryStore:
    def __init__(self) -> None:
        self.rows: dict[str, str] = {}
        self.fail = False

    def __call__(self, key: str, value: str, ttl: int) -> None:
        if self.fail:
            raise mint_prefs_token.PrefsMintError("PREFS KV store write failed")
        self.rows[key] = value
        self.ttl = ttl


class MintPrefsTokenTests(unittest.TestCase):
    def test_token_and_urls_never_contain_the_email(self):
        store = MemoryStore()
        manage = mint_prefs_token.mint(EMAIL, "prefs-test-secret", "manage", store=store)
        self.assertRegex(manage, r"^[0-9a-f]{64}$")
        manage_url = f"https://stationerydropwatch.com/api/email-prefs?token={manage}"
        for needle in email_needles(EMAIL):
            self.assertNotIn(needle, manage)
            self.assertNotIn(needle, manage_url)
        record = json.loads(store.rows[mint_prefs_token.KEY_PREFIX + manage])
        self.assertEqual(record["e"], EMAIL.lower())
        self.assertEqual(record["p"], "manage")
        self.assertNotIn("m", record)
        with self.assertRaises(mint_prefs_token.PrefsMintError):
            mint_prefs_token.mint(EMAIL, "prefs-test-secret", "cadence", store=store)

    def test_custom_lifetime_caps_both_expiry_and_kv_storage_at_one_day(self):
        for requested, expected in ((90, 90), (86400, 86400), (172800, 86400)):
            with self.subTest(ttl=requested), mock.patch.object(mint_prefs_token.time, "time", return_value=1000):
                store = MemoryStore()
                token = mint_prefs_token.mint(EMAIL, "prefs-test-secret", ttl=requested, store=store)
                record = json.loads(store.rows[mint_prefs_token.KEY_PREFIX + token])
                self.assertEqual(record["exp"], 1000 + expected)
                self.assertEqual(store.ttl, expected)

    def test_store_write_failure_does_not_return_a_token(self):
        store = MemoryStore()
        store.fail = True
        with self.assertRaises(mint_prefs_token.PrefsMintError) as raised:
            mint_prefs_token.mint(EMAIL, "prefs-test-secret", "manage", store=store)
        self.assertIn("write failed", str(raised.exception))
        self.assertEqual(store.rows, {})

    def test_missing_kv_config_fails_loud(self):
        env = {k: v for k, v in os.environ.items() if k not in {
            "CLOUDFLARE_API_TOKEN", "CF_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID",
            "CF_ACCOUNT_ID", "PREFS_KV_NAMESPACE_ID",
        }}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(mint_prefs_token.PrefsMintError) as raised:
                mint_prefs_token.store_config()
        self.assertIn("PREFS KV store is not configured", str(raised.exception))

    def test_kv_http_failure_fails_loud(self):
        cfg = {"token": "t", "account": "a", "namespace": "n"}
        error = urllib.error.HTTPError("https://example.invalid", 500, "nope", hdrs=None, fp=io.BytesIO(b""))
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(mint_prefs_token.PrefsMintError) as raised:
                mint_prefs_token.put_kv("prefs:abc", "{}", 60, cfg)
        self.assertIn("HTTP 500", str(raised.exception))

    def test_put_kv_success_encodes_key_and_ttl(self):
        cfg = {"token": "secret-token", "account": "acct/id", "namespace": "ns id"}
        captured = {}

        class FakeResponse:
            status = 200

            def read(self):
                return b'{"success":true}'

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, timeout=0):
            captured["url"] = request.full_url
            captured["method"] = request.get_method()
            captured["body"] = request.data
            captured["timeout"] = timeout
            return FakeResponse()

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            mint_prefs_token.put_kv("prefs:abc", '{"v":1}', 90, cfg)
        self.assertEqual(captured["method"], "PUT")
        self.assertEqual(captured["body"], b'{"v":1}')
        self.assertIn("/accounts/acct%2Fid/storage/kv/namespaces/ns%20id/values/prefs%3Aabc?", captured["url"])
        self.assertIn("expiration_ttl=90", captured["url"])
        self.assertNotIn("prefs:abc", captured["url"].split("?", 1)[0])

    def test_cli_missing_secret_exits_nonzero(self):
        with mock.patch.dict(os.environ, {"PREFS_TOKEN_SECRET": ""}, clear=False):
            with mock.patch("sys.argv", ["mint_prefs_token.py", "--email", EMAIL]):
                self.assertEqual(mint_prefs_token.main(), 2)


if __name__ == "__main__":
    unittest.main()
