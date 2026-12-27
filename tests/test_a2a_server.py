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




class TestSlice2Provisioning(unittest.TestCase):
    def _entry(self, **kw):
        e = {"grant_id": "g1", "issuer": "operator", "holder": "devon",
             "authority": "read_only", "capabilities": ["research"],
             "budget": 10.0, "expires_s": NOW + 3600}
        e.update(kw)
        return e

    def test_grants_from_config_ok_and_task_runs(self):
        from nomorals.api.a2a_server import grants_from_config
        grants = grants_from_config([self._entry()], now_s=NOW)
        reply = _server(executor=lambda t, s, c: "done",
                        grants=grants).handle(_send())
        self.assertEqual(reply["result"]["status"]["state"],
                         "TASK_STATE_COMPLETED")

    def test_grants_from_config_refusals_named(self):
        from nomorals.agents.a2a_peer import PeerError
        from nomorals.api.a2a_server import grants_from_config
        cases = [
            ([self._entry(surprise=1)], "unknown key"),
            ([self._entry(authority="owner")], "owner"),
            ([{k: v for k, v in self._entry().items()
               if k != "holder"}], "holder"),
            ([self._entry(), self._entry()], "duplicate"),
            ([self._entry(expires_s=NOW - 1)], "grant_expired"),
            ("nope", "list of tables"),
        ]
        for entries, needle in cases:
            with self.assertRaises(PeerError) as cm:
                grants_from_config(entries, now_s=NOW)
            self.assertIn(needle, str(cm.exception), entries)

    def test_peer_principal_caps_attenuated(self):
        from nomorals.api.a2a_server import peer_principal
        actor, caps = peer_principal(_grants())
        self.assertEqual(actor, "a2a-peer:operator")
        self.assertEqual(caps, ("model.call",))
        write = (Grant(
            grant_id="g1", issuer="operator", holder="devon",
            authority=Authority.WORKSPACE_WRITE,
            capabilities=frozenset({"research"}), budget=10.0,
            expires_s=NOW + 3600),)
        _, caps2 = peer_principal(write)
        self.assertIn("fs.read", caps2)
        for banned in ("fs.write", "exec.shell", "social.post",
                       "net.out", "db.write", "mem.write"):
            self.assertNotIn(banned, caps2)
        self.assertEqual(peer_principal(()),
                         ("a2a-peer:unprovisioned", ()))

    def test_brain_executor_capped_actor_and_caps(self):
        from types import SimpleNamespace
        from nomorals.api.a2a_server import make_brain_executor
        seen = {}

        def fake_run(prompt, **kw):
            seen.update(kw, prompt=prompt)
            return SimpleNamespace(success=True, asked_user=False,
                                   response="peer answer")

        ctx = SimpleNamespace(llm=object(), tools=object())
        ex = make_brain_executor(ctx, _grants(),
                                 run_agentic_fn=fake_run)
        self.assertEqual(ex("hi", "research", "ctx1"), "peer answer")
        self.assertEqual(seen["actor"], "a2a-peer:operator")
        self.assertTrue(seen["capabilities"].grants("model.call"))
        self.assertFalse(seen["capabilities"].grants("fs.write"))
        self.assertIn("skill=research", seen["prompt"])

    def test_brain_executor_missing_llm_named_not_leaked(self):
        from types import SimpleNamespace
        from nomorals.api.a2a_server import make_brain_executor
        ex = make_brain_executor(SimpleNamespace(), _grants())
        reply = _server(executor=ex, grants=_grants()).handle(_send())
        task = reply["result"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_FAILED")
        self.assertIn("executor_unavailable",
                      task["status"]["message"]["parts"][0]["text"])

    def test_brain_executor_asked_user_refused(self):
        from types import SimpleNamespace
        from nomorals.api.a2a_server import make_brain_executor
        ctx = SimpleNamespace(llm=object(), tools=object())
        ex = make_brain_executor(
            ctx, _grants(),
            run_agentic_fn=lambda p, **kw: SimpleNamespace(
                success=True, asked_user=True, response="?",
                question="secret question"))
        reply = _server(executor=ex, grants=_grants()).handle(_send())
        text = reply["result"]["status"]["message"]["parts"][0]["text"]
        self.assertIn("brain_turn_refused", text)
        self.assertNotIn("secret question", text)

    def test_config_executor_and_grants_validated(self):
        from nomorals.core.config import A2ASettings
        ok = A2ASettings(server_executor="brain",
                         server_grants=[self._entry()])
        self.assertEqual(ok.server_executor, "brain")
        self.assertEqual(A2ASettings().server_executor, "")
        self.assertEqual(A2ASettings().server_grants, [])
        for kw in ({"server_executor": "shell"},
                   {"server_grants": "x"},
                   {"server_grants": [1]}):
            with self.assertRaises(Exception, msg=str(kw)):
                A2ASettings(**kw)


if __name__ == "__main__":
    unittest.main()
