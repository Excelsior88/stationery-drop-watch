"""Cloudflare challenge fallback in scripts/checker.py (Dec 12, 2026).

A local HTTP server plays a shop whose Cloudflare challenges Python requests (it sends
"Connection: keep-alive"; curl does not) and answers curl. The real curl binary is used.
"""
import json
import shutil
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import requests

import scripts.checker as checker

PRODUCT = {"title": "Thing", "available": True, "tags": [], "variants": [{"id": 1, "title": "Default Title", "available": True, "price": 100}]}


def _serve(behavior):
    """behavior(handler, is_python) -> None. Returns (server, log) where log lists (is_python, path, user_agent)."""
    log = []

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            is_python = self.headers.get("Connection", "").lower() == "keep-alive"
            log.append((is_python, self.path, self.headers.get("User-Agent")))
            behavior(self, is_python)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, log


def _send(h, status, body=b"", headers=None):
    h.send_response(status)
    for k, v in (headers or {}).items():
        h.send_header(k, v)
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)


CHALLENGE = {"Content-Type": "text/html; charset=UTF-8", "cf-mitigated": "challenge", "Server": "cloudflare", "CF-RAY": "abc-ORD"}


def challenge_python_only(h, is_python):
    if is_python:
        return _send(h, 403, b"<html>Just a moment</html>", CHALLENGE)
    if h.path == "/robots.txt":
        return _send(h, 200, b"User-agent: *\nDisallow: /cart\n", {"Content-Type": "text/plain"})
    if h.path == "/products/thing.js":
        return _send(h, 200, json.dumps(PRODUCT).encode(), {"Content-Type": "text/javascript; charset=utf-8"})
    return _send(h, 404, b"nope", {"Content-Type": "text/plain"})


@unittest.skipUnless(shutil.which("curl"), "curl binary needed")
class CurlFallbackTests(unittest.TestCase):
    def setUp(self):
        self._p = [patch.object(checker, "DELAY", 0.01), patch.object(checker, "CURL_BIN", shutil.which("curl"))]
        for p in self._p:
            p.start()

    def tearDown(self):
        for p in self._p:
            p.stop()

    def _host(self, behavior):
        server, log = _serve(behavior)
        self.addCleanup(server.shutdown)
        return checker.Host(f"http://127.0.0.1:{server.server_address[1]}"), log, server.server_address[1]

    def test_challenged_host_switches_to_curl_once_and_stays_there(self):
        h, log, port = self._host(challenge_python_only)
        r = h.get(f"http://127.0.0.1:{port}/products/thing.js")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["title"], "Thing")
        self.assertEqual(h.transport, "curl")
        for _ in range(3):
            h.get(f"http://127.0.0.1:{port}/products/thing.js?n={_}")
        # robots.txt was the one challenged python request; everything after that is curl.
        self.assertEqual([x for x in log if x[0]], [(True, "/robots.txt", checker.UA)])
        self.assertEqual(len([x for x in log if not x[0]]), 1 + 1 + 3)  # robots via curl, product via curl, 3 more
        self.assertTrue(all(x[2] == checker.UA for x in log), "curl must send the checker's own User-Agent")

    def test_robots_rules_are_read_through_curl(self):
        h, log, port = self._host(challenge_python_only)
        self.assertIn("Disallow: /cart", h.robots_text)
        self.assertFalse(h.allowed(f"http://127.0.0.1:{port}/cart"))
        with self.assertRaises(PermissionError):
            h.get(f"http://127.0.0.1:{port}/cart")

    def test_curl_also_challenged_is_tried_once_and_returns_the_403(self):
        def always(h, is_python):
            if h.path == "/robots.txt":
                return _send(h, 200)
            _send(h, 403, b"<html>Just a moment</html>", CHALLENGE)
        h, log, port = self._host(always)
        for n in range(4):
            r = h.get(f"http://127.0.0.1:{port}/products/thing.js?n={n}")
            self.assertEqual(r.status_code, 403)
        self.assertEqual(h.transport, "requests")
        self.assertEqual(len([x for x in log if not x[0]]), 1)  # curl tried exactly once for the host

    def test_plain_403_without_the_challenge_header_does_not_use_curl(self):
        def plain(h, is_python):
            if h.path == "/robots.txt":
                return _send(h, 200)
            _send(h, 403, b"forbidden", {"Content-Type": "text/plain"})
        h, log, port = self._host(plain)
        self.assertEqual(h.get(f"http://127.0.0.1:{port}/products/thing.js").status_code, 403)
        self.assertEqual([x for x in log if not x[0]], [])

    def test_no_curl_binary_keeps_the_old_behaviour(self):
        def product_challenge(h, is_python):
            if h.path == "/robots.txt":
                return _send(h, 200)
            return challenge_python_only(h, is_python)

        with patch.object(checker, "CURL_BIN", None):
            h, log, port = self._host(product_challenge)
            self.assertEqual(h.get(f"http://127.0.0.1:{port}/products/thing.js").status_code, 403)
        self.assertEqual([x for x in log if not x[0]], [])

    def test_unresolved_robots_challenge_stops_before_products(self):
        def deny(h, is_python):
            _send(h, 403, b"denied", CHALLENGE)

        h, log, port = self._host(deny)
        self.assertTrue(h.robots_paused)
        self.assertEqual(h.robots_pause_reason, "HTTP 403")
        with self.assertRaises(PermissionError):
            h.get(f"http://127.0.0.1:{port}/products/thing.js")
        self.assertEqual(log, [(True, "/robots.txt", checker.UA), (False, "/robots.txt", checker.UA)])

    def test_curl_refuses_to_follow_a_redirect_to_a_link_only_host(self):
        def redirect(h, is_python):
            if is_python:
                return _send(h, 403, b"x", CHALLENGE)
            if h.path == "/robots.txt":
                return _send(h, 200, b"", {"Content-Type": "text/plain"})
            return _send(h, 302, b"", {"Location": "http://link-only.invalid/products/x.js"})
        h, log, port = self._host(redirect)
        with patch.object(checker, "LINK_ONLY_HOSTS", {"link-only.invalid"}):
            h.transport = "curl"
            with self.assertRaises(checker.LinkOnlyHostError):
                h.get(f"http://127.0.0.1:{port}/products/y.js")

    def test_curl_follows_a_normal_redirect(self):
        def redirect(h, is_python):
            if h.path == "/old.js":
                return _send(h, 301, b"", {"Location": "/products/thing.js"})
            return challenge_python_only(h, is_python)
        h, log, port = self._host(redirect)
        h.transport = "curl"
        r = h.get(f"http://127.0.0.1:{port}/old.js")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["title"], "Thing")

    def test_is_cf_challenge_needs_the_header(self):
        def resp(status, **headers):
            r = requests.Response()
            r.status_code = status
            r.headers.update(headers)
            return r
        self.assertTrue(checker.is_cf_challenge(resp(403, **{"cf-mitigated": "challenge"})))
        self.assertTrue(checker.is_cf_challenge(resp(403, **{"CF-Mitigated": "Challenge"})))
        self.assertFalse(checker.is_cf_challenge(resp(403)))
        self.assertFalse(checker.is_cf_challenge(resp(200, **{"cf-mitigated": "challenge"})))

    def test_curl_failure_is_a_connection_error(self):
        with self.assertRaises(requests.exceptions.ConnectionError):
            checker.curl_fetch("http://127.0.0.1:9/never", timeout=3)


if __name__ == "__main__":
    unittest.main()
