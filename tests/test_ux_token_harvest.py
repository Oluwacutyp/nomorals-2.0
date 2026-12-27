"""activation_token host-only + parked harvest scope (live=False)."""
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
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
    ToolCallingLoop)
from nomorals.tools.septorch import (  # noqa: E402
    septorch, septorch_query, ux_activation, ux_card,
    ux_host_plan)


class T(unittest.TestCase):
    def setUp(self):
        self.store = str(Path(tempfile.mkdtemp()) / "s.json")
        septorch("join", player="whatsapp:234800",
                 store_path=self.store)
        out = septorch_query(
            "shop", player="whatsapp:234800",
            actor="whatsapp:234800", surface="whatsapp",
            scope="dm", store_path=self.store)
        self.env = ux_card(out, surface="whatsapp",
                           actor="whatsapp:234800", scope="dm")

    def _tool_plan(self):
        return septorch(
            "ux_plan", player="whatsapp:234800",
            actor="whatsapp:234800",
            query=json.dumps(self.env), surface="whatsapp",
            scope="dm", store_path=self.store,
            chat_key="whatsapp:234800")

    def _host_plan(self):
        return ux_host_plan(
            "whatsapp:234800", "whatsapp:234800",
            json.dumps(self.env), "whatsapp", "dm",
            self.store, chat_key="whatsapp:234800")

    def test_tool_door_never_sees_token(self):
        plan = self._tool_plan()
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["activation_token"], "")
        self.assertTrue(plan["activation_token_host_only"])
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["buttons_registered"], 0)
        self.assertEqual(plan["button_ids"], [])
        state = json.loads(Path(self.store).read_text())
        self.assertFalse(state.get("ux_buttons"))
        # query door too (model surface)
        q = septorch_query(
            "ux_plan", player="whatsapp:234800",
            actor="whatsapp:234800",
            query=json.dumps(self.env), surface="whatsapp",
            scope="dm", store_path=self.store)
        self.assertEqual(q.get("activation_token"), "")

    def test_host_door_token_activates(self):
        plan = self._host_plan()
        self.assertTrue(plan["ok"], plan)
        self.assertTrue(plan["activation_token"])
        self.assertFalse(plan["activation_token_host_only"])
        out = ux_activation(
            "whatsapp:234800", "whatsapp:234800",
            query=json.dumps({
                "token": plan["activation_token"],
                "button_ids": plan["shown_button_ids"]}),
            store_path=self.store,
            chat_key="whatsapp:234800", activate=True)
        self.assertTrue(out["ok"], out)

    def test_tool_replan_cannot_rotate_host_token(self):
        host = self._host_plan()
        tool = self._tool_plan()
        self.assertTrue(tool["ok"], tool)
        out = ux_activation(
            "whatsapp:234800", "whatsapp:234800",
            query=json.dumps({
                "token": host["activation_token"],
                "button_ids": host["shown_button_ids"]}),
            store_path=self.store,
            chat_key="whatsapp:234800", activate=True)
        self.assertTrue(out["ok"], out)

    def test_harvest_scope_labels(self):
        loop = ToolCallingLoop(llm=None, registry=None)
        a = loop._job_labels("owner", {
            "platform": "whatsapp", "chat_key": "chat-a",
            "sender_id": "234800@s.whatsapp.net"})
        b = loop._job_labels("owner", {
            "platform": "whatsapp", "chat_key": "chat-b",
            "sender_id": "234800"})
        c = loop._job_labels("outsider", {
            "platform": "whatsapp", "chat_key": "chat-a",
            "sender_id": "999"})
        a2 = loop._job_labels("outsider", {
            "platform": "whatsapp", "chat_key": "chat-a",
            "sender_id": "234800:5@s.whatsapp.net"})
        self.assertNotEqual(a["chat_scope"], b["chat_scope"])
        self.assertNotEqual(a["sender_scope"],
                            c["sender_scope"])
        # normalization + actor flip: same scope
        self.assertEqual(a, {**a2, "run_id": a["run_id"]})
        blob = json.dumps([a, b, c])
        self.assertNotIn("chat-a", blob)
        self.assertNotIn("234800", blob)
        # fail closed: partial / shared / ctx-less unscoped
        for ctx in ({"chat_key": "chat-a"},
                    {"sender_id": "234800"},
                    {"chat_key": "chat-a",
                     "sender_id": "1087968824"},
                    None, {}):
            lab = loop._job_labels("owner", ctx)
            self.assertEqual(lab["chat_scope"], "unscoped",
                             ctx)

    def test_harvest_behavioral_cross_chat(self):
        loop = ToolCallingLoop(llm=None, registry=None)
        ctx_a = {"platform": "whatsapp",
                 "chat_key": "chat-a", "sender_id": "111"}
        ctx_b = {"platform": "whatsapp",
                 "chat_key": "chat-b", "sender_id": "111"}
        ctx_c = {"platform": "whatsapp",
                 "chat_key": "chat-a", "sender_id": "222"}
        jobs = []
        for i, ctx in enumerate((ctx_a, ctx_b, ctx_c)):
            jobs.append(SimpleNamespace(
                id=str(i), labels=loop._job_labels(
                    "owner", ctx), collected=False))
        jobs.append(SimpleNamespace(
            id="legacy", labels={"owner": "loop"},
            collected=False))

        class FakeJobs:
            def collect_ready(self, labels=None):
                out = []
                for j in jobs:
                    if j.collected:
                        continue
                    if labels and any(
                            j.labels.get(k) != v
                            for k, v in labels.items()):
                        continue
                    j.collected = True
                    out.append(j)
                return out
        loop._jobs = FakeJobs()
        got = loop._harvest_ready("owner", ctx_a)
        self.assertEqual([j.id for j in got], ["0"])
        # unscoped harvests nothing, consumes nothing
        self.assertEqual(loop._harvest_ready("owner", None),
                         [])
        self.assertFalse(jobs[1].collected)
        got_b = loop._harvest_ready("outsider", ctx_b)
        self.assertEqual([j.id for j in got_b], ["1"])
        self.assertFalse(jobs[3].collected)

    def test_harvest_filters_cross_chat(self):
        # Source-level pin: harvest collects with scope labels,
        # never owner-only (registry is process-wide).
        src = (Path(__file__).resolve().parents[1]
               / "nomorals/agents/partner/tool_loop.py"
               ).read_text()
        self.assertNotIn(
            'collect_ready(labels={"owner": "loop"})', src)
        self.assertIn("_harvest_ready(actor, loop_ctx)", src)
        host = (Path(__file__).resolve().parents[1]
                / "nomorals/social/chat/ux_host.py").read_text()
        self.assertIn("ux_host_plan(", host)
        self.assertNotIn('septorch("ux_plan"', host)


if __name__ == "__main__":
    unittest.main()
