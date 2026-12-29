"""26 Dec 2026 PR 4: email auth, 3-step signup, privacy-safe rate limits."""
import json
import re
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as site  # noqa: E402
import mint_prefs_token  # noqa: E402

SITE = ROOT / "site"
HOME_TITLE = "Hobonichi, dot grid and ink restock tracker · Drop Watch"


class SignupStepsTests(unittest.TestCase):
    def test_signup_box_has_three_compact_steps(self):
        doc = site.signup()
        self.assertIn('class="signup-disclosure"', doc)
        self.assertNotIn('data-step="', doc)
        self.assertLess(doc.index("What would you like to watch?"), doc.index("How often should we email you?"))
        self.assertLess(doc.index("How often should we email you?"), doc.index('name="email_address"'))
        self.assertIn("up to 10", doc)
        self.assertIn("Item alerts need Instant delivery", doc)
        self.assertIn("Your previous Daily or Instant choice returns when the draft list is empty.", doc)
        self.assertIn('class="signup-summary"', doc)
        self.assertIn("Notify me", doc)
        self.assertIn('href="/api/email-prefs"', doc)
        self.assertIn("Manage existing alerts", doc)
        self.assertEqual(doc.count("kit-signup-form"), 1)
        self.assertEqual(doc.count("<form"), 1)
        home = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertIn(f"<title>{HOME_TITLE}</title>", home)
        self.assertEqual(home.count("kit-signup-form"), 1)
        self.assertIn("What would you like to watch?", home)
        self.assertIn("Manage existing alerts", home)

    def test_css_and_js_keep_step_summary_and_cadence_restore(self):
        css = (ROOT / "site/assets/style.css").read_text(encoding="utf-8")
        js = (ROOT / "site/assets/app.js").read_text(encoding="utf-8")
        self.assertIn(".signup-disclosure-summary{", css)
        self.assertIn("details.signup-disclosure", js)
        self.assertIn(".signup-form.item-mode .strip-radio-daily{display:none}", css)
        self.assertIn("updateSignupSummary", js)
        self.assertIn("sdw-draft-cadence", js)
        self.assertIn('payload.set("cadence", watchingItem ? "instant"', js)


class PrivacyAndAuthSourceTests(unittest.TestCase):
    def test_privacy_describes_hashed_short_lived_abuse_storage(self):
        text = (SITE / "privacy/index.html").read_text(encoding="utf-8")
        built = site.build_privacy()
        for doc in (text, built):
            self.assertIn("salted hash", doc)
            self.assertIn("ten-minute", doc)
            self.assertIn("raw IP address is not", doc)
            self.assertNotIn("doesn't save your email address or IP address", doc)
            self.assertNotIn("with your address filled in", doc)
            self.assertIn("short-lived token", doc)
            self.assertIn("/api/email-prefs", doc)
            self.assertIn("Cloudflare KV", doc)
            self.assertIn("random, short-lived token rather than your email address", doc)

    def test_prefs_endpoint_requires_signed_tokens_and_fails_closed(self):
        src = (ROOT / "site/functions/api/email-prefs.js").read_text(encoding="utf-8")
        token = (ROOT / "site/functions/_prefs-token.js").read_text(encoding="utf-8")
        self.assertIn("PREFS_TOKEN_SECRET", src)
        self.assertIn("PREFS_TOKEN_SECRET", token)
        self.assertIn("PREFS_TOKENS", token)
        self.assertIn("verifyPrefsToken", src)
        self.assertIn("consumeNonce", src)
        self.assertIn("unconfigured", src)
        self.assertIn("prefs:", token)
        self.assertNotIn("b64url", token)
        self.assertIn('searchParams.get("email")', src)
        self.assertIn("legacyPrefsRedirect", src)
        self.assertNotIn("console.error", src.split("legacyPrefsRedirect")[1].split("function unavailablePage")[0])
        self.assertIn("GET never mutates", src)

    def test_rate_limit_hashes_ip_and_bounds_memory(self):
        helper = (ROOT / "site/functions/_rate-limit.js").read_text(encoding="utf-8")
        self.assertIn("SHA-256", helper)
        self.assertIn("MAX_MEMORY", helper)
        self.assertIn("RATE_LIMITER", helper)
        self.assertNotIn("${bucket}:${ip}:${windowId}", helper)
        self.assertNotIn("rate-limit/${encodeURIComponent(key)}", helper)

    def test_body_limit_is_16kb_on_both_endpoints(self):
        shared = (ROOT / "site/functions/_read-body.js").read_text(encoding="utf-8")
        self.assertIn("16 * 1024", shared)
        for rel in ("site/functions/api/subscribe.js", "site/functions/api/email-prefs.js"):
            src = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("parseLimitedBody", src, rel)
            self.assertIn("413", src, rel)

    def test_python_mint_stores_an_opaque_kv_reference(self):
        rows = {}

        def store(key, value, ttl):
            rows[key] = value
            self.stored_ttl = ttl

        token = mint_prefs_token.mint("A@B.co", "prefs-test-secret", "manage", 60, store=store)
        self.assertRegex(token, r"^[0-9a-f]{64}$")
        self.assertNotIn("A@B.co", token)
        self.assertNotIn("a@b.co", token)
        payload = json.loads(rows[mint_prefs_token.KEY_PREFIX + token])
        self.assertEqual(payload["e"], "a@b.co")
        self.assertEqual(payload["p"], "manage")
        self.assertNotIn("m", payload)
        self.assertGreater(payload["exp"], int(time.time()))
        self.assertEqual(self.stored_ttl, 60)


class FunctionSuites(unittest.TestCase):
    def test_node_function_suites(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("node not installed")
        for name in (
            "subscribe_function_test.mjs",
            "email_prefs_function_test.mjs",
            "prefs_opaque_token_test.mjs",
            "rate_limit_function_test.mjs",
        ):
            r = subprocess.run(["node", str(ROOT / "tests" / name)], capture_output=True, text=True, timeout=90)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
