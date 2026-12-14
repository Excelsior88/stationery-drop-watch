"""Nov 30, 2026 (owner t2320u): /.well-known/nostr.json answers the NIP-05 lookup for
stationerydropwatch@stationerydropwatch.com with the account's hex public key and Access-Control-Allow-Origin: *."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIDDLEWARE = ROOT / "site/functions/_middleware.js"
NPUB = "npub1mwksj2uvfrt5rgc9z9cl9rpwu4azzvvy07es2jnsrwg0lcpask3q9x8ahv"
HEX = "dbad092b8c48d741a3051171f28c2ee57a2131847fb3054a701b90ffe03d85a2"
CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def npub_to_hex(npub):
    hrp, data = npub.rsplit("1", 1)
    assert hrp == "npub"
    acc = bits = 0
    out = bytearray()
    for v in [CHARSET.index(c) for c in data][:-6]:
        acc, bits = (acc << 5) | v, bits + 5
        while bits >= 8:
            bits -= 8
            out.append((acc >> bits) & 255)
    return out.hex()


class NostrNip05Tests(unittest.TestCase):
    def test_security_headers_match_the_site_policy(self):
        headers = (ROOT / "cloudflare" / "_headers").read_text()
        csp = next(line.strip().split(": ", 1)[1] for line in headers.splitlines() if line.strip().startswith("Content-Security-Policy:"))
        src = MIDDLEWARE.read_text()
        self.assertIn(csp, src)
        self.assertIn("max-age=31536000; includeSubDomains", src)
        self.assertIn('"x-frame-options": "SAMEORIGIN"', src)
        self.assertIn('"access-control-allow-origin": "*"', src)
        self.assertIn("SECURITY_TXT", src)

    def test_hex_key_is_the_npub(self):
        self.assertEqual(npub_to_hex(NPUB), HEX)
        self.assertIn(HEX, MIDDLEWARE.read_text())

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_middleware_serves_nostr_json_with_cors(self):
        script = """
import { onRequest } from %s;
const ctx = (path, method = "GET") => ({
  request: new Request("https://stationerydropwatch.com" + path, { method }),
  env: { ASSETS: { fetch: async () => new Response("nf", { status: 200 }) } },
  next: async () => new Response("asset", { status: 200 }),
});
const out = {};
for (const [k, p, m] of [["get", "/.well-known/nostr.json", "GET"], ["head", "/.well-known/nostr.json", "HEAD"],
                         ["options", "/.well-known/nostr.json", "OPTIONS"], ["q", "/.well-known/nostr.json?name=stationerydropwatch", "GET"],
                         ["other", "/.well-known/security.txt", "GET"], ["home", "/", "GET"]]) {
  const r = await onRequest(ctx(p, m));
  out[k] = { status: r.status, cors: r.headers.get("access-control-allow-origin"), type: r.headers.get("content-type"), body: await r.text(), hsts: r.headers.get("strict-transport-security"), xfo: r.headers.get("x-frame-options"), csp: r.headers.get("content-security-policy") };
}
console.log(JSON.stringify(out));
""" % json.dumps(MIDDLEWARE.as_uri())
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "t.mjs"
            f.write_text(script)
            res = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)
        for k in ("get", "q"):
            self.assertEqual(res[k]["status"], 200)
            self.assertEqual(res[k]["cors"], "*")
            self.assertTrue(res[k]["type"].startswith("application/json"))
            self.assertEqual(json.loads(res[k]["body"]), {"names": {"stationerydropwatch": HEX}})
        self.assertEqual((res["head"]["status"], res["head"]["cors"], res["head"]["body"]), (200, "*", ""))
        self.assertEqual((res["options"]["status"], res["options"]["cors"]), (204, "*"))
        for k in ("get", "head", "options", "q"):
            self.assertIn("max-age=31536000; includeSubDomains", res[k]["hsts"])
            self.assertEqual(res[k]["xfo"], "SAMEORIGIN")
            self.assertIn("default-src 'self'", res[k]["csp"])
            self.assertEqual(res[k]["cors"], "*")
        self.assertEqual((res["other"]["status"], res["other"]["cors"], res["other"]["body"]), (200, None, "asset"))
        self.assertIn("max-age=31536000; includeSubDomains", res["other"]["hsts"])
        self.assertEqual(res["other"]["xfo"], "SAMEORIGIN")
        self.assertIn("default-src 'self'", res["other"]["csp"])
        self.assertEqual((res["home"]["status"], res["home"]["cors"], res["home"]["body"]), (200, None, "asset"))
        self.assertIsNone(res["home"]["hsts"])


if __name__ == "__main__":
    unittest.main()
