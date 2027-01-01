"""Devon web header-only auth: no credential ever rides a URL.

Before: the console adapter and webhook adapter accepted the legacy
``?token=`` query shape, so the credential leaked into logs, browser
history and referrers.

After: header-only everywhere on console/adapter/bridge surfaces. A
``token`` query parameter is refused with code ``token_in_query`` and
a migration hint, even alongside a valid header, and its value is
never echoed. Existing header clients (Vercel UI Authorization,
console page X-Console-Token, media blob fetch, webhook
X-Webhook-Token / signature) keep working; per-session and media
semantics are preserved.
"""
import json
import pathlib
import time
import types
import unittest
import urllib.error
import urllib.request

from nomorals.api.server import DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer
from nomorals.social.chat.web import WebAdapter
from nomorals.social.chat.webhook import WebhookAdapter, sign_payload

ROOT = pathlib.Path(__file__).resolve().parents[1]
OWNER = "owner-" + "tok"
CONSOLE_SECRET = "console-" + "secret-value"
HOOK_SECRET = "hook-" + "secret-value"
SIGN_SECRET = "sign-" + "secret-value"


def _http(method, url, body=None, headers=None, raw=None):
    data = raw if raw is not None else (
        json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _json(raw):
    return json.loads(raw or b"{}")


class _Started(unittest.TestCase):
    def _start(self, adapter, seen):
        self.assertTrue(adapter.start(seen.append))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return f"http://127.0.0.1:{adapter.port}"


class ConsoleHeaderAuthTests(_Started):
    def setUp(self):
        self.seen = []
        self.adapter = WebAdapter(host="127.0.0.1", port=0,
                                  token=CONSOLE_SECRET)
        self.base = self._start(self.adapter, self.seen)
        self.hdr = {"X-Console-Token": CONSOLE_SECRET}

    def test_query_token_refused_on_message_even_correct(self):
        status, raw = _http(
            "POST", f"{self.base}/console/message?token={CONSOLE_SECRET}",
            {"text": "hello"})
        payload = _json(raw)
        self.assertEqual(status, 403, payload)
        self.assertEqual(payload.get("code"), "token_in_query")
        self.assertIn("X-Console-Token", payload.get("error", ""))
        self.assertNotIn(CONSOLE_SECRET, raw.decode())
        self.assertEqual(self.seen, [])

    def test_query_token_refused_even_with_valid_header(self):
        status, raw = _http(
            "POST", f"{self.base}/console/message?token=whatever",
            {"text": "hello"}, self.hdr)
        self.assertEqual(status, 403)
        self.assertEqual(_json(raw).get("code"), "token_in_query")
        self.assertNotIn(b"whatever", raw)
        self.assertEqual(self.seen, [])

    def test_header_client_still_works(self):
        status, raw = _http("POST", f"{self.base}/console/message",
                            {"text": "hello"}, self.hdr)
        self.assertEqual(status, 200, raw)
        self.assertEqual(len(self.seen), 1)
        status, raw = _http("GET", f"{self.base}/console/parts",
                            headers=self.hdr)
        self.assertEqual(status, 200, raw)
        status, raw = _http("GET", f"{self.base}/console/typing",
                            headers=self.hdr)
        self.assertEqual(status, 200, raw)

    def test_bad_header_is_distinct_bad_token(self):
        status, raw = _http("GET", f"{self.base}/console/parts",
                            headers={"X-Console-Token": "nope"})
        payload = _json(raw)
        self.assertEqual(status, 403)
        self.assertEqual(payload.get("code"), "bad_token")
        self.assertNotIn(b"nope", raw)

    def test_query_token_refused_on_parts_typing_media_page_health(self):
        for path in ("/console/parts", "/console/typing",
                     "/console/media?id=" + "a" * 32, "/", "/console",
                     "/health"):
            sep = "&" if "?" in path else "?"
            status, raw = _http(
                "GET", f"{self.base}{path}{sep}token={CONSOLE_SECRET}",
                headers=self.hdr)
            self.assertEqual(status, 403, (path, raw))
            self.assertEqual(_json(raw).get("code"), "token_in_query",
                             path)
            self.assertNotIn(CONSOLE_SECRET, raw.decode())

    def test_page_and_health_clean_without_query_token(self):
        status, raw = _http("GET", f"{self.base}/")
        self.assertEqual(status, 200)
        self.assertIn(b"X-Console-Token", raw)
        status, raw = _http("GET", f"{self.base}/health")
        self.assertEqual(status, 200)
        self.assertTrue(_json(raw).get("ok"))


class ConsoleNoTokenConfiguredTests(_Started):
    def test_query_token_still_refused_open_localhost(self):
        seen = []
        adapter = WebAdapter(host="127.0.0.1", port=0, token="")
        base = self._start(adapter, seen)
        status, raw = _http("POST", f"{base}/console/message?token=x",
                            {"text": "hello"})
        self.assertEqual(status, 403)
        self.assertEqual(_json(raw).get("code"), "token_in_query")
        self.assertEqual(seen, [])
        status, _raw = _http("POST", f"{base}/console/message",
                             {"text": "hello"})
        self.assertEqual(status, 200)
        self.assertEqual(len(seen), 1)


class WebhookHeaderAuthTests(_Started):
    def test_query_token_refused_header_works(self):
        seen = []
        adapter = WebhookAdapter(host="127.0.0.1", port=0,
                                 token=HOOK_SECRET)
        base = self._start(adapter, seen)
        status, raw = _http(
            "POST", f"{base}/hook/alerts?token={HOOK_SECRET}",
            {"text": "hi"})
        payload = _json(raw)
        self.assertEqual(status, 403, payload)
        self.assertEqual(payload.get("code"), "token_in_query")
        self.assertIn("X-Webhook-Token", payload.get("error", ""))
        self.assertNotIn(HOOK_SECRET, raw.decode())
        self.assertEqual(seen, [])
        status, raw = _http(
            "POST", f"{base}/hook/alerts?token=whatever",
            {"text": "hi"}, {"X-Webhook-Token": HOOK_SECRET})
        self.assertEqual(status, 403)
        self.assertEqual(seen, [])
        status, raw = _http(
            "POST", f"{base}/hook/alerts", {"text": "hi"},
            {"X-Webhook-Token": HOOK_SECRET})
        self.assertEqual(status, 200, raw)
        self.assertEqual(len(seen), 1)

    def test_signed_mode_query_token_refused_signature_works(self):
        seen = []
        adapter = WebhookAdapter(host="127.0.0.1", port=0,
                                 signing_secret=SIGN_SECRET)
        base = self._start(adapter, seen)
        body = json.dumps({"text": "hi"}).encode()
        sig = {"X-Webhook-Signature": sign_payload(SIGN_SECRET, body)}
        status, raw = _http("POST", f"{base}/hook/alerts?token=x",
                            headers=sig, raw=body)
        self.assertEqual(status, 403)
        self.assertEqual(_json(raw).get("code"), "token_in_query")
        self.assertEqual(seen, [])
        status, raw = _http("POST", f"{base}/hook/alerts",
                            headers=sig, raw=body)
        self.assertEqual(status, 200, raw)
        self.assertEqual(len(seen), 1)


class BridgeHeaderAuthTests(_Started):
    def setUp(self):
        self.seen = []
        self.adapter = WebAdapter(host="127.0.0.1", port=0,
                                  token=CONSOLE_SECRET)
        self._start(self.adapter, self.seen)
        self.api = APIServer(
            types.SimpleNamespace(), token=OWNER,
            console_origin=f"http://127.0.0.1:{self.adapter.port}",
            console_token=CONSOLE_SECRET)

    def test_query_token_refused_pre_upstream_all_bridge_routes(self):
        cases = [
            ("POST", "/console/message", {"text": "hello"}),
            ("GET", "/console/parts", {}),
            ("GET", "/console/typing", {}),
            ("GET", "/console/media", {"id": "a" * 32}),
        ]
        for method, path, body in cases:
            query = {"token": OWNER}
            if path.endswith("/media"):
                query["id"] = "a" * 32
            status, payload = self.api.dispatch(
                method, path, body, query, principal=OWNER_PRINCIPAL)
            self.assertEqual(status, 403, (path, payload))
            self.assertEqual(payload.get("code"), "token_in_query", path)
            self.assertIn("Authorization: Bearer",
                          payload.get("error", ""))
            self.assertNotIn(OWNER, json.dumps(payload))
        self.assertEqual(self.seen, [])

    def test_query_token_refused_before_owner_check(self):
        # Even a non-owner gets the migration refusal, not a hint
        # about owner-only routing, and nothing reaches upstream.
        status, payload = self.api.dispatch(
            "GET", "/console/parts", {}, {"token": "x"},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(payload.get("code"), "token_in_query")
        self.assertEqual(self.seen, [])

    def test_owner_bridge_header_flow_unchanged(self):
        status, payload = self.api.dispatch(
            "POST", "/console/message", {"text": "hello"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(len(self.seen), 1)
        status, payload = self.api.dispatch(
            "GET", "/console/parts", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        status, payload = self.api.dispatch(
            "GET", "/console/typing", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)


class SourceShapeTests(unittest.TestCase):
    def test_no_query_token_auth_remains_in_adapters(self):
        for rel in ("nomorals/social/chat/web.py",
                    "nomorals/social/chat/webhook.py"):
            src = (ROOT / rel).read_text()
            self.assertNotIn('query.get("token"', src, rel)
            self.assertIn("token_in_query", src, rel)

    def test_docs_name_migration(self):
        readme = (ROOT / "web/vercel/README.md").read_text()
        self.assertIn("token_in_query", readme)
        self.assertIn("X-Webhook-Token", readme)


if __name__ == "__main__":
    unittest.main()
