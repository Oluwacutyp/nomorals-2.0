"""API bad input is 400, not a bare 500 (server UX coherence).

Broken: handlers parse body/query fields unguarded
(``float(body["temperature"])``, ``int(body["max_steps"])``…),
so garbage input crashed ValueError/TypeError and dispatch
answered 500 {"error": "ValueError"} — indistinguishable from
a server bug and naming nothing the client can fix.

Fixed generically at dispatch: input-shape errors answer
400 {"kind": "bad_input", "error": <field message>}; genuine
internal errors keep the honest 500.
"""

from __future__ import annotations

import tempfile
import unittest
from types import SimpleNamespace
from typing import Any

from nomorals.api.server import APIServer, Principal
from nomorals.core.policy import CapabilitySet
from nomorals.storage.db import Database
from nomorals.tools.registry import ToolRegistry


def _server() -> APIServer:
    tmp = tempfile.mkdtemp()
    context = SimpleNamespace(
        db=Database(":memory:"),
        settings=SimpleNamespace(
            api=SimpleNamespace(token="", max_body_mb=0),
            backup_dir=tmp, workspace_dir=tmp),
        tools=ToolRegistry(), bus=None,
        memory=SimpleNamespace(remember=lambda *a, **k: "id1"))
    return APIServer(context, token="t", principals={})


OWNER = Principal("owner", CapabilitySet.all())


class ApiBadInputTests(unittest.TestCase):
    def setUp(self) -> None:
        self.srv = _server()

    def dispatch(self, path: str, body: dict[str, Any]):
        return self.srv.dispatch(
            "POST", path, body, {}, principal=OWNER)

    def test_chat_garbage_temperature_is_400(self) -> None:
        status, payload = self.dispatch("/chat", {
            "messages": [{"role": "user", "content": "hi"}],
            "temperature": "hot"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["kind"], "bad_input")
        self.assertIn("hot", payload["error"])

    def test_chat_garbage_max_tokens_is_400(self) -> None:
        status, payload = self.dispatch("/chat", {
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": "lots"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["kind"], "bad_input")

    def test_agents_run_garbage_max_steps_is_400(self) -> None:
        status, payload = self.dispatch("/agents/run", {
            "goal": "x", "max_steps": "few"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["kind"], "bad_input")

    def test_memory_remember_garbage_importance_is_400(self) -> None:
        status, payload = self.dispatch("/memory/remember", {
            "content": "x", "importance": "very"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["kind"], "bad_input")

    def test_internal_error_still_500(self) -> None:
        @self.srv.route("POST", "/test-boom")
        def boom(body, query):
            raise RuntimeError("genuine bug")

        status, payload = self.dispatch("/test-boom", {})
        self.assertEqual(status, 500)
        self.assertEqual(payload["error"], "RuntimeError")

    def test_unknown_route_still_404(self) -> None:
        status, _payload = self.dispatch("/no-such-route", {})
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
