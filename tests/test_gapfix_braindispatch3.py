"""Braindispatch slice 3 (gapfix174).

1. Disk-cached derivation: the slice-2 walker costs ~60-100s per boot;
   the flags only change when the source changes, so a warm boot reuses
   them from disk. The cache is keyed by a fingerprint of every .py
   file under nomorals/ — any source change invalidates.
2. Command-as-tool bridge: the run_command tool routes one slash
   command through the live dispatch, so every handler is callable
   from the tool loop.
3. CoreMind folded into the same gate: a CoreMind Intent maps to its
   slash-command twin and consult_brain classifies it; a needs-brain
   intent with a model up becomes loop input.
4. The dj TOOL flips to needs-brain (depth 6 cut its 7-hop chain;
   depth 7 finds it) so the tool agrees with the kind.

Failing-first: this file imports F3 names (intent_command_kind,
_derivation_manifest, _gated_dispatch, run_command) that do not exist
on the slice-2 base f0bf4de1, so it collection-errors there and passes
on the lane. All offline except the timing test, which only measures.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.agent_loop import _gated_dispatch
from nomorals.agents.coremind import Intent
from nomorals.agents.partner.brain_dispatch import (
    BrainGateDecision,
    intent_command_kind,
)
from nomorals.agents.partner.tool_loop import ToolCallingLoop
from nomorals.llm.base import LLMResponse
from nomorals.tools.registry import (
    ToolRegistry,
    _derivation_fingerprint,
    _derivation_manifest,
    _load_needs_brain_cache,
    _save_needs_brain_cache,
    derive_tool_needs_brain,
)
from tests.registry_census import TOOL_CENSUS

#: One built registry, shared by the live tests that need the real
#: flags. register_builtins + derivation takes minutes on this box;
#: rebuilding it per test would make the file unusably slow.
#: Read-only after build. (The disk cache makes the second build in
#: a process warm — the first build here is the cold one.)
_SHARED_REGISTRY: ToolRegistry | None = None


def _shared_registry() -> ToolRegistry:
    global _SHARED_REGISTRY
    if _SHARED_REGISTRY is None:
        _SHARED_REGISTRY = ToolRegistry()
        _SHARED_REGISTRY.register_builtins()
    return _SHARED_REGISTRY


def _music_registry(cache_path: Path) -> ToolRegistry:
    """A small registry with only the real music tools (fast to derive)."""
    import nomorals.tools.music as music

    reg = ToolRegistry(needs_brain_cache=cache_path)
    music.register(reg)
    return reg


# ── 1. Disk-cached derivation ──────────────────────────────────────────

class TestDerivationCache(unittest.TestCase):
    def test_manifest_fingerprint_changes_on_content_edit(self):
        # The fingerprint is the cache's correctness: a content edit,
        # or a deleted file, must change it; a same-content touch must
        # not (the manifest reuses the stored hash on size+mtime).
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("x = 1\n", encoding="utf-8")
            (root / "b.py").write_text("y = 2\n", encoding="utf-8")
            manifest = _derivation_manifest(root)
            fp = _derivation_fingerprint(manifest)
            # Same content, new mtime: the stored hash is reused, so
            # the fingerprint is unchanged.
            os.utime(root / "a.py", (10_000_000_000, 10_000_000_000))
            manifest2 = _derivation_manifest(root, manifest)
            self.assertEqual(_derivation_fingerprint(manifest2), fp)
            # Content edit: the fingerprint must change.
            (root / "a.py").write_text("x = 2\n", encoding="utf-8")
            manifest3 = _derivation_manifest(root, manifest)
            self.assertNotEqual(_derivation_fingerprint(manifest3), fp)
            # Deleted file: the fingerprint must change.
            (root / "b.py").unlink()
            manifest4 = _derivation_manifest(root, manifest)
            self.assertNotEqual(_derivation_fingerprint(manifest4), fp)

    def test_cache_save_load_roundtrip_and_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache.json"
            payload_flags = {"dj": {"flag": True, "module": "m",
                                    "qualname": "q"}}
            _save_needs_brain_cache(path, "fp", payload_flags, {"a.py": []})
            loaded = _load_needs_brain_cache(path)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded["fingerprint"], "fp")
            self.assertEqual(loaded["flags"], payload_flags)
            path.write_text("not json{", encoding="utf-8")
            self.assertIsNone(_load_needs_brain_cache(path))
            path.write_text(json.dumps({"format": 999}), encoding="utf-8")
            self.assertIsNone(_load_needs_brain_cache(path))
            self.assertIsNone(_load_needs_brain_cache(None))

    def test_cold_and_warm_flags_identical(self):
        # A cold derivation saves the cache; a second registry on the
        # same cache path loads it — the flags must be identical.
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "needs_brain.json"
            cold = _music_registry(cache)
            flags_cold = cold.derive_all_needs_brain()
            self.assertTrue(cache.exists())
            warm = _music_registry(cache)
            flags_warm = warm.derive_all_needs_brain()
            self.assertEqual(flags_cold, flags_warm)

    def test_fingerprint_mismatch_rederives(self):
        # A cache file whose fingerprint does not match the live tree
        # is ignored (never trusted): the flags are re-derived fresh
        # and the cache is re-saved with the true fingerprint.
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "needs_brain.json"
            cold = _music_registry(cache)
            flags_cold = cold.derive_all_needs_brain()
            raw = json.loads(cache.read_text(encoding="utf-8"))
            raw["fingerprint"] = "bogus-fingerprint"
            cache.write_text(json.dumps(raw), encoding="utf-8")
            fresh = _music_registry(cache)
            flags_fresh = fresh.derive_all_needs_brain()
            self.assertEqual(flags_fresh, flags_cold)
            raw2 = json.loads(cache.read_text(encoding="utf-8"))
            self.assertNotEqual(raw2["fingerprint"], "bogus-fingerprint")

    def test_cached_flag_ignores_wrong_handler(self):
        # A cached flag applies ONLY to the handler it was derived
        # for (module + qualname must match): a forged entry naming
        # the dj tool with the wrong qualname must not flip it — the
        # tool derives fresh instead.
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "needs_brain.json"
            cold = _music_registry(cache)
            flags_cold = cold.derive_all_needs_brain()
            raw = json.loads(cache.read_text(encoding="utf-8"))
            raw["flags"]["dj"] = {"flag": True, "module": "nomorals.tools.music",
                                  "qualname": "WRONG.qualname"}
            cache.write_text(json.dumps(raw), encoding="utf-8")
            warm = _music_registry(cache)
            flags_warm = warm.derive_all_needs_brain()
            # dj derives fresh (False at depth 6 — the forged True
            # must not leak in), everything else still warm-loads.
            self.assertEqual(flags_warm["dj"], flags_cold["dj"])
            self.assertEqual(flags_warm, flags_cold)

    def test_cache_disabled(self):
        # needs_brain_cache=False: derivation works exactly as
        # before, no file is consulted or written.
        import nomorals.tools.music as music

        reg = ToolRegistry(needs_brain_cache=False)
        music.register(reg)
        flags = reg.derive_all_needs_brain()
        self.assertIn("dj", flags)
        self.assertTrue(reg._needs_brain_cache_disabled)


# ── boot time ─────────────────────────────────────────────────────────

class TestBootTime(unittest.TestCase):
    def test_warm_boot_faster_than_cold(self):
        # THE regression test for slice 2: cold register_builtins
        # runs the full walker (~60-100s of derivation on top of the
        # imports); warm reuses the disk cache, so it costs the
        # imports only. The flags must be identical either way.
        # NOTE on the numbers: this is ONE process, so the warm run
        # also skips the imports the cold run already loaded — the
        # warm figure here is the derivation saving alone, not a
        # fresh-process boot. The honest fresh-process numbers
        # (imports included, as a real boot pays them) are measured
        # by time_boot_fresh.py in the verify dir and recorded in
        # SURVEY.md §2.
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "needs_brain.json"
            t0 = time.perf_counter()
            cold_reg = ToolRegistry(needs_brain_cache=cache)
            cold_reg.register_builtins()
            cold_s = time.perf_counter() - t0
            flags_cold = {n: s.needs_brain
                          for n, s in cold_reg._tools.items()}
            t0 = time.perf_counter()
            warm_reg = ToolRegistry(needs_brain_cache=cache)
            warm_reg.register_builtins()
            warm_s = time.perf_counter() - t0
            flags_warm = {n: s.needs_brain
                          for n, s in warm_reg._tools.items()}
            print(f"\nboot cold={cold_s:.1f}s warm={warm_s:.1f}s "
                  f"ratio={warm_s / cold_s:.2f}")
            self.assertEqual(len(cold_reg._tools), TOOL_CENSUS)
            self.assertEqual(flags_cold, flags_warm)
            self.assertLess(warm_s, 0.7 * cold_s,
                            f"warm boot {warm_s:.1f}s not fast enough "
                            f"vs cold {cold_s:.1f}s")


# ── 2. Command-as-tool bridge ─────────────────────────────────────────

class _FakeRuntime:
    """Stand-in for PartnerRuntime.handle_control."""

    def __init__(self, reply: str = "pong"):
        self.reply = reply
        self.calls: list[tuple[str, str, object]] = []

    def handle_control(self, text, chat_key, message=None):
        self.calls.append((text, chat_key, message))
        return self.reply


_LOOP_CTX = {"chat_key": "telegram:123", "chat_kind": "ChatKind.DM",
             "platform": "telegram", "sender_id": "999",
             "message_id": "m1"}


def _bridge_registry(fake: _FakeRuntime,
                     loop_ctx: dict | None = None) -> ToolRegistry:
    import nomorals.tools.control as control

    from nomorals.core.policy import CapabilitySet

    # Mirror the production owner context (AgentContext defaults to
    # CapabilitySet.all()): a bare context is deny-closed by design
    # (CR-7), so run_command's agent.spawn grant must be present or
    # the loop observation is a capability denial, never the reply.
    ctx = SimpleNamespace(
        extras={"partner_runtime": fake},
        capabilities=CapabilitySet.all(),
        loop_ctx=dict(_LOOP_CTX if loop_ctx is None else loop_ctx))
    reg = ToolRegistry(context=ctx)
    control.register(reg)
    return reg


class TestRunCommandBridge(unittest.TestCase):
    def test_returns_handler_reply_and_rebuilds_message(self):
        fake = _FakeRuntime("pong")
        reg = _bridge_registry(fake)
        fn = reg._tools["run_command"].fn
        self.assertEqual(fn(command="/ping"), "pong")
        text, chat_key, message = fake.calls[0]
        self.assertEqual(text, "/ping")
        self.assertEqual(chat_key, "telegram:123")
        self.assertEqual(message.text, "/ping")
        self.assertEqual(message.sender_id, "999")
        self.assertEqual(message.message_id, "m1")
        self.assertEqual(message.chat.key, "telegram:123")

    def test_adds_slash_when_missing(self):
        fake = _FakeRuntime("pong")
        reg = _bridge_registry(fake)
        reg._tools["run_command"].fn(command="ping")
        self.assertEqual(fake.calls[0][0], "/ping")

    def test_group_message_kind(self):
        fake = _FakeRuntime("pong")
        reg = _bridge_registry(
            fake, {**_LOOP_CTX, "chat_kind": "ChatKind.GROUP"})
        reg._tools["run_command"].fn(command="/ping")
        message = fake.calls[0][2]
        self.assertIn("group", str(message.chat.kind).lower())

    def test_no_runtime_bound(self):
        reg = ToolRegistry(context=SimpleNamespace(
            extras={}, loop_ctx=dict(_LOOP_CTX)))
        import nomorals.tools.control as control

        control.register(reg)
        reply = reg._tools["run_command"].fn(command="/ping")
        self.assertIn("no chat runtime is bound", reply)

    def test_no_loop_ctx(self):
        fake = _FakeRuntime("pong")
        reg = ToolRegistry(context=SimpleNamespace(
            extras={"partner_runtime": fake}, loop_ctx={}))
        import nomorals.tools.control as control

        control.register(reg)
        reply = reg._tools["run_command"].fn(command="/ping")
        self.assertIn("no chat context", reply)
        self.assertEqual(fake.calls, [])

    def test_empty_reply_means_sent_directly(self):
        fake = _FakeRuntime("")
        reg = _bridge_registry(fake)
        reply = reg._tools["run_command"].fn(command="/gif")
        self.assertIn("sent directly", reply)

    def test_run_command_derives_standalone(self):
        # The tool itself makes no model call: it routes to the
        # dispatch, and the brain gate INSIDE the dispatch consults
        # the brain for needs-brain commands. A needs-brain flag here
        # would double-count the gate's own consult.
        reg = _bridge_registry(_FakeRuntime("pong"))
        spec = reg._tools["run_command"]
        flag, _evidence, _deferred = derive_tool_needs_brain(spec, reg)
        self.assertFalse(flag)

    def test_loop_calls_run_command_end_to_end(self):
        # A handler invoked from the loop: the scripted model calls
        # run_command("/ping"), the runtime answers, the observation
        # reaches the model, the loop answers with it.
        fake = _FakeRuntime("pong")
        reg = _bridge_registry(fake)

        class FakeLLM:
            def __init__(self):
                self.calls = 0
                self.seen_messages = []

            def chat(self, messages, **kw):
                self.calls += 1
                self.seen_messages.append(messages)
                if self.calls == 1:
                    return LLMResponse(
                        text='```tool\n{"tool": "run_command", '
                             '"args": {"command": "/ping"}}\n```',
                        model="fake")
                return LLMResponse(
                    text="Devon says pong.", model="fake")

        llm = FakeLLM()
        loop = ToolCallingLoop(llm, reg, max_iterations=3)
        result = loop.run("ping devon", actor="owner", loop_ctx=_LOOP_CTX)
        self.assertTrue(result.ok)
        self.assertEqual(result.tools_used, ["run_command"])
        self.assertIn("pong", result.answer)
        self.assertEqual(fake.calls[0][0], "/ping")
        self.assertEqual(fake.calls[0][1], "telegram:123")
        self.assertEqual(len(fake.calls), 1)
        # The observation reached the model on turn 2.
        self.assertEqual(llm.calls, 2)
        second_turn = " ".join(m.content for m in llm.seen_messages[1])
        self.assertIn("pong", second_turn)


# ── 3. CoreMind through the gate ──────────────────────────────────────

class _FakeMind:
    def __init__(self, context=None, runtime=None):
        self.context = context
        self.runtime = runtime
        self.dispatched: list[str] = []

    def _dispatch(self, intent, chat_key, message):
        self.dispatched.append(intent.kind)
        return f"hands did {intent.kind}"


class _FakeBrain:
    def __init__(self):
        self.calls: list[tuple[object, tuple]] = []

    def generate_with_tools(self, message, *, context_lines=(),
                            is_owner=True, **kw):
        self.calls.append((message, tuple(context_lines)))
        return SimpleNamespace(answer="loop did it")


def _needs_brain_decision(available: bool) -> BrainGateDecision:
    return BrainGateDecision(kind="research", mode="needs_brain",
                             brain_available=available)


class TestCoreMindGate(unittest.TestCase):
    def test_intent_command_kind_mapping(self):
        self.assertEqual(
            intent_command_kind(Intent("game", 0.9)), "game")
        self.assertEqual(
            intent_command_kind(Intent("research", 0.9)), "research")
        self.assertEqual(
            intent_command_kind(Intent("mission", 0.9)), "mission")
        self.assertEqual(
            intent_command_kind(Intent("music", 0.9)), "music")
        self.assertIsNone(intent_command_kind(Intent("chat", 1.0)))
        self.assertIsNone(intent_command_kind(Intent("multi", 0.8)))
        self.assertIsNone(intent_command_kind(Intent("drive", 0.8)))
        # "build" gained a slash twin (_control_build) after this pin
        # was written; the mapping derives live from the chain.
        self.assertEqual(
            intent_command_kind(Intent("build", 0.8)), "build")
        self.assertIsNone(intent_command_kind(Intent("browse", 0.8)))

    def test_no_twin_intent_runs_hands_without_gate(self):
        # "multi" has no slash twin: the gate is never consulted and
        # the hands run exactly as before.
        mind = _FakeMind()
        with mock.patch(
                "nomorals.agents.partner.brain_dispatch.consult_brain",
                side_effect=AssertionError("gate must not run")):
            reply = _gated_dispatch(
                mind, Intent("multi", 0.8, target="x"),
                message=SimpleNamespace(), chat_key="telegram:123")
        self.assertEqual(reply, "hands did multi")
        self.assertEqual(mind.dispatched, ["multi"])

    def test_needs_brain_intent_with_model_becomes_loop_input(self):
        brain = _FakeBrain()
        runtime = SimpleNamespace(brain=brain)
        mind = _FakeMind(runtime=runtime)
        message = SimpleNamespace(text="research quantum")
        with mock.patch(
                "nomorals.agents.partner.brain_dispatch.consult_brain",
                return_value=_needs_brain_decision(True)):
            reply = _gated_dispatch(
                mind, Intent("research", 0.9, target="quantum",
                             route="research_swarm", why="test"),
                message=message, chat_key="telegram:123",
                runtime=runtime)
        self.assertEqual(reply, "loop did it")
        self.assertEqual(mind.dispatched, [])  # hands never ran
        self.assertEqual(len(brain.calls), 1)
        _msg, context_lines = brain.calls[0]
        self.assertIn("research", context_lines[0])
        self.assertIn("quantum", context_lines[0])

    def test_needs_brain_intent_without_model_runs_hands_plus_note(self):
        runtime = SimpleNamespace(brain=_FakeBrain())
        mind = _FakeMind(runtime=runtime)
        with mock.patch(
                "nomorals.agents.partner.brain_dispatch.consult_brain",
                return_value=_needs_brain_decision(False)):
            reply = _gated_dispatch(
                mind, Intent("research", 0.9, target="quantum"),
                message=SimpleNamespace(), chat_key="telegram:123",
                runtime=runtime)
        self.assertIn("hands did research", reply)
        self.assertIn("no model is up right now", reply)
        self.assertEqual(mind.dispatched, ["research"])

    def test_hold_stays_silent(self):
        # NO_MODEL_BEHAVIOUR="hold" is read at call time inside
        # _gated_dispatch, so patching the module attribute works.
        import nomorals.agents.partner.brain_dispatch as bd

        runtime = SimpleNamespace(brain=_FakeBrain())
        mind = _FakeMind(runtime=runtime)
        with mock.patch(
                "nomorals.agents.partner.brain_dispatch.consult_brain",
                return_value=_needs_brain_decision(False)), \
                mock.patch.object(bd, "NO_MODEL_BEHAVIOUR", "hold"):
            reply = _gated_dispatch(
                mind, Intent("research", 0.9, target="quantum"),
                message=SimpleNamespace(), chat_key="telegram:123",
                runtime=runtime)
        self.assertEqual(reply, "")
        self.assertEqual(mind.dispatched, [])

    def test_standalone_intent_runs_hands(self):
        brain = _FakeBrain()
        runtime = SimpleNamespace(brain=brain)
        mind = _FakeMind(runtime=runtime)
        with mock.patch(
                "nomorals.agents.partner.brain_dispatch.consult_brain",
                return_value=BrainGateDecision(
                    kind="research", mode="standalone",
                    brain_available=True)):
            reply = _gated_dispatch(
                mind, Intent("research", 0.9, target="quantum"),
                message=SimpleNamespace(), chat_key="telegram:123",
                runtime=runtime)
        self.assertEqual(reply, "hands did research")
        self.assertEqual(brain.calls, [])

    def test_needs_brain_intent_without_brain_object_runs_hands(self):
        # The gate says needs-brain and a model is up, but this
        # runtime has no brain object to loop through — the hands
        # are the honest fallback, never a crash.
        runtime = SimpleNamespace()  # no .brain
        mind = _FakeMind(runtime=runtime)
        with mock.patch(
                "nomorals.agents.partner.brain_dispatch.consult_brain",
                return_value=_needs_brain_decision(True)):
            reply = _gated_dispatch(
                mind, Intent("research", 0.9, target="quantum"),
                message=SimpleNamespace(), chat_key="telegram:123",
                runtime=runtime)
        # Hands run, plus the central honest note (H-2): the brain
        # part is missing, so raw hands output is never presented
        # as the complete answer.
        self.assertIn("hands did research", reply)
        self.assertIn("undigested", reply)
        self.assertEqual(mind.dispatched, ["research"])


# ── 4. dj tool agrees with the dj kind ───────────────────────────────

class TestDjTool(unittest.TestCase):
    def test_registry_stays_matches_census(self):
        # 812 -> 813 in F3: the run_command bridge tool.
        self.assertEqual(len(_shared_registry()._tools), TOOL_CENSUS)

    def test_dj_tool_needs_brain(self):
        # Slice 2 left the dj TOOL False (its 7-hop chain was cut by
        # the depth-6 bound) while the dj KIND flipped via the
        # handler. F3 raises the bound to 7 — the tool and the kind
        # agree now.
        self.assertTrue(_shared_registry().derived_needs_brain("dj"))

    def test_dj_kind_and_tool_agree(self):
        from nomorals.agents.partner.brain_dispatch import (
            classify_command,
            dispatch_kind_handlers,
            resolve_handler,
        )

        registry = _shared_registry()
        handler = resolve_handler(
            dispatch_kind_handlers()["dj"])
        decision = classify_command("dj", handler, registry=registry)
        self.assertEqual(decision.mode, "needs_brain")
        self.assertTrue(registry.derived_needs_brain("dj"))
