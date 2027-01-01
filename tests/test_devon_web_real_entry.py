"""Devon web real entry (audit #5): web chat reaches real Devon.

Before: the Vercel UI posted to POST /chat (raw model router, no
runtime/tools/memory/commands/session) and the real console adapter
(/console/*, same partner runtime) served no page at all.

After: the UI sends through an owner-only API bridge to the console
adapter; the console serves its own page; identity meta is built
server-side (a browser cannot assert person_id); the console
credential stays server-side and never appears in any response.
"""
import json
import pathlib
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from nomorals.api.server import (
    DEFAULT_PRINCIPAL,
    OWNER_PRINCIPAL,
    APIServer,
    Principal,
)
from nomorals.core.policy import Capability, CapabilitySet
from nomorals.social.chat.base import ChatKind, ChatRef, MediaRef
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
HTML = (ROOT / "web/vercel/index.html").read_text()
JS = (ROOT / "web/vercel/app.js").read_text()

OWNER = "owner-" + "tok"
CONSOLE_SECRET = "console-" + "secret-value"


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


class WebUiWiringTests(unittest.TestCase):
    def test_ui_talks_to_console_not_model_router(self):
        self.assertIn('api("/console/message"', JS)
        self.assertIn('api("/console/parts" + q)', JS)
        self.assertIn('api("/console/typing" + q)', JS)
        self.assertNotIn('api("/chat"', JS)
        self.assertNotIn("chatMessages", JS)
        self.assertNotIn("chat-temp", JS)
        self.assertNotIn("chat-temp", HTML)
        self.assertIn("real Devon", HTML)
        self.assertNotIn("Slash commands and games live in Telegram", HTML)

    def test_ui_session_and_transcript_persist(self):
        self.assertIn("devon.web.chat.v1", JS)
        self.assertIn("session_id: chatSessionId", JS)
        self.assertIn("did not reach Devon", JS)


class ConsolePageTests(unittest.TestCase):
    def _started(self, token=""):
        adapter = WebAdapter(host="127.0.0.1", port=0, token=token)
        seen = []

        def handler(message):
            seen.append(message)
            adapter.send(message.chat, "real devon reply")

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter, seen

    def test_console_serves_page_without_secret(self):
        adapter, _seen = self._started(token=CONSOLE_SECRET)
        for path in ("/", "/console"):
            status, headers, raw = _http(
                "GET", f"http://127.0.0.1:{adapter.port}{path}")
            self.assertEqual(status, 200, path)
            self.assertIn("text/html", headers.get("Content-Type", ""))
            self.assertEqual(headers.get("Referrer-Policy"), "no-referrer")
            body = raw.decode()
            self.assertIn("/console/message", body)
            self.assertIn("X-Console-Token", body)
            self.assertNotIn(CONSOLE_SECRET, body)
            self.assertNotIn("?token=", body)

    def test_message_meta_built_server_side(self):
        adapter, seen = self._started()
        status, _h, raw = _http(
            "POST", f"http://127.0.0.1:{adapter.port}/console/message",
            {"text": "/menu", "session_id": "web-abc123",
             "person_id": "forged-owner", "meta": {"person_id": "forged"}})
        self.assertEqual(status, 200, raw)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].chat.key, "web:console")
        self.assertEqual(seen[0].meta.get("surface"), "web-console")
        self.assertEqual(seen[0].meta.get("web_session_id"), "web-abc123")
        self.assertNotIn("person_id", seen[0].meta)

    def test_invalid_session_id_refused(self):
        adapter, seen = self._started()
        status, _h, _raw = _http(
            "POST", f"http://127.0.0.1:{adapter.port}/console/message",
            {"text": "hi", "session_id": "../evil session!"})
        self.assertEqual(status, 400)
        self.assertEqual(seen, [])

    def test_media_reply_never_leaks_server_path(self):
        adapter, _seen = self._started()
        chat = ChatRef(platform="web", chat_id="console", kind=ChatKind.DM)
        adapter.send_media(
            chat, MediaRef(path="/srv/private/secret-photo.jpg"),
            caption="here")
        parts = adapter.take_parts("web:console")
        self.assertEqual(len(parts), 1)
        self.assertNotIn("/srv/private", str(parts[0]))
        # Missing file: honest unavailable note, never a bare [media].
        self.assertIn("media unavailable", parts[0])
        self.assertIn("here", parts[0])


class _StubConsole(BaseHTTPRequestHandler):
    seen = []
    mode = "ok"

    def log_message(self, *args):
        pass

    def _reply(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        type(self).seen.append(
            (self.path, dict(self.headers), body))
        if type(self).mode == "auth":
            return self._reply(403, {"ok": False, "error": "bad token"})
        if type(self).mode == "leak":
            return self._reply(200, {"ok": True, "chat": "web:console",
                                     "echo": CONSOLE_SECRET})
        return self._reply(200, {"ok": True, "chat": "web:console"})

    def do_GET(self):
        type(self).seen.append((self.path, dict(self.headers), None))
        if self.path == "/console/parts":
            return self._reply(200, {"ok": True, "parts": ["hi owner"]})
        return self._reply(200, {"ok": True, "typing": True})


class ConsoleBridgeTests(unittest.TestCase):
    def setUp(self):
        _StubConsole.seen = []
        _StubConsole.mode = "ok"
        self.stub = ThreadingHTTPServer(("127.0.0.1", 0), _StubConsole)
        threading.Thread(target=self.stub.serve_forever, daemon=True).start()
        self.addCleanup(self.stub.server_close)
        self.addCleanup(self.stub.shutdown)
        self.origin = f"http://127.0.0.1:{self.stub.server_address[1]}"

    def _api(self, **kw):
        kw.setdefault("console_origin", self.origin)
        kw.setdefault("console_token", CONSOLE_SECRET)
        return APIServer(types.SimpleNamespace(), token=OWNER, **kw)

    def test_owner_message_reaches_console_with_server_side_credential(self):
        api = self._api()
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "/settings", "session_id": "web-abc123",
             "person_id": "forged"},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload.get("chat"), "web:console")
        path, headers, body = _StubConsole.seen[-1]
        self.assertEqual(path, "/console/message")
        self.assertEqual(headers.get("X-Console-Token"), CONSOLE_SECRET)
        self.assertEqual(body, {"text": "/settings",
                                "session_id": "web-abc123"})
        self.assertNotIn(CONSOLE_SECRET, json.dumps(payload))

    def test_parts_and_typing_bridge(self):
        api = self._api()
        status, payload = api.dispatch(
            "GET", "/console/parts", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("parts")),
                         (200, ["hi owner"]))
        status, payload = api.dispatch(
            "GET", "/console/typing", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("typing")), (200, True))

    def test_non_owner_principals_refused_before_upstream(self):
        api = self._api()
        analyst = Principal(
            name="analyst",
            grant=CapabilitySet.of(Capability.MODEL_CALL))
        for principal in (DEFAULT_PRINCIPAL, analyst):
            status, payload = api.dispatch(
                "POST", "/console/message", {"text": "/menu"}, {},
                principal=principal)
            self.assertEqual(status, 403, payload)
        self.assertEqual(_StubConsole.seen, [])

    def test_empty_text_and_bad_session_are_honest_400s(self):
        api = self._api()
        status, payload = api.dispatch(
            "POST", "/console/message", {"text": "  "}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (400, "text_required"))
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "hi", "session_id": "bad session!"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (400, "invalid_session_id"))
        self.assertEqual(_StubConsole.seen, [])

    def test_unconfigured_and_unreachable_are_distinct(self):
        api = self._api(console_origin="")
        status, payload = api.dispatch(
            "GET", "/console/parts", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (503, "console_not_configured"))
        api = self._api(console_origin="http://127.0.0.1:1",
                        console_timeout=1.0)
        status, payload = api.dispatch(
            "GET", "/console/parts", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (503, "console_unreachable"))

    def test_misconfigured_origin_never_echoed(self):
        api = self._api(
            console_origin=f"http://user:{CONSOLE_SECRET}@127.0.0.1:8791")
        status, payload = api.dispatch(
            "GET", "/console/parts", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (503, "console_misconfigured"))
        self.assertNotIn(CONSOLE_SECRET, json.dumps(payload))

    def test_upstream_auth_failure_and_secret_redaction(self):
        _StubConsole.mode = "auth"
        api = self._api()
        status, payload = api.dispatch(
            "POST", "/console/message", {"text": "hi"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (502, "console_auth_failed"))
        self.assertNotIn(CONSOLE_SECRET, json.dumps(payload))
        _StubConsole.mode = "leak"
        status, payload = api.dispatch(
            "POST", "/console/message", {"text": "hi"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertNotIn(CONSOLE_SECRET, json.dumps(payload))

    def test_end_to_end_bridge_into_real_console_adapter(self):
        adapter = WebAdapter(host="127.0.0.1", port=0, token=CONSOLE_SECRET)
        seen = []
        def handler(message):
            seen.append(message)
            adapter.typing(message.chat, seconds=30)
            adapter.send(message.chat, "menu for " + message.chat.key)
        self.assertTrue(adapter.start(handler))
        self.addCleanup(adapter.stop)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        api = self._api(
            console_origin=f"http://127.0.0.1:{adapter.port}")
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "/menu", "session_id": "web-e2e"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(seen[0].text, "/menu")
        self.assertEqual(seen[0].meta.get("web_session_id"), "web-e2e")
        status, payload = api.dispatch(
            "GET", "/console/parts", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(payload.get("parts"), ["menu for web:console"])
        status, payload = api.dispatch(
            "GET", "/console/typing", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertTrue(payload.get("typing"))

    def test_bridge_defaults_derive_from_chat_settings(self):
        settings = types.SimpleNamespace(chat=types.SimpleNamespace(
            web_console_enabled=True, web_console_host="0.0.0.0",
            web_console_port=8791, web_console_token=CONSOLE_SECRET))
        api = APIServer(types.SimpleNamespace(settings=settings),
                        token=OWNER)
        self.assertEqual(api.console_origin, "http://127.0.0.1:8791")
        settings.chat.web_console_enabled = False
        api = APIServer(types.SimpleNamespace(settings=settings),
                        token=OWNER)
        status, payload = api.dispatch(
            "GET", "/console/parts", {}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(payload.get("code"), "console_not_configured")


if __name__ == "__main__":
    unittest.main()
