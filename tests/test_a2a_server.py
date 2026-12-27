"""A2A spec server: card, JSON-RPC verbs, gate, garbage refusals."""

from __future__ import annotations

import unittest

from nomorals.agents.a2a_peer import Grant
from nomorals.agents.agent_directory import (
    AgentDescriptor, AgentKind, Authority, Presence)
from nomorals.api.a2a_server import A2AServer, register_a2a

NOW = 1_000_000.0
ENDPOINT = "https://devon.example/a2a"


def _descriptor():
    return AgentDescriptor(
        agent_id="devon", kind=AgentKind.INTERNAL,
        capabilities=frozenset({"research"}),
        transports=frozenset({"a2a_jsonrpc"}),
        authority=Authority.OWNER, presence=Presence.READY,
        source="test")


def _grants():
    return (Grant(
        grant_id="g1", issuer="operator", holder="devon",
        authority=Authority.READ_ONLY,
        capabilities=frozenset({"research"}), scope=frozenset(),
        budget=10.0, expires_s=NOW + 3600),)


def _server(**kw):
    kw.setdefault("endpoint_url", ENDPOINT)
    kw.setdefault("descriptor", _descriptor())
    kw.setdefault("clock", lambda: NOW)
    return A2AServer(**kw)


def _send(skill="research", text="hello peer", method="SendMessage"):
    meta = {} if skill is None else {"skill": skill}
    return {"jsonrpc": "2.0", "id": 1, "method": method,
            "params": {"message": {
                "messageId": "m1", "role": "ROLE_USER",
                "parts": [{"text": text}], "contextId": "ctx1"},
                "metadata": meta}}


class TestCard(unittest.TestCase):
    def test_card_shape_and_ceiling_clamped(self):
        card = _server().card()
        self.assertEqual(card["supportedInterfaces"][0]["url"], ENDPOINT)
        self.assertEqual(
            card["supportedInterfaces"][0]["protocolBinding"], "JSONRPC")
        self.assertFalse(card["capabilities"]["streaming"])
        self.assertEqual([s["id"] for s in card["skills"]], ["research"])
        # owner descriptor authority never offered to a peer
        self.assertNotEqual(
            card["x-nomorals"]["authority_ceiling"], "owner")
        self.assertIn("bearer", card["securitySchemes"])

    def test_bad_endpoint_refused_at_mount(self):
        with self.assertRaises(Exception):
            _server(endpoint_url="not-a-url")


class TestSendGate(unittest.TestCase):
    def test_no_executor_rejected_named(self):
        reply = _server(grants=_grants()).handle(_send())
        task = reply["result"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_REJECTED")
        self.assertIn("executor_not_configured",
                      task["status"]["message"]["parts"][0]["text"])

    def test_no_grants_rejected_named(self):
        reply = _server(executor=lambda t, s, c: "ok").handle(_send())
        self.assertIn("no_grants_configured",
                      reply["result"]["status"]["message"]
                      ["parts"][0]["text"])

    def test_granted_task_completes_with_artifact(self):
        reply = _server(executor=lambda t, s, c: f"did {s}: {t}",
                        grants=_grants()).handle(_send())
        task = reply["result"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertEqual(task["artifacts"][0]["parts"][0]["text"],
                         "did research: hello peer")
        self.assertEqual(task["contextId"], "ctx1")

    def test_undeclared_skill_gate_refused(self):
        reply = _server(executor=lambda t, s, c: "ok",
                        grants=_grants()).handle(_send(skill="trade"))
        text = reply["result"]["status"]["message"]["parts"][0]["text"]
        self.assertIn("gate_refused", text)
        self.assertIn("capability_not_declared:trade", text)

    def test_expired_grant_gate_refused(self):
        grants = (Grant(
            grant_id="g1", issuer="operator", holder="devon",
            authority=Authority.READ_ONLY,
            capabilities=frozenset({"research"}),
            budget=10.0, expires_s=NOW - 1),)
        reply = _server(executor=lambda t, s, c: "ok",
                        grants=grants).handle(_send())
        self.assertIn("grant_expired",
                      reply["result"]["status"]["message"]
                      ["parts"][0]["text"])

    def test_executor_failure_named_not_leaked(self):
        def boom(t, s, c):
            raise RuntimeError("secret detail")
        reply = _server(executor=boom, grants=_grants()).handle(_send())
        task = reply["result"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_FAILED")
        text = task["status"]["message"]["parts"][0]["text"]
        self.assertIn("executor_failed: RuntimeError", text)
        self.assertNotIn("secret detail", text)

    def test_legacy_method_and_part(self):
        body = _send(method="message/send")
        body["params"]["message"]["parts"] = [
            {"kind": "text", "text": "legacy hi"}]
        reply = _server(executor=lambda t, s, c: t,
                        grants=_grants()).handle(body)
        self.assertEqual(reply["result"]["status"]["state"],
                         "TASK_STATE_COMPLETED")


class TestVerbsAndGarbage(unittest.TestCase):
    def setUp(self):
        self.server = _server(executor=lambda t, s, c: "ok",
                              grants=_grants())
        self.task = self.server.handle(_send())["result"]

    def test_get_list_cancel_terminal(self):
        got = self.server.handle(
            {"jsonrpc": "2.0", "id": 2, "method": "GetTask",
             "params": {"id": self.task["id"]}})
        self.assertEqual(got["result"]["id"], self.task["id"])
        listed = self.server.handle(
            {"jsonrpc": "2.0", "id": 3, "method": "ListTasks",
             "params": {"contextId": "ctx1"}})
        self.assertEqual(listed["result"]["totalSize"], 1)
        cancel = self.server.handle(
            {"jsonrpc": "2.0", "id": 4, "method": "CancelTask",
             "params": {"id": self.task["id"]}})
        self.assertEqual(cancel["error"]["code"], -32002)

    def test_unknown_task_and_method_and_stream(self):
        for method, params, code in [
                ("GetTask", {"id": "nope"}, -32001),
                ("FlyToMoon", {}, -32601),
                ("SendStreamingMessage", {}, -32601)]:
            reply = self.server.handle(
                {"jsonrpc": "2.0", "id": 9, "method": method,
                 "params": params})
            self.assertEqual(reply["error"]["code"], code, method)

    def test_garbage_named_by_field(self):
        cases = [
            ({"jsonrpc": "1.0", "id": 1, "method": "GetTask",
              "params": {}}, "jsonrpc"),
            ({"jsonrpc": "2.0", "id": 1, "method": "SendMessage",
              "params": {"message": {"parts": []}}}, "parts"),
            ({"jsonrpc": "2.0", "id": 1, "method": "SendMessage",
              "params": {"message": {"parts": [{"data": {}}]}}},
             "unsupported_part"),
            ({"jsonrpc": "2.0", "id": 1, "method": "ListTasks",
              "params": {"pageSize": "lots"}}, "pageSize"),
        ]
        for body, needle in cases:
            reply = self.server.handle(body)
            self.assertIn(needle, reply["error"]["message"], body)

    def test_batch(self):
        replies = self.server.handle([
            {"jsonrpc": "2.0", "id": 1, "method": "ListTasks",
             "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "Nope", "params": {}}])
        self.assertEqual(len(replies), 2)
        self.assertIn("result", replies[0])
        self.assertIn("error", replies[1])


class TestRegister(unittest.TestCase):
    def test_routes_mounted_non_public(self):
        routes = {}
        public = set()

        class FakeAPI:
            _batch_routes = set()

            def route(self, method, path, description="", public=False):
                def deco(fn):
                    routes[(method, path)] = fn
                    if public:
                        public.add((method, path))
                    return fn
                return deco

        register_a2a(FakeAPI(), _server())
        self.assertIn(("GET", "/.well-known/agent-card.json"), routes)
        self.assertIn(("GET", "/.well-known/agent.json"), routes)
        self.assertIn(("POST", "/a2a"), routes)
        self.assertEqual(public, set())
        card = routes[("GET", "/.well-known/agent-card.json")]({}, {})
        self.assertEqual(card["name"], "Devon")


if __name__ == "__main__":
    unittest.main()
