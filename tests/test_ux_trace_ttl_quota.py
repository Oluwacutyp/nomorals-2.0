"""Structured trace provenance + pending TTL/quota (live=False).

Producer: only a real septorch tool return captured structured at
_invoke time may become a card — observation strings (prefixed,
trace-truncated to 500 chars) and model text never parse into one.
Pending buttons expire (activation refused, marked inactive) and
per-actor/global pending quotas refuse whole plans.
"""
import json
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Stub tool_loop's host deps (labelled partial tree).
for _name, _attrs in {
        "nomorals.core.jobs": {"shared_registry": lambda: None},
        "nomorals.core.limits": {
            "register_cap": lambda *a, **k: a[1]},
        "nomorals.agents.partner.failures": {
            "record_failure": lambda *a, **k: None}}.items():
    _mod = types.ModuleType(_name)
    for _k, _v in _attrs.items():
        setattr(_mod, _k, _v)
    sys.modules.setdefault(_name, _mod)

from nomorals.agents.partner.tool_loop import (  # noqa: E402
    ToolCall, ToolCallingLoop, ToolLoopTrace)
from nomorals.tools.septorch import (  # noqa: E402
    septorch, septorch_query, ux_activation, ux_card)


class FakeRegistry:
    context = None

    def __init__(self, value):
        self.value = value

    def get(self, name):
        return SimpleNamespace(metadata={})

    def names(self):
        return ["septorch", "echo"]

    def call(self, name, actor=None, **kw):
        return SimpleNamespace(ok=True, value=self.value)


def loop_with(value):
    return ToolCallingLoop(llm=None, registry=FakeRegistry(value))


CARD = {"ok": True, "action": "shop", "real_money": False,
        "ux": {"lines": ["x" * 900], "buttons": []}}


class T(unittest.TestCase):
    def setUp(self):
        self.store = str(Path(tempfile.mkdtemp()) / "s.json")
        septorch("join", player="whatsapp:234800",
                 store_path=self.store)

    def _plan(self):
        out = septorch_query(
            "shop", player="whatsapp:234800",
            actor="whatsapp:234800", surface="whatsapp",
            scope="dm", store_path=self.store)
        env = ux_card(out, surface="whatsapp",
                      actor="whatsapp:234800", scope="dm")
        return septorch(
            "ux_plan", player="whatsapp:234800",
            actor="whatsapp:234800", query=json.dumps(env),
            surface="whatsapp", scope="dm",
            store_path=self.store, chat_key="whatsapp:234800")

    def _age_pending(self, seconds):
        state = json.loads(Path(self.store).read_text())
        for e in state["ux_buttons"].values():
            if e.get("state") == "pending":
                e["registered_at"] = int(time.time()) - seconds
        Path(self.store).write_text(json.dumps(state))

    def test_structured_capture_septorch_only(self):
        sink = {"sealed": False, "entries": [], "stamp": {}}
        obs = loop_with(CARD)._invoke(
            ToolCall("septorch", {}), actor="owner",
            _structured_sink=sink)
        self.assertTrue(obs.startswith("[tool ok]"))
        self.assertEqual(len(sink["entries"]), 1)
        self.assertEqual(sink["entries"][0]["tool"], "septorch")
        self.assertEqual(sink["entries"][0]["value"]["action"], "shop")
        # Same shape from any other tool: never captured.
        sink2 = {"sealed": False, "entries": [], "stamp": {}}
        loop_with(CARD)._invoke(
            ToolCall("echo", {}), actor="owner",
            _structured_sink=sink2)
        self.assertEqual(sink2["entries"], [])
        # No ux envelope / real_money not False: never captured.
        for bad in ({"ok": True, "action": "shop",
                     "real_money": False},
                    {"ok": True, "action": "shop",
                     "ux": {"lines": ["x"]},
                     "real_money": True},
                    {"ok": True, "action": "ux_plan",
                     "ux": {"lines": ["x"], "buttons": []},
                     "real_money": False},
                    {"ok": False, "action": "shop",
                     "ux": {"lines": ["x"], "buttons": []},
                     "real_money": False}):
            sink3 = {"sealed": False, "entries": [], "stamp": {}}
            loop_with(bad)._invoke(
                ToolCall("septorch", {}), actor="owner",
                _structured_sink=sink3)
            self.assertEqual(sink3["entries"], [])
        self.assertEqual(
            ToolLoopTrace(1, "").structured_results, [])

    def test_brain_reads_structured_not_strings(self):
        brain = (Path(__file__).resolve().parents[1]
                 / "nomorals/agents/partner/brain.py").read_text()
        self.assertIn("structured_results", brain)
        self.assertNotIn(
            'message.meta["ux_producer_result"] = _parsed', brain)

    def test_pending_ttl_activation_refused(self):
        plan = self._plan()
        self.assertTrue(plan["ok"], plan)
        self._age_pending(10_000)
        out = ux_activation(
            "whatsapp:234800", "whatsapp:234800",
            query=json.dumps({
                "token": plan["activation_token"],
                "button_ids": plan["shown_button_ids"]}),
            store_path=self.store,
            chat_key="whatsapp:234800", activate=True)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["flipped"], [])
        state = json.loads(Path(self.store).read_text())
        states = {e.get("state")
                  for e in state["ux_buttons"].values()}
        self.assertNotIn("pending", states)
        self.assertNotIn("active", states)

    def test_pending_quota_refuses_whole_plan(self):
        # Fill the actor's pending quota with aged-but-live rows
        # via repeated plans is slow; seed registry directly
        # with pending entries bound to the actor, then plan.
        state = json.loads(Path(self.store).read_text())
        now = int(time.time())
        state["ux_buttons"] = {
            f"uxb_seed{i:012d}": {
                "payload": {"actor": "whatsapp:234800"},
                "state": "pending", "registered_at": now,
                "expires_at": now + 120, "host_chat": ""}
            for i in range(16)}
        Path(self.store).write_text(json.dumps(state))
        plan = self._plan()
        self.assertFalse(plan["ok"], plan)
        self.assertIn("quota", json.dumps(plan).lower())

    def test_expired_pending_frees_quota(self):
        state = json.loads(Path(self.store).read_text())
        now = int(time.time())
        state["ux_buttons"] = {
            f"uxb_seed{i:012d}": {
                "payload": {"actor": "whatsapp:234800"},
                "state": "pending",
                "registered_at": now - 10_000,
                "expires_at": now + 120, "host_chat": ""}
            for i in range(16)}
        Path(self.store).write_text(json.dumps(state))
        plan = self._plan()
        self.assertTrue(plan["ok"], plan)


if __name__ == "__main__":
    unittest.main()
