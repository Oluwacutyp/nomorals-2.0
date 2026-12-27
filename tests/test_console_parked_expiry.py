"""Console parked identity + legacy expiry (live=False)."""
import importlib.util
import json
import sys
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for _name, _attrs in {
        "nomorals.core.jobs": {"shared_registry": lambda: None,
                              "terminal_job_ttl_s":
                              lambda: 1800.0},
        "nomorals.core.limits": {
            "register_cap": lambda *a, **k: a[1],
            "clip_display": lambda s, n: str(s)[:n],
            "env_float": lambda k, d: d,
            "env_limit": lambda k, d: d},
        "nomorals.agents.partner.failures": {
            "record_failure": lambda *a, **k: None}}.items():
    _mod = types.ModuleType(_name)
    for _k, _v in _attrs.items():
        setattr(_mod, _k, _v)
    sys.modules.setdefault(_name, _mod)

from nomorals.agents.partner import tool_loop as tl  # noqa: E402
from nomorals.agents.partner.tool_loop import (  # noqa: E402
    ToolCallingLoop)

# Real JobRegistry loaded by path (other suites stub the
# module; expiry semantics must be the registry's own).
_spec = importlib.util.spec_from_file_location(
    "jobs_real", ROOT / "nomorals/core/jobs.py")
_jobs_mod = importlib.util.module_from_spec(_spec)
_jobs_mod.__package__ = "nomorals.core"
sys.modules["jobs_real"] = _jobs_mod
_spec.loader.exec_module(_jobs_mod)


def _job(reg, jid, labels, *, status="done", age=7200.0,
         result="SECRET-RESULT"):
    job = _jobs_mod.Job(id=jid, tool="slow_tool",
                        labels=dict(labels), status=status,
                        result=result,
                        started_at=time.time() - age - 10,
                        ended_at=(time.time() - age
                                  if status != "running"
                                  else None),
                        last_heartbeat_at=time.time())
    reg._jobs[jid] = job
    return job


CONSOLE = {"platform": "local", "chat_key": "local:console",
           "chat_kind": "dm", "sender_id": "",
           "owner_identity": True}


class T(unittest.TestCase):
    def setUp(self):
        self.loop = ToolCallingLoop(llm=None, registry=None)
        self.reg = _jobs_mod.JobRegistry()
        self.loop._jobs = self.reg
        with tl._EXPIRED_NOTICES_LOCK:
            tl._EXPIRED_NOTICES.clear()

    def test_console_spellings_one_operator_scope(self):
        base = self.loop._job_labels("owner", CONSOLE)
        self.assertNotEqual(base["chat_scope"], "unscoped")
        for ctx in (
                {"platform": "console", "chat_key": "",
                 "sender_id": "console",
                 "owner_identity": True},
                {"platform": "local", "chat_key": "console",
                 "sender_id": "owner", "chat_kind": "",
                 "owner_identity": True},
                {"platform": "console",
                 "chat_key": "console:console",
                 "sender_id": "local",
                 "owner_identity": True}):
            lab = self.loop._job_labels("outsider", ctx)
            self.assertEqual(
                {k: v for k, v in lab.items()
                 if k != "run_id"},
                {k: v for k, v in base.items()
                 if k != "run_id"}, ctx)
        blob = json.dumps(base)
        self.assertNotIn("console", blob)
        self.assertNotIn("operator", blob)
        # distinct local chats stay distinct
        other = self.loop._job_labels("owner", {
            **CONSOLE, "chat_key": "local:desk2"})
        self.assertNotEqual(other["chat_scope"],
                            base["chat_scope"])
        self.assertEqual(other["sender_scope"],
                         base["sender_scope"])

    def test_console_scope_fail_closed(self):
        # no host owner assertion -> no operator scope
        for ctx in (
                {"platform": "local", "chat_key": "console",
                 "sender_id": ""},
                {"platform": "local", "chat_key": "console",
                 "sender_id": "",
                 "owner_identity": "true"},
                {"platform": "local", "chat_key": "console",
                 "sender_id": "console",
                 "owner_identity": 1},
                # group/channel kind never operator seat
                {**CONSOLE, "chat_kind": "group",
                 "sender_id": "999"},
                {**CONSOLE, "chat_kind": "channel"}):
            lab = self.loop._job_labels("owner", ctx)
            self.assertEqual(lab["chat_scope"], "unscoped",
                             ctx)
        for ctx in (
                {**CONSOLE, "chat_kind": "broadcast"},
                {**CONSOLE, "chat_kind": "None"},
                {**CONSOLE, "sender_id": "1087968824"},
                {**CONSOLE, "private_audience": False}):
            lab = self.loop._job_labels("owner", ctx)
            self.assertEqual(lab["chat_scope"], "unscoped",
                             ctx)
        # real sender on local seat: normal scope, not
        # canonical operator scope
        real = self.loop._job_labels("owner", {
            **CONSOLE, "sender_id": "999-stranger"})
        self.assertNotEqual(real["chat_scope"], "unscoped")
        self.assertNotEqual(
            real["sender_scope"],
            self.loop._job_labels(
                "owner", CONSOLE)["sender_scope"])
        # owner on whatsapp: normal scope, never console's
        wa = self.loop._job_labels("owner", {
            "platform": "whatsapp", "chat_key": "chat-a",
            "sender_id": "111", "owner_identity": True})
        con = self.loop._job_labels("owner", CONSOLE)
        self.assertNotEqual(wa["chat_scope"],
                            con["chat_scope"])
        self.assertNotEqual(wa["sender_scope"],
                            con["sender_scope"])

    def test_console_harvest_behavioral(self):
        _job(self.reg, "con1",
             self.loop._job_labels("owner", CONSOLE),
             age=60)
        # whatsapp owner + non-owner local harvest nothing
        self.assertEqual(self.loop._harvest_ready("owner", {
            "platform": "whatsapp", "chat_key": "chat-a",
            "sender_id": "111",
            "owner_identity": True}), [])
        self.assertEqual(self.loop._harvest_ready("owner", {
            "platform": "local", "chat_key": "console",
            "sender_id": ""}), [])
        got = self.loop._harvest_ready("owner", {
            "platform": "console", "chat_key": "",
            "sender_id": "owner", "owner_identity": True})
        self.assertEqual([j.id for j in got], ["con1"])
        self.assertEqual(got[0].result, "SECRET-RESULT")
        # exactly once
        self.assertEqual(
            self.loop._harvest_ready("owner", CONSOLE), [])

    def test_legacy_expiry_and_console_notice(self):
        _job(self.reg, "legacy1", {"owner": "loop"})
        _job(self.reg, "unscoped1", {
            "owner": "loop", "chat_scope": "unscoped",
            "sender_scope": "unscoped",
            "actor_scope": "unscoped"})
        _job(self.reg, "dead1", {"owner": "loop"},
             status="presumed-dead")
        scoped = self.loop._job_labels("owner", {
            "platform": "whatsapp", "chat_key": "chat-a",
            "sender_id": "111"})
        _job(self.reg, "scoped1", scoped)
        _job(self.reg, "young1", {"owner": "loop"}, age=60)
        _job(self.reg, "running1", {"owner": "loop"},
             status="running")
        _job(self.reg, "other1", {"owner": "devon"})
        dead_open = _job(self.reg, "deadopen",
                         {"owner": "loop"},
                         status="presumed-dead")
        dead_open.ended_at = None
        collected = _job(self.reg, "collected1",
                         {"owner": "loop"})
        collected.collected = True
        # a whatsapp turn drives expiry, sees no notice
        got = self.loop._harvest_ready("owner", {
            "platform": "whatsapp", "chat_key": "chat-a",
            "sender_id": "111"})
        self.assertEqual([j.id for j in got], ["scoped1"])
        remaining = {s["id"] for s in self.reg.list()}
        self.assertEqual(
            remaining,
            {"young1", "running1", "other1", "scoped1",
             "deadopen", "collected1"})
        # a distinct local chat cannot drain notices
        desk = self.loop._harvest_ready("owner", {
            **CONSOLE, "chat_key": "local:desk2"})
        self.assertEqual(desk, [])
        # console surfaces metadata notices exactly once
        got = self.loop._harvest_ready("owner", CONSOLE)
        self.assertEqual(
            sorted(j.id for j in got),
            ["dead1", "legacy1", "unscoped1"])
        blob = json.dumps([vars(j) for j in got],
                          default=str)
        self.assertNotIn("SECRET-RESULT", blob)
        dead = [j for j in got if j.id == "dead1"][0]
        self.assertIn("Outcome UNKNOWN", dead.error)
        self.assertIn("expired unharvested",
                      self.loop._harvest_message(got[0]))
        self.assertEqual(
            self.loop._harvest_ready("owner", CONSOLE), [])

    def test_expiry_ttl_zero_and_fake_registry(self):
        _job(self.reg, "legacy1", {"owner": "loop"})
        orig = ToolCallingLoop._legacy_ttl_s
        ToolCallingLoop._legacy_ttl_s = staticmethod(
            lambda: 0.0)
        try:
            self.assertEqual(
                self.loop._expire_legacy_parked(), [])
        finally:
            ToolCallingLoop._legacy_ttl_s = staticmethod(orig)
        self.assertIn("legacy1",
                      {s["id"] for s in self.reg.list()})
        # registry without expire_terminal: honest no-op
        self.loop._jobs = SimpleNamespace(
            collect_ready=lambda labels=None: [])
        self.assertEqual(self.loop._expire_legacy_parked(),
                         [])
        # expire_terminal itself: running/young untouched
        dropped = self.reg.expire_terminal(
            ttl_s=1800.0,
            predicate=lambda s: s["labels"].get(
                "owner") == "loop")
        self.assertEqual([d["id"] for d in dropped],
                         ["legacy1"])
        self.assertNotIn("result", dropped[0])
        self.assertNotIn("args", dropped[0])
        self.assertNotIn("error", dropped[0])
        self.assertNotIn("labels", dropped[0])
        # NaN/inf ttl expires nothing
        _job(self.reg, "legacy2", {"owner": "loop"}, age=60)
        for bad in (float("nan"), float("inf")):
            self.assertEqual(
                self.reg.expire_terminal(ttl_s=bad), [])
        self.assertIn("legacy2",
                      {s["id"] for s in self.reg.list()})

    def test_source_pins(self):
        src = (ROOT / "nomorals/agents/partner/tool_loop.py"
               ).read_text()
        self.assertIn("self._expire_legacy_parked()", src)
        self.assertIn("_is_console_seat(loop_ctx)", src)
        self.assertIn('ctx.get("owner_identity") is True',
                      src)
        jobs = (ROOT / "nomorals/core/jobs.py").read_text()
        self.assertIn("def expire_terminal", jobs)


if __name__ == "__main__":
    unittest.main()
