"""Scoped retention + presumed-dead settle (live=False)."""
import importlib.util
import json
import sys
import threading
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for _name, _attrs in {
        "nomorals.core.jobs": {
            "shared_registry": lambda: None,
            "terminal_job_ttl_s": lambda: 1800.0,
            "scoped_job_ttl_s": lambda: 7 * 86400.0,
            "presumed_dead_settle_s": lambda: 6 * 3600.0},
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
# Ensure scoped ttl present even if another suite stubbed first.
sys.modules["nomorals.core.jobs"].scoped_job_ttl_s = (
    lambda: 7 * 86400.0)

from nomorals.agents.partner import tool_loop as tl  # noqa: E402
from nomorals.agents.partner.tool_loop import (  # noqa: E402
    ToolCallingLoop)

_spec = importlib.util.spec_from_file_location(
    "jobs_real2", ROOT / "nomorals/core/jobs.py")
_jobs = importlib.util.module_from_spec(_spec)
_jobs.__package__ = "nomorals.core"
sys.modules["jobs_real2"] = _jobs
_spec.loader.exec_module(_jobs)
for _n, _a in {"nomorals.core.ids": {
        "new_short_id": lambda p: f"{p}-test1"},
        "nomorals.core.events": {
        "Event": object, "global_bus": types.SimpleNamespace(
            publish=lambda e: None)}}.items():
    _m = types.ModuleType(_n)
    for _k, _v in _a.items():
        setattr(_m, _k, _v)
    sys.modules.setdefault(_n, _m)

WA = {"platform": "whatsapp", "chat_key": "chat-a",
      "sender_id": "111"}
WA2 = {"platform": "whatsapp", "chat_key": "chat-a",
       "sender_id": "222"}
CONSOLE = {"platform": "local", "chat_key": "local:console",
           "chat_kind": "dm", "sender_id": "",
           "owner_identity": True}
DAY = 86400.0


def _job(reg, jid, labels, *, status="done", age=7200.0,
         collected=False):
    job = _jobs.Job(
        id=jid, tool="slow_tool", labels=dict(labels),
        status=status, result="SECRET-RESULT",
        started_at=time.time() - age - 10,
        ended_at=(time.time() - age
                  if status != "running" else None),
        last_heartbeat_at=time.time(), collected=collected)
    reg._jobs[jid] = job
    return job


class T(unittest.TestCase):
    def setUp(self):
        self.loop = ToolCallingLoop(llm=None, registry=None)
        self.reg = _jobs.JobRegistry()
        self.loop._jobs = self.reg
        with tl._EXPIRED_NOTICES_LOCK:
            tl._EXPIRED_NOTICES.clear()
            tl._SCOPED_NOTICES.clear()
            tl._SCOPED_NOTICES_DROPPED.clear()

    def test_scoped_retained_then_expires_with_owner_notice(self):
        labels = self.loop._job_labels("owner", WA)
        _job(self.reg, "young-scoped", labels, age=2 * DAY)
        _job(self.reg, "old-scoped", labels, age=8 * DAY)
        # other sender + console drive expiry, see nothing
        self.assertEqual(self.loop._harvest_ready("x", WA2), [])
        self.assertEqual(
            self.loop._harvest_ready("owner", CONSOLE), [])
        remaining = {s["id"] for s in self.reg.list()}
        self.assertEqual(remaining, {"young-scoped"})
        # owner harvests young result + old expiry notice once
        got = self.loop._harvest_ready("owner", WA)
        self.assertEqual(sorted(j.id for j in got),
                         ["old-scoped", "young-scoped"])
        notice = [j for j in got if j.id == "old-scoped"][0]
        self.assertEqual(notice.status, "expired")
        blob = json.dumps([vars(notice)], default=str)
        self.assertNotIn("SECRET-RESULT", blob)
        self.assertEqual(self.loop._harvest_ready("owner", WA),
                         [])

    def test_scoped_ttl_zero_retains_and_collected_silent(self):
        labels = self.loop._job_labels("owner", WA)
        _job(self.reg, "old-scoped", labels, age=30 * DAY)
        _job(self.reg, "old-collected", labels, age=8 * DAY,
             collected=True)
        orig = ToolCallingLoop._scoped_ttl_s
        ToolCallingLoop._scoped_ttl_s = staticmethod(
            lambda: 0.0)
        try:
            self.loop._expire_legacy_parked()
            self.assertEqual(
                {s["id"] for s in self.reg.list()},
                {"old-scoped", "old-collected"})
        finally:
            ToolCallingLoop._scoped_ttl_s = staticmethod(orig)
        # collected expires silently: no notice queued
        self.loop._expire_legacy_parked()
        self.assertEqual(self.reg.list(), [])
        with tl._EXPIRED_NOTICES_LOCK:
            queues = [q for q in tl._SCOPED_NOTICES.values()
                      if q]
        self.assertEqual(len(queues), 1)
        self.assertEqual(queues[0][0]["id"], "old-scoped")

    def test_presumed_dead_settle_grace_and_legacy_stamp(self):
        now = time.time()
        job = _job(self.reg, "dead1", {"owner": "loop"},
                   status="presumed-dead", age=10 * DAY)
        job.ended_at = None
        job.outcome_unknown = True
        # legacy: first evaluation stamps, never instant-settle
        self.assertEqual(
            self.reg.settle_presumed_dead(grace_s=3600.0), [])
        self.assertIsNotNone(job.presumed_dead_at)
        self.assertGreater(job.presumed_dead_at, now - 60)
        # before grace: no settle; after: settled, UNKNOWN kept
        self.assertEqual(self.reg.settle_presumed_dead(
            grace_s=3600.0, now=now + 1800), [])
        out = self.reg.settle_presumed_dead(
            grace_s=3600.0, now=now + 7200)
        self.assertEqual([d["id"] for d in out], ["dead1"])
        self.assertIsNone(job.ended_at)
        self.assertIsNotNone(job.settled_at)
        self.assertTrue(job.cancel_requested)
        self.assertTrue(job.outcome_unknown)
        self.assertEqual(job.status, "presumed-dead")
        self.assertNotIn("error", out[0])
        # exactly once; bad grace settles nothing
        self.assertEqual(self.reg.settle_presumed_dead(
            grace_s=3600.0, now=now + 9000), [])
        for bad in (0.0, float("nan"), float("inf")):
            self.assertEqual(
                self.reg.settle_presumed_dead(grace_s=bad), [])

    def test_settled_expires_from_settled_at_not_started(self):
        now = time.time()
        job = _job(self.reg, "dead1", {"owner": "loop"},
                   status="presumed-dead", age=10 * DAY)
        job.ended_at = None
        job.outcome_unknown = True
        job.presumed_dead_at = now - 7200
        self.reg.settle_presumed_dead(grace_s=3600.0, now=now)
        # young settled_at: terminal TTL does not drop it yet
        self.assertEqual(self.reg.expire_terminal(
            ttl_s=1800.0, now=now + 60), [])
        dropped = self.reg.expire_terminal(
            ttl_s=1800.0, now=now + 3600)
        self.assertEqual([d["id"] for d in dropped], ["dead1"])
        self.assertTrue(dropped[0]["outcome_unknown"])
        # sweep never drops unsettled presumed-dead
        job2 = _job(self.reg, "dead2", {"owner": "loop"},
                    status="presumed-dead", age=10 * DAY)
        job2.ended_at = None
        job2.presumed_dead_at = time.time()
        self.assertEqual(self.reg.sweep(), 0)
        self.assertIn("dead2",
                      {s["id"] for s in self.reg.list()})

    def test_late_result_rearms_collected_verdict(self):
        gate = threading.Event()

        def slow():
            gate.wait(5)
            return "LATE-OK"

        job = self.reg.submit(slow, tool="slow",
                              labels={"owner": "loop"})
        with job.lock:
            job.status = "presumed-dead"
            job.outcome_unknown = True
            job.presumed_dead_at = time.time()
        got = self.reg.collect_ready(labels={"owner": "loop"})
        self.assertEqual([j.id for j in got], [job.id])
        self.assertTrue(job.collected)
        gate.set()
        deadline = time.time() + 5
        while job.ended_at is None and time.time() < deadline:
            time.sleep(0.01)
        self.assertTrue(job.late_result)
        self.assertFalse(job.collected)  # re-armed
        got = self.reg.collect_ready(labels={"owner": "loop"})
        self.assertEqual([j.id for j in got], [job.id])
        self.assertEqual(got[0].result, "LATE-OK")
        self.assertEqual(
            self.reg.collect_ready(labels={"owner": "loop"}),
            [])

    def test_scoped_presumed_settled_notice_owner_only(self):
        labels = self.loop._job_labels("owner", WA)
        job = _job(self.reg, "dead-scoped", labels,
                   status="presumed-dead", age=10 * DAY)
        job.ended_at = None
        job.outcome_unknown = True
        job.presumed_dead_at = time.time() - 7 * 3600
        # harvest drives settle; scoped TTL (7d) not yet run
        # from settled_at, so verdict harvests, no expiry
        got = self.loop._harvest_ready("owner", WA)
        self.assertEqual([j.id for j in got], ["dead-scoped"])
        self.assertIsNotNone(job.settled_at)
        # age the settle past scoped TTL, un-collect verdict
        # path: simulate owner never returned instead
        job.collected = False
        job.settled_at = time.time() - 8 * DAY
        self.assertEqual(self.loop._harvest_ready("x", WA2), [])
        self.assertEqual(
            self.loop._harvest_ready("owner", CONSOLE), [])
        got = self.loop._harvest_ready("owner", WA)
        self.assertEqual([j.id for j in got], ["dead-scoped"])
        self.assertIn("Outcome UNKNOWN", got[0].error)
        self.assertNotIn("SECRET-RESULT", got[0].error)

    def test_late_result_rendered_in_harvest_message(self):
        labels = self.loop._job_labels("owner", WA)
        job = _job(self.reg, "late1", labels,
                   status="presumed-dead", age=60)
        job.outcome_unknown = True
        job.late_result = True
        job.result = "LATE-OK"
        job.error = "no heartbeat — outcome UNKNOWN"
        msg = self.loop._harvest_message(job)
        self.assertIn("UNKNOWN", msg)
        self.assertIn("LATE-OK", msg)
        job.result = None
        job.error = ("no heartbeat — outcome UNKNOWN "
                     "Late finish failed: ValueError: boom")
        msg = self.loop._harvest_message(job)
        self.assertIn("UNKNOWN", msg)
        self.assertIn("boom", msg)

    def test_sweep_skips_scoped_uncollected(self):
        labels = self.loop._job_labels("owner", WA)
        _job(self.reg, "scoped1", labels, age=3600)
        _job(self.reg, "legacy1", {"owner": "loop"}, age=3600)
        _job(self.reg, "other1", {"owner": "devon"}, age=3600)
        self.assertEqual(self.reg.sweep(), 1)
        self.assertEqual({s["id"] for s in self.reg.list()},
                         {"scoped1", "legacy1"})

    def test_partial_actor_scope_falls_to_console(self):
        labels = self.loop._job_labels("owner", WA)
        for variant in ("missing", "unscoped", "other"):
            lab = dict(labels)
            if variant == "missing":
                lab.pop("actor_scope")
            elif variant == "unscoped":
                lab["actor_scope"] = "unscoped"
            else:
                lab["actor_scope"] = "f" * 64
            _job(self.reg, f"partial-{variant}", lab,
                 age=8 * DAY)
        self.loop._expire_legacy_parked()
        self.assertEqual(self.reg.list(), [])
        with tl._EXPIRED_NOTICES_LOCK:
            self.assertEqual(tl._SCOPED_NOTICES, {})
            queued = [n["id"] for n in tl._EXPIRED_NOTICES]
        self.assertEqual(len(queued), 3)
        # wrong-chat same-sender drains nothing scoped
        self.assertEqual(self.loop._harvest_ready("owner", {
            "platform": "whatsapp", "chat_key": "chat-b",
            "sender_id": "111"}), [])

    def test_source_pins(self):
        jobs_src = (ROOT / "nomorals/core/jobs.py").read_text()
        tl_src = (ROOT / "nomorals/agents/partner/"
                  "tool_loop.py").read_text()
        self.assertIn("def settle_presumed_dead", jobs_src)
        self.assertIn("SCOPED_JOB_TTL_S", jobs_src)
        self.assertIn("_SCOPED_NOTICES", tl_src)
        self.assertIn("_drain_expired_notices(scope)", tl_src)
        self.assertIn("live=False", __doc__)


if __name__ == "__main__":
    unittest.main()
