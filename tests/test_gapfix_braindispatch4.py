"""Braindispatch slice 4 (F4) — jobs/pulses + hooks through the brain gate.

Pins the F4 contract (spec SURVEY.md §3.3 + §4 + §7):

* ``consult_tool`` — the job twin of ``consult_brain``: a scheduled
  job's tool payload classifies by the tool's own derived flag
  (rule 3); mock never satisfies a consult; the no-model ruling
  (NO_MODEL_BEHAVIOUR) rides the decision.
* The scheduler gate — ``_run_tool_report`` / ``_run_command_report``
  run a needs-brain job's deterministic part and carry the honest
  note in the stored text under "answer"; under "hold" the job does
  not run at all (held text + silent reason, no failure alert).
* The morning motivation digest — ``_synthesize`` reworks the ledger
  lines through the brain's tool loop; the degraded card is real
  material AND the delivered body says the brain was missing.
* The pulse script — ``_write_script`` never serves mock text as
  the script; ``run_pulse`` records ``script_degraded``.
* The delivery consult — ``Notifier.publish(needs_brain=True)``
  holds a brain-composed piece at delivery when a router exists
  but no real model is up; deterministic text is never held.
* The job census — the 26 scheduled jobs' 22 distinct tools keep
  their §4 flags on the live registry (6 needs-brain, 13 standalone
  of the 19 job tools named here; the remaining 3 are the pulse
  tool's sub-verbs, already covered by the pulse tool's flag).

The census test is a PIN, not a behavior change: it passes on the
F3 base too.  Five more tests pass there as controls (pre-existing
behavior F4 preserves: the standalone job, the real-router job, the
shell_run command, the synthesis fallback, the template script).
The other 24 FAIL on the F3 base (the gate entry point, the note,
the loop paths, the guards, the hold branches, the publish kwarg
and the needs_brain call-site flag are all new in F4) — see
prove.py's failing-first section (measured: 24 failed, 6 passed).
"""

from __future__ import annotations

import os
import random
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import nomorals.agents.motivation as mot
import nomorals.agents.teachings as teach
import nomorals.llm.brain as brain_mod
from nomorals.agents.morning_pulse import (
    HOST_1_NAME,
    _write_script,
    run_pulse,
)
from nomorals.agents.notifier import (
    STATE_HELD_BRAIN,
    STATE_PENDING,
    Notifier,
)
from nomorals.agents.partner import brain_dispatch as bd
from nomorals.agents.scheduler import Scheduler
from nomorals.storage.db import Database
from nomorals.tools.registry import ToolRegistry
from tests.frozen_clock import MIDDAY_TS

LAGOS = ZoneInfo("Africa/Lagos")
WORDS_150 = " ".join(["word"] * 150)


def _ts(year, month, day, hour, minute=0) -> float:
    return datetime(year, month, day, hour, minute,
                    tzinfo=LAGOS).timestamp()


def _future_ts(hour, minute=0, *, days=7) -> float:
    """`hour:minute` Lagos, `days` ahead of the real today.

    Tests that ARM one-shots through Scheduler.add must never hand
    it a fixed calendar date: the scheduler validates against the
    real clock, so a hardcoded date turns into "one-shot time is in
    the past" the day real time crosses it.
    """
    day = datetime.now(LAGOS).date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, hour, minute,
                    tzinfo=LAGOS).timestamp()


# ── shared doubles ───────────────────────────────────────────────────

class _FakeRegistry:
    """A registry double: canned derived flags, no derivation."""

    def __init__(self, flags: dict[str, bool]) -> None:
        self._flags = flags

    def derived_needs_brain(self, name: str) -> bool:
        return self._flags.get(name, False)


class _FakeTools(_FakeRegistry):
    """A tools double: canned flags + a recording call."""

    def __init__(self, flags: dict[str, bool]) -> None:
        super().__init__(flags)
        self.calls: list[tuple[str, dict]] = []

    def call(self, tool, capabilities=None, **kw):
        self.calls.append((tool, dict(kw)))
        value = ({"exit_code": 0, "stdout": "hi\n", "stderr": ""}
                 if tool == "shell_run" else "done")
        return SimpleNamespace(ok=True, value=value, error=None)


class _FakeLoopBrain:
    """A brain double with only the tool loop (no .chat)."""

    def __init__(self, answer: str) -> None:
        self._answer = answer
        self.calls: list[dict] = []

    def generate_with_tools(self, message, context_lines=None,
                            is_owner=False):
        self.calls.append({"message": message,
                           "context_lines": list(context_lines or []),
                           "is_owner": is_owner})
        return SimpleNamespace(answer=self._answer)


class _ChatBrain:
    """A brain double with only .chat (the fallback path)."""

    def __init__(self, text: str) -> None:
        self._text = text
        self.calls: list = []

    def chat(self, messages, **kw):
        self.calls.append(list(messages))
        return SimpleNamespace(text=self._text)


def _router(*providers: str) -> SimpleNamespace:
    return SimpleNamespace(providers=list(providers))


# ── 1. consult_tool ──────────────────────────────────────────────────

class ConsultToolTests(unittest.TestCase):
    def _ctx(self, flags, router=None):
        return SimpleNamespace(tools=_FakeRegistry(flags), extras={},
                                router=router)

    def test_needs_brain_tool_classifies_needs_brain(self):
        ctx = self._ctx({"motivation": True})
        d = bd.consult_tool("motivation", ctx)
        self.assertEqual(d.mode, "needs_brain")
        self.assertIn("motivation", d.reason)
        # no router at all: no model up, "answer" ruling — run + note
        self.assertFalse(d.brain_available)
        self.assertFalse(d.hold)
        self.assertTrue(any("NO_MODEL_BEHAVIOUR=answer" in n
                            for n in d.notes))
        self.assertIs(ctx.extras.get("brain_gate"), d)

    def test_standalone_tool_classifies_standalone(self):
        ctx = self._ctx({"briefing": False})
        d = bd.consult_tool("briefing", ctx)
        self.assertEqual(d.mode, "standalone")
        self.assertFalse(d.hold)

    def test_unknown_tool_is_standalone_not_an_error(self):
        # An unregistered tool classifies standalone — the call fails
        # as it always has; the failure is the tool's, not the gate's.
        ctx = self._ctx({})
        d = bd.consult_tool("no_such_tool", ctx)
        self.assertEqual(d.mode, "standalone")

    def test_mock_router_never_satisfies_a_consult(self):
        ctx = self._ctx({"motivation": True}, router=_router("mock"))
        d = bd.consult_tool("motivation", ctx)
        self.assertFalse(d.brain_available)
        self.assertFalse(d.hold)

    def test_real_router_satisfies_a_consult(self):
        ctx = self._ctx({"motivation": True}, router=_router("groq"))
        d = bd.consult_tool("motivation", ctx)
        self.assertTrue(d.brain_available)
        self.assertFalse(d.hold)
        self.assertEqual(d.notes, [])

    def test_hold_ruling_holds_a_needs_brain_job(self):
        ctx = self._ctx({"motivation": True})
        with patch.object(bd, "NO_MODEL_BEHAVIOUR", "hold"):
            d = bd.consult_tool("motivation", ctx)
        self.assertTrue(d.hold)
        self.assertTrue(any("NO_MODEL_BEHAVIOUR=hold" in n
                            for n in d.notes))

    def test_no_model_note_names_the_missing_digest(self):
        note = bd.no_model_note("motivation")
        self.assertIn("can't digest", note)
        self.assertIn("in my voice", note)


# ── 2. scheduler gate ────────────────────────────────────────────────

class SchedulerGateTests(unittest.TestCase):
    def _sched(self, flags, router=None):
        tmp = tempfile.mkdtemp(prefix="f4-sched-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        db = Database(os.path.join(tmp, "test.db"))
        db.migrate()
        tools = _FakeTools(flags)
        ctx = SimpleNamespace(
            db=db,
            settings=SimpleNamespace(
                partner=SimpleNamespace(owner_chats="telegram:111")),
            tools=tools, extras={}, router=router)
        return Scheduler(ctx), ctx, tools

    def test_standalone_job_runs_unchanged(self):
        sched, _ctx, tools = self._sched({"briefing": False})
        text, _doc, _silent = sched._run_tool_report(
            {"tool": "briefing", "args": {}}, job_name="briefing")
        self.assertIn("briefing:", text)
        self.assertNotIn("no model is up", text)
        self.assertEqual(len(tools.calls), 1)

    def test_needs_brain_job_no_router_runs_with_note(self):
        sched, _ctx, tools = self._sched({"motivation": True})
        text, _doc, _silent = sched._run_tool_report(
            {"tool": "motivation", "args": {"action": "run"}},
            job_name="motivation")
        self.assertEqual(len(tools.calls), 1)
        self.assertIn("no model is up", text)

    def test_needs_brain_job_mock_router_runs_with_note(self):
        sched, _ctx, tools = self._sched({"motivation": True},
                                          router=_router("mock"))
        text, _doc, _silent = sched._run_tool_report(
            {"tool": "motivation", "args": {"action": "run"}},
            job_name="motivation")
        self.assertEqual(len(tools.calls), 1)
        self.assertIn("no model is up", text)

    def test_needs_brain_job_real_router_carries_no_note(self):
        sched, _ctx, tools = self._sched({"motivation": True},
                                          router=_router("groq"))
        text, _doc, _silent = sched._run_tool_report(
            {"tool": "motivation", "args": {"action": "run"}},
            job_name="motivation")
        self.assertEqual(len(tools.calls), 1)
        self.assertNotIn("no model is up", text)

    def test_hold_ruling_does_not_run_the_job(self):
        sched, _ctx, tools = self._sched({"motivation": True})
        with patch.object(bd, "NO_MODEL_BEHAVIOUR", "hold"):
            text, doc, silent = sched._run_tool_report(
                {"tool": "motivation", "args": {"action": "run"}},
                job_name="motivation")
        self.assertEqual(tools.calls, [])
        self.assertIsNone(doc)
        self.assertIn("held", text)
        self.assertIn("held", silent)

    def test_command_payload_shell_run_is_standalone(self):
        sched, _ctx, tools = self._sched({})
        text, _doc, _silent = sched._run_command_report(
            {"command": "echo hi"}, job_name="cmd")
        self.assertIn("exit=0", text)
        self.assertIn("hi", text)
        self.assertNotIn("no model is up", text)
        self.assertEqual(tools.calls[0][0], "shell_run")


# ── 3. motivation digest (M1 harness shapes) ─────────────────────────

def _mot_ctx(test: unittest.TestCase, **over: object) -> SimpleNamespace:
    tmp = tempfile.mkdtemp(prefix="f4-mot-")
    test.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    db = Database(os.path.join(tmp, "test.db"))
    db.migrate()
    partner = SimpleNamespace(
        owner_chats="telegram-bot:111", proactive_enabled=True,
        proactive_briefing=True, proactive_watchers=True,
        quiet_start=22, quiet_end=8, timezone="UTC")
    settings = SimpleNamespace(
        workspace_dir=tmp, partner=partner,
        resolve=lambda rel: os.path.join(tmp, rel))
    ctx = SimpleNamespace(db=db, settings=settings, extras={})
    for key, val in over.items():
        setattr(ctx, key, val)
    return ctx


def _item(*, theme="discipline", source_type="wisdom",
          ref="meditations", label="Meditations — WisdomKeeper",
          passage="The impediment to action advances action; "
                  "what stands in the way becomes the way.",
          tradition="", title="Meditations") -> dict:
    return {
        "id": f"teach_{ref}_{abs(hash(passage)) % 10**8}",
        "kind": "teaching", "title": title, "body": "", "theme": theme,
        "tradition": tradition, "weight": 1.0,
        "source": {"type": source_type, "ref": ref, "label": label,
                   "passage": passage},
        "created_at": MIDDAY_TS, "served": [],
    }


class _FakeMotNotifier:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def publish(self, kind, title, body="", **kw):
        self.calls.append({"kind": kind, "title": title, "body": body,
                           **kw})
        return {"delivered": True, "persisted_only": False}


def _stub_producers(test: unittest.TestCase, items: list[dict]) -> None:
    lib = [it for it in items
           if it["source"]["type"] in ("wisdom", "book")]
    net = [it for it in items
           if it["source"]["type"] in ("web", "news")]
    test.addCleanup(setattr, teach, "library_candidates",
                    teach.library_candidates)
    test.addCleanup(setattr, teach, "net_candidates",
                    teach.net_candidates)
    test.addCleanup(setattr, teach, "memory_candidates",
                    teach.memory_candidates)
    teach.library_candidates = lambda ctx, themes: list(lib)
    teach.net_candidates = lambda ctx, themes: list(net)
    teach.memory_candidates = lambda ctx: []


def _stub_brain(test: unittest.TestCase, brain) -> None:
    test.addCleanup(setattr, brain_mod, "brain_for", brain_mod.brain_for)
    brain_mod.brain_for = lambda ctx: brain


class MotivationDigestTests(unittest.TestCase):
    def test_synthesize_uses_the_loop_when_the_runtime_is_bound(self):
        ctx = _mot_ctx(self, router=_router("test"))
        loop = _FakeLoopBrain(WORDS_150)
        ctx.extras["partner_runtime"] = SimpleNamespace(brain=loop)
        text = mot._synthesize(ctx, _item(), "morning")
        self.assertEqual(text, WORDS_150)
        self.assertEqual(len(loop.calls), 1)
        call = loop.calls[0]
        self.assertTrue(call["is_owner"])
        self.assertEqual(call["message"].meta.get("via"), "motivation")
        # the passage rides as context, never as the answer itself
        self.assertTrue(any("impediment to action" in line
                            for line in call["context_lines"]))

    def test_synthesize_never_serves_mock_text(self):
        # A brain that WOULD answer with a good piece sits behind a
        # mock-only router: the guard must win, not the size check —
        # on the F3 base this test fails (the mock text is served).
        ctx = _mot_ctx(self, router=_router("mock"))
        loop = _FakeLoopBrain(WORDS_150)
        ctx.extras["partner_runtime"] = SimpleNamespace(brain=loop)
        stub = _ChatBrain(WORDS_150)
        with patch.object(brain_mod, "brain_for",
                          return_value=stub):
            self.assertIsNone(mot._synthesize(ctx, _item(), "morning"))
        self.assertEqual(loop.calls, [])
        self.assertEqual(stub.calls, [])

    def test_synthesize_falls_back_without_a_bound_runtime(self):
        # Bare contexts (no runtime bound) keep the direct brain_for
        # call — the fallback, not the loop.
        ctx = _mot_ctx(self)
        _stub_brain(self, _ChatBrain(WORDS_150))
        self.assertEqual(mot._synthesize(ctx, _item(), "morning"),
                         WORDS_150)

    def _wired_ctx(self, brain):
        ctx = _mot_ctx(self)
        ctx.notifier = _FakeMotNotifier()
        _stub_producers(self, [_item()])
        _stub_brain(self, brain)
        return ctx

    def test_degraded_card_carries_the_honest_note(self):
        ctx = self._wired_ctx(None)  # brain_for -> None
        now = _future_ts(7, 5)
        res = mot.run_motivation(ctx, "morning", now=now,
                                 rng=random.Random(3))
        self.assertTrue(res["delivered"], res)
        self.assertTrue(res["degraded_card"])
        self.assertEqual(len(ctx.notifier.calls), 1)
        call = ctx.notifier.calls[0]
        body = call["body"]
        # the card IS the real passage + provenance — never canned
        self.assertIn(_item()["source"]["passage"], body)
        self.assertIn("Meditations — WisdomKeeper", body)
        # ... and the delivered body says the brain was missing
        self.assertIn("no model is up", body)
        self.assertIn("can't digest", body)
        # the degraded card is deterministic text: no delivery hold
        self.assertIs(call.get("needs_brain"), False)

    def test_synthesized_piece_carries_no_note(self):
        ctx = self._wired_ctx(_ChatBrain(WORDS_150))
        now = _future_ts(7, 5)
        res = mot.run_motivation(ctx, "morning", now=now,
                                 rng=random.Random(3))
        self.assertTrue(res["delivered"], res)
        self.assertFalse(res["degraded_card"])
        call = ctx.notifier.calls[0]
        self.assertIn("word word word", call["body"])
        self.assertNotIn("no model is up", call["body"])
        # a brain-composed piece is delivered under the delivery
        # consult
        self.assertIs(call.get("needs_brain"), True)

    def test_hold_ruling_delivers_nothing_and_serves_nothing(self):
        ctx = self._wired_ctx(None)  # brain_for -> None
        now = _future_ts(7, 5)
        with patch.object(bd, "NO_MODEL_BEHAVIOUR", "hold"):
            res = mot.run_motivation(ctx, "morning", now=now,
                                     rng=random.Random(3))
        self.assertTrue(res["ok"], res)
        self.assertFalse(res["delivered"])
        self.assertIn("held", res["reason"])
        self.assertEqual(ctx.notifier.calls, [])
        # nothing was delivered, so the item stays unserved
        from nomorals.agents.teachings import TeachingsLedger

        served = TeachingsLedger(ctx).served_items(
            surface_prefix="motivation")
        self.assertEqual(served, [])


# ── 4. pulse script ──────────────────────────────────────────────────

class PulseScriptTests(unittest.TestCase):
    def _loop_ctx(self, answer, router):
        loop = _FakeLoopBrain(answer)
        ctx = SimpleNamespace(
            extras={"partner_runtime": SimpleNamespace(brain=loop)},
            router=router)
        return ctx, loop

    def test_loop_writes_the_script_when_the_runtime_is_bound(self):
        dialogue = "Devon: Good morning.\nPulse: Gold is up today."
        ctx, loop = self._loop_ctx(dialogue, _router("test"))
        script = _write_script(ctx, "briefing text",
                               [{"title": "Gold jumps"}])
        self.assertEqual(script, dialogue)
        self.assertEqual(len(loop.calls), 1)
        self.assertEqual(loop.calls[0]["message"].meta.get("via"),
                         "pulse")

    def test_mock_router_never_serves_mock_as_the_script(self):
        dialogue = "Devon: Good morning.\nPulse: Gold is up today."
        ctx, loop = self._loop_ctx(dialogue, _router("mock"))
        # The stubbed direct brain would serve dialogue too — the
        # guard must fire before either brain is read.  The patch
        # targets morning_pulse's own brain_for binding (the name
        # the module imported at its top), not llm.brain's.
        stub = _ChatBrain(dialogue)
        with patch("nomorals.agents.morning_pulse.brain_for",
                   return_value=stub):
            script = _write_script(ctx, "Test briefing content here.",
                                   [])
        self.assertEqual(loop.calls, [])
        self.assertEqual(stub.calls, [])
        self.assertTrue(script.startswith(
            HOST_1_NAME + ": Good evening. Here's your pulse."))
        self.assertIn("Test briefing content", script)

    def test_template_when_no_router(self):
        ctx = SimpleNamespace(extras={}, router=None)
        script = _write_script(ctx, "Test briefing content here.", [])
        self.assertIn(HOST_1_NAME + ":", script)
        self.assertIn("Test briefing content", script)

    def _flag_ctx(self, router, loop=None):
        tmp = tempfile.mkdtemp(prefix="f4-pulse-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        extras = {}
        if loop is not None:
            extras["partner_runtime"] = SimpleNamespace(brain=loop)
        return SimpleNamespace(
            extras=extras, router=router,
            settings=SimpleNamespace(workspace_dir=tmp, pulse=None))

    def _stubbed_run(self, ctx):
        """Run run_pulse with the out-of-scope stages stubbed.

        The news fetch, the briefing compose, the voice synthesis
        and the text delivery are not this test's subject — each
        does real I/O (network fetch, TTS backend load, gateway
        send) and the stage runner retries failures with 5s
        sleeps, so the full path costs ~70s per run (see
        test_morning_pulse.RunPulseTests, which already covers
        it).  What stays real: the script stage and the result
        assembly that computes script_degraded.
        """
        news_pack = ([], {"shown": [], "archivable": [],
                          "held_rest": 0, "not_shown": 0, "line": ""})
        with patch("nomorals.agents.morning_pulse._fetch_news",
                   return_value=news_pack), patch(
                "nomorals.agents.morning_pulse._compose_briefing_doc",
                return_value=("briefing text here", None)), patch(
                "nomorals.agents.morning_pulse._synthesize",
                return_value=""), patch(
                "nomorals.agents.morning_pulse._deliver_text",
                return_value=True):
            return run_pulse(ctx)

    def test_run_pulse_marks_the_template_script_degraded(self):
        # Every provider down (router None): the script is the
        # template, and the result says so.
        res = self._stubbed_run(self._flag_ctx(router=None))
        self.assertTrue(res.get("ok"))
        self.assertIs(res.get("script_degraded"), True)

    def test_run_pulse_marks_a_brain_written_script_not_degraded(self):
        dialogue = "Devon: Good morning.\nPulse: Gold is up today."
        loop = _FakeLoopBrain(dialogue)
        ctx = self._flag_ctx(router=_router("test"), loop=loop)
        res = self._stubbed_run(ctx)
        self.assertTrue(res.get("ok"))
        self.assertIs(res.get("script_degraded"), False)
        self.assertEqual(len(loop.calls), 1)


# ── 5. delivery consult ──────────────────────────────────────────────

class NotifierNeedsBrainTests(unittest.TestCase):
    def _notifier(self, router=None):
        tmp = tempfile.mkdtemp(prefix="f4-not-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        db = Database(os.path.join(tmp, "test.db"))
        db.migrate()
        ctx = SimpleNamespace(
            db=db,
            settings=SimpleNamespace(
                partner=SimpleNamespace(owner_chats="telegram:111")),
            router=router, extras={})
        return Notifier(ctx, gateway=None), ctx

    def test_holds_a_brain_composed_piece_when_the_model_is_down(self):
        n, _ctx = self._notifier(router=_router("mock"))
        res = n.publish("motivation", "T", "B", force=True,
                        needs_brain=True)
        self.assertEqual(res.get("delivery_state"), STATE_HELD_BRAIN)
        self.assertFalse(res.get("delivered"))

    def test_passes_through_with_no_router(self):
        # No router at all: the compose-time gate already ruled —
        # the delivery consult does not hold again.
        n, _ctx = self._notifier(router=None)
        res = n.publish("motivation", "T", "B", force=True,
                        needs_brain=True)
        self.assertNotEqual(res.get("delivery_state"), STATE_HELD_BRAIN)
        self.assertEqual(res.get("delivery_state"), STATE_PENDING)

    def test_passes_through_with_a_real_router(self):
        n, _ctx = self._notifier(router=_router("groq"))
        res = n.publish("motivation", "T", "B", force=True,
                        needs_brain=True)
        self.assertNotEqual(res.get("delivery_state"), STATE_HELD_BRAIN)

    def test_deterministic_text_is_never_held_by_this_consult(self):
        n, _ctx = self._notifier(router=_router("mock"))
        res = n.publish("motivation", "T", "B", force=True,
                        needs_brain=False)
        self.assertNotEqual(res.get("delivery_state"), STATE_HELD_BRAIN)

    def test_publish_doc_carries_the_flag_through(self):
        from nomorals.social.chat.present import Doc

        n, _ctx = self._notifier(router=_router("mock"))
        res = n.publish_doc("motivation", Doc(title="T", summary="B"),
                            force=True, needs_brain=True)
        self.assertEqual(res.get("delivery_state"), STATE_HELD_BRAIN)


# ── 6. job census (PIN — passes on the F3 base too) ──────────────────

#: One built registry, shared by the census test (same shape as the
#: F3 file: register_builtins + derivation takes minutes cold, the
#: disk cache makes the build in this process warm).
_SHARED_REGISTRY: ToolRegistry | None = None


def _shared_registry() -> ToolRegistry:
    global _SHARED_REGISTRY
    if _SHARED_REGISTRY is None:
        _SHARED_REGISTRY = ToolRegistry()
        _SHARED_REGISTRY.register_builtins()
    return _SHARED_REGISTRY


class JobCensusTests(unittest.TestCase):
    # The 26 scheduled jobs' 22 distinct tools, by the §4 rule.
    NEEDS_BRAIN = ("pulse", "motivation", "improve", "autonomy",
                   "arena_researcher", "day")
    STANDALONE = ("briefing", "research_organ_tick", "wisdom_organ_tick",
                  "memory", "train_mine", "monitor", "betdesk",
                  "marketdesk", "__agent_modes_tick__",
                  "__group_rhythm_tick__", "__delegation_manager_tick__",
                  "__agency_shift__", "__own_domain_mail_tick__")

    def test_job_tool_flags_on_the_live_registry(self):
        reg = _shared_registry()
        for name in self.NEEDS_BRAIN:
            self.assertTrue(reg.derived_needs_brain(name),
                            f"{name} must derive NEEDS-BRAIN")
        for name in self.STANDALONE:
            self.assertFalse(reg.derived_needs_brain(name),
                             f"{name} must derive STANDALONE")


if __name__ == "__main__":
    unittest.main()
