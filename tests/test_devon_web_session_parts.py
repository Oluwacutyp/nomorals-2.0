"""Devon web session parts: concurrent tabs cannot steal replies.

Before (web-entry #5 residual): reply capture was one chat-scoped
queue for ``web:console``; two browser tabs polling at once split
reply parts between them, and the Vercel UI kept its session id in
localStorage, so tabs of one browser even shared an identity.

After: capture is a bounded per-chat log, every browser session
drains from its own cursor, the UI session id is per-tab
(sessionStorage), expired parts are reported as ``dropped``, and the
session registry is capped/TTL-expired. Identity and credential
safety from web-entry #5 are unchanged: the session id selects a
cursor only, never a person.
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
from unittest import mock

from nomorals.api.server import OWNER_PRINCIPAL, APIServer
from nomorals.social.chat.base import ChatKind, ChatRef
from nomorals.social.chat.web import WebAdapter
import nomorals.social.chat.web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
KEY = "web:console"
OWNER = "owner-" + "tok"
CONSOLE_SECRET = "console-" + "secret-value"


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


class SessionCursorTests(unittest.TestCase):
    def setUp(self):
        self.adapter = WebAdapter(host="127.0.0.1", port=0)
        self.chat = ChatRef(platform="web", chat_id="console",
                            kind=ChatKind.DM)

    def _send(self, *texts):
        for text in texts:
            self.adapter.send(self.chat, text)

    def test_two_tabs_each_receive_complete_stream(self):
        self.adapter.note_session(KEY, "tab-a")
        self.adapter.note_session(KEY, "tab-b")
        self._send("part one", "part two")
        # Tab A polls first and drains; tab B must still get everything.
        self.assertEqual(self.adapter.take_parts(KEY, "tab-a"),
                         ["part one", "part two"])
        self.assertEqual(self.adapter.take_parts(KEY, "tab-b"),
                         ["part one", "part two"])
        # Each part exactly once per tab.
        self.assertEqual(self.adapter.take_parts(KEY, "tab-a"), [])
        self.assertEqual(self.adapter.take_parts(KEY, "tab-b"), [])
        self._send("part three")
        self.assertEqual(self.adapter.take_parts(KEY, "tab-b"),
                         ["part three"])
        self.assertEqual(self.adapter.take_parts(KEY, "tab-a"),
                         ["part three"])

    def test_interleaved_polls_never_split_a_reply(self):
        self.adapter.note_session(KEY, "tab-a")
        self.adapter.note_session(KEY, "tab-b")
        got_a, got_b = [], []
        for i in range(6):
            self._send(f"p{i}")
            got_a += self.adapter.take_parts(KEY, "tab-a")
            if i % 2:
                got_b += self.adapter.take_parts(KEY, "tab-b")
        got_b += self.adapter.take_parts(KEY, "tab-b")
        self.assertEqual(got_a, [f"p{i}" for i in range(6)])
        self.assertEqual(got_b, [f"p{i}" for i in range(6)])

    def test_new_session_gets_no_replay_but_earns_its_reply(self):
        self._send("old reply")
        # Fresh tab: cursor starts at the end, no replay.
        self.assertEqual(self.adapter.take_parts(KEY, "tab-new"), [])
        # Registered on POST before delivery, its own reply arrives.
        self.adapter.note_session(KEY, "tab-new")
        self._send("fresh reply")
        self.assertEqual(self.adapter.take_parts(KEY, "tab-new"),
                         ["fresh reply"])

    def test_legacy_no_session_drain_preserved(self):
        self._send("one", "two")
        self.assertEqual(self.adapter.take_parts(KEY), ["one", "two"])
        self.assertEqual(self.adapter.take_parts(KEY), [])
        self._send("three")
        self.assertEqual(self.adapter.pending_parts(KEY), ["three"])
        self.assertEqual(self.adapter.take_parts(KEY), ["three"])

    def test_pending_parts_peeks_without_advancing_or_registering(self):
        self.adapter.note_session(KEY, "tab-a")
        self._send("peek me")
        self.assertEqual(
            self.adapter.pending_parts(KEY, "tab-a"), ["peek me"])
        self.assertEqual(
            self.adapter.pending_parts(KEY, "tab-a"), ["peek me"])
        self.assertEqual(self.adapter.take_parts(KEY, "tab-a"),
                         ["peek me"])
        # Peek for an unknown session registers nothing.
        self.assertEqual(self.adapter.pending_parts(KEY, "ghost"), [])
        self.assertNotIn((KEY, "ghost"), self.adapter._sessions)

    def test_expired_parts_reported_as_dropped(self):
        self.adapter.note_session(KEY, "slow-tab")
        with mock.patch.object(web_mod, "_MAX_PARTS_RETAINED", 3):
            self._send("p1", "p2", "p3", "p4", "p5")
        parts, dropped = self.adapter.drain_parts(KEY, "slow-tab")
        self.assertEqual(parts, ["p3", "p4", "p5"])
        self.assertEqual(dropped, 2)
        # Cursor caught up: nothing dropped twice.
        self.assertEqual(self.adapter.drain_parts(KEY, "slow-tab"),
                         ([], 0))

    def test_session_registry_bounded_and_expires(self):
        with mock.patch.object(web_mod, "_MAX_SESSIONS", 4):
            for i in range(10):
                self.adapter.note_session(KEY, f"tab-{i}")
            self.assertLessEqual(len(self.adapter._sessions), 4)
            self.assertIn((KEY, "tab-9"), self.adapter._sessions)
        # Idle past TTL: registration expires on next touch.
        self.adapter.note_session(KEY, "idle-tab")
        entry = self.adapter._sessions[(KEY, "idle-tab")]
        entry["seen"] -= web_mod._SESSION_TTL_SECONDS + 10
        self.adapter.note_session(KEY, "other-tab")
        self.assertNotIn((KEY, "idle-tab"), self.adapter._sessions)

    def test_typing_shared_and_keeps_session_alive(self):
        self.assertTrue(self.adapter.typing(self.chat, seconds=30))
        self.assertTrue(self.adapter.typing_active(KEY, "tab-a"))
        self.assertTrue(self.adapter.typing_active(KEY, "tab-b"))
        self.assertIn((KEY, "tab-a"), self.adapter._sessions)


class ConsoleHttpSessionTests(unittest.TestCase):
    def _started(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=CONSOLE_SECRET)
        seen = []

        def handler(message):
            seen.append(message)
            adapter.send(message.chat, "reply to " + message.text)
            adapter.send(message.chat, "second part")

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter, seen

    def test_two_http_tabs_both_get_full_reply(self):
        adapter, _seen = self._started()
        base = f"http://127.0.0.1:{adapter.port}"
        hdr = {"X-Console-Token": CONSOLE_SECRET}
        status, _ = _http("POST", base + "/console/message",
                          {"text": "/menu", "session_id": "tab-a"}, hdr)
        self.assertEqual(status, 200)
        # Tab B never sent anything but was open (polls typing first,
        # registering its cursor before the reply) — simulate by
        # registering through a typing poll BEFORE the message in a
        # second round below. Here B opens after: no replay, honest.
        status, payload = _http(
            "GET", base + "/console/parts?session_id=tab-a", None, hdr)
        self.assertEqual(payload["parts"],
                         ["reply to /menu", "second part"])
        self.assertEqual(payload["dropped"], 0)
        status, payload = _http(
            "GET", base + "/console/parts?session_id=tab-b", None, hdr)
        self.assertEqual(payload["parts"], [])
        # Now both tabs are registered; a new message reaches both.
        status, _ = _http("POST", base + "/console/message",
                          {"text": "hi", "session_id": "tab-b"}, hdr)
        self.assertEqual(status, 200)
        for tab in ("tab-a", "tab-b"):
            status, payload = _http(
                "GET", f"{base}/console/parts?session_id={tab}",
                None, hdr)
            self.assertEqual(payload["parts"],
                             ["reply to hi", "second part"], tab)

    def test_invalid_session_on_poll_refused(self):
        adapter, _seen = self._started()
        hdr = {"X-Console-Token": CONSOLE_SECRET}
        status, payload = _http(
            "GET",
            f"http://127.0.0.1:{adapter.port}"
            "/console/parts?session_id=bad%20session!",
            None, hdr)
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "invalid session_id")

    def test_console_page_polls_with_its_tab_session(self):
        adapter, _seen = self._started()
        req = urllib.request.Request(
            f"http://127.0.0.1:{adapter.port}/console")
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = resp.read().decode()
        self.assertIn("/console/parts?session_id=", body)
        self.assertIn("/console/typing?session_id=", body)
        self.assertIn("sessionStorage", body)
        self.assertNotIn(CONSOLE_SECRET, body)
        self.assertNotIn("?token=", body)


class _StubConsole(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *args):
        pass

    def _reply(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        type(self).seen.append(self.path)
        if self.path.startswith("/console/parts"):
            return self._reply(200, {"ok": True, "parts": ["hi"],
                                     "dropped": 0})
        return self._reply(200, {"ok": True, "typing": True})


class BridgeSessionTests(unittest.TestCase):
    def setUp(self):
        _StubConsole.seen = []
        self.stub = ThreadingHTTPServer(("127.0.0.1", 0), _StubConsole)
        threading.Thread(target=self.stub.serve_forever,
                         daemon=True).start()
        self.addCleanup(self.stub.server_close)
        self.addCleanup(self.stub.shutdown)
        self.api = APIServer(
            types.SimpleNamespace(), token=OWNER,
            console_origin=f"http://127.0.0.1:{self.stub.server_address[1]}",
            console_token=CONSOLE_SECRET)

    def test_bridge_forwards_session_id_on_polls(self):
        status, payload = self.api.dispatch(
            "GET", "/console/parts", {}, {"session_id": "tab-a"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(_StubConsole.seen[-1],
                         "/console/parts?session_id=tab-a")
        status, payload = self.api.dispatch(
            "GET", "/console/typing", {}, {"session_id": "tab-b"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(_StubConsole.seen[-1],
                         "/console/typing?session_id=tab-b")
        # No session: legacy path unchanged.
        self.api.dispatch("GET", "/console/parts", {}, {},
                          principal=OWNER_PRINCIPAL)
        self.assertEqual(_StubConsole.seen[-1], "/console/parts")

    def test_bridge_rejects_bad_session_before_upstream(self):
        status, payload = self.api.dispatch(
            "GET", "/console/parts", {}, {"session_id": "bad session!"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (400, "invalid_session_id"))
        self.assertEqual(_StubConsole.seen, [])

    def test_end_to_end_two_tabs_through_bridge(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=CONSOLE_SECRET)

        def handler(message):
            adapter.send(message.chat, "menu part")

        self.assertTrue(adapter.start(handler))
        self.addCleanup(adapter.stop)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        api = APIServer(
            types.SimpleNamespace(), token=OWNER,
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=CONSOLE_SECRET)
        # Both tabs open and polling before either sends.
        for tab in ("tab-a", "tab-b"):
            api.dispatch("GET", "/console/typing", {},
                         {"session_id": tab}, principal=OWNER_PRINCIPAL)
        status, _ = api.dispatch(
            "POST", "/console/message",
            {"text": "/menu", "session_id": "tab-a"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200)
        for tab in ("tab-a", "tab-b"):
            status, payload = api.dispatch(
                "GET", "/console/parts", {}, {"session_id": tab},
                principal=OWNER_PRINCIPAL)
            self.assertEqual(payload.get("parts"), ["menu part"], tab)
            self.assertEqual(payload.get("dropped"), 0, tab)


class UiPerTabSessionTests(unittest.TestCase):
    def test_session_id_is_per_tab_not_shared_localstorage(self):
        self.assertIn("sessionStorage.getItem(CHAT_TAB_KEY)", JS)
        self.assertIn("sessionStorage.setItem(CHAT_TAB_KEY", JS)
        # The shared localStorage record carries transcript only.
        self.assertNotIn("sessionId: chatSessionId,\n      }));", JS)
        self.assertIn("devon.web.chat.v1", JS)

    def test_polls_carry_session_and_surface_dropped(self):
        self.assertIn('"/console/parts" + q', JS)
        self.assertIn('"/console/typing" + q', JS)
        self.assertIn("encodeURIComponent(chatSessionId)", JS)
        self.assertIn("resp.dropped", JS)


if __name__ == "__main__":
    unittest.main()
