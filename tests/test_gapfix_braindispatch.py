"""Brain-in-front-of-dispatch, slice 1 (gapfix159).

All offline: scripted routers/brains, no network, no model calls.
The scripted brain answers from a fixed script — a real model is never
needed to prove the seam, and a mock provider is never allowed to
satisfy a needs-brain consult.
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from nomorals.agents.partner import brain_dispatch as bd
from nomorals.agents.partner.brain_dispatch import (
    BRAIN_ADJACENT_KINDS,
    BRAIN_ADMIN_KINDS,
    classify_command,
    consult_brain,
    contains_verbatim,
    digest_passages,
    dispatch_kind_handlers,
    model_is_mock,
    no_model_note,
    resolve_handler,
)
from nomorals.tools.registry import ToolRegistry, derive_tool_needs_brain
from tests.registry_census import TOOL_CENSUS


class CountingRouter:
    """A router that counts model calls and refuses to make any."""

    def __init__(self, providers: list[str]):
        self._providers = list(providers)
        self.chat_calls = 0
        self.describe_calls = 0

    @property
    def providers(self) -> list[str]:
        return list(self._providers)

    def chat(self, *args, **kwargs):
        self.chat_calls += 1
        raise AssertionError("no model calls in braindispatch tests")

    def describe_image(self, *args, **kwargs):
        self.describe_calls += 1
        raise AssertionError("no model calls in braindispatch tests")


class ScriptedBrain:
    """A stand-in PartnerBrain: generate_with_tools answers from a script."""

    def __init__(self, answers: list[str]):
        self._answers = list(answers)
        self.calls: list[dict] = []

    def generate_with_tools(self, message, *, context_lines=(),
                            history=(), gate_mode="open",
                            is_owner=False, restricted_grant="outsider"):
        self.calls.append({"text": message.text,
                           "context_lines": list(context_lines),
                           "is_owner": is_owner,
                           "restricted_grant": restricted_grant,
                           "chat_kind": getattr(message.chat, "kind", "")})
        answer = self._answers.pop(0) if self._answers \
            else "digested: no scripted answer left"
        return SimpleNamespace(answer=answer)


#: One built registry, shared by the tests that only read flags.
#: register_builtins + derivation takes seconds; rebuilding it per
#: test would make the file minutes long. The registry is read-only
#: after build (derived flags are idempotent), so sharing is safe.
_SHARED_REGISTRY: ToolRegistry | None = None


def _shared_registry() -> ToolRegistry:
    global _SHARED_REGISTRY
    if _SHARED_REGISTRY is None:
        _SHARED_REGISTRY = ToolRegistry()
        _SHARED_REGISTRY.register_builtins()
    return _SHARED_REGISTRY


def _ctx(router=None) -> SimpleNamespace:
    ctx = SimpleNamespace()
    ctx.router = router
    ctx.tools = _shared_registry()
    ctx.extras = {}
    return ctx


def _passage(work: str, section: str, snippet: str) -> SimpleNamespace:
    return SimpleNamespace(work=work, section=section, snippet=snippet,
                           url="", canon_status="canon", slug="",
                           chapter_number=None)


class DerivationTests(unittest.TestCase):
    """The needs-brain flag is derived from the live implementation."""

    def test_registry_stays_matches_census(self):
        # Pin tracks the ship base (18383381, 2026-11-29): the registry
        # grew 786 -> 812 from intervening ships between the slice-1
        # base (bab23991, Nov 25) and this ship — and 812 -> 813 in
        # slice 3 (F3, gapfix174), which adds the run_command bridge
        # tool (one tool; the flag is a field, not a tool — the count
        # moves when tools are added, never because of the derivation
        # itself).
        registry = ToolRegistry()
        registry.register_builtins()
        self.assertEqual(len(registry._tools), TOOL_CENSUS)

    def test_vision_describe_needs_brain(self):
        # describe -> _vision_call -> router.describe_image(...)
        registry = _shared_registry()
        self.assertTrue(registry.derived_needs_brain("vision_describe"))
        self.assertTrue(registry.derived_needs_brain("vision_screen"))
        self.assertTrue(registry.derived_needs_brain("vision_read_text"))

    def test_vision_analyze_does_not_need_brain(self):
        # Native analysis by its own description: "no model, no network".
        registry = _shared_registry()
        self.assertFalse(registry.derived_needs_brain("vision_analyze"))

    def test_wisdom_tools_are_pure_retrieval(self):
        # keeper.ask is FTS5/BM25/KNN retrieval — no model call. The
        # NEEDS-BRAIN classification of /wisdom ask comes from §4 rule 4
        # (undigested serving), at the command level, not the tool.
        registry = _shared_registry()
        self.assertFalse(registry.derived_needs_brain("wisdom_ask"))
        self.assertFalse(registry.derived_needs_brain("wisdom_status"))

    def test_declared_flag_wins(self):
        registry = ToolRegistry()
        # CR-7: declare a real/public capability; empty is refused.
        registry.register("probe_declared", needs_brain=True,
                          capability="none", read_only=True)(lambda: None)
        spec = registry._tools["probe_declared"]
        flag, evidence, deferred = derive_tool_needs_brain(spec, registry)
        self.assertTrue(flag)
        self.assertEqual(evidence, "declared")
        self.assertFalse(deferred)

    def test_probe_reproduces_census_sample(self):
        # §3 census sample: each command's directly-invoked tools carry
        # the flag the census implies. (The full 448-handler census
        # reproduction runs in prove.py, against the survey CSV.)
        registry = _shared_registry()
        expected = {
            # vision/look: vision_describe / vision_screen call the model
            "vision_describe": True,
            "vision_screen": True,
            # wisdom: pure retrieval at the tool level
            "wisdom_ask": False,
            "wisdom_read": False,
            # native analysis: no model
            "vision_analyze": False,
        }
        for name, want in expected.items():
            self.assertEqual(registry.derived_needs_brain(name), want, name)


class ChainParseTests(unittest.TestCase):
    """The kind → handler map is parsed live from the dispatch chain."""

    def test_map_covers_the_chain(self):
        mapping = dispatch_kind_handlers()
        # The survey census counts 671 control kinds; the chain's own
        # branches cover the dispatchable set.
        self.assertGreater(len(mapping), 400)
        self.assertEqual(mapping["wisdom"], "_control_wisdom")
        self.assertEqual(mapping["wis"], "_control_wisdom")
        self.assertEqual(mapping["ping"], "_control_ping")

    def test_handlers_resolve_to_live_callables(self):
        self.assertTrue(callable(resolve_handler("_control_wisdom")))
        self.assertTrue(callable(resolve_handler("_control_ping")))
        self.assertIsNone(resolve_handler(""))
        self.assertIsNone(resolve_handler("_control_no_such_handler"))


class ClassificationTests(unittest.TestCase):
    """The gate classifies from the live code, never a pasted table."""

    def test_brain_admin_exempt(self):
        for kind in sorted(BRAIN_ADMIN_KINDS):
            decision = classify_command(kind)
            self.assertEqual(decision.mode, "brain_admin", kind)

    def test_brain_adjacent_passes_through(self):
        for kind in sorted(BRAIN_ADJACENT_KINDS):
            decision = classify_command(kind)
            self.assertEqual(decision.mode, "brain_adjacent", kind)

    def test_wisdom_needs_brain_by_rule_4(self):
        handler = resolve_handler(dispatch_kind_handlers()["wisdom"])
        decision = classify_command("wisdom", handler)
        self.assertEqual(decision.mode, "needs_brain")
        self.assertIn("rule 4", decision.reason)

    def test_standalone_handler_needs_no_brain(self):
        handler = resolve_handler(dispatch_kind_handlers()["ping"])
        decision = classify_command("ping", handler)
        self.assertEqual(decision.mode, "standalone")

    def test_synthetic_model_calling_handler_needs_brain(self):
        from nomorals.llm.brain import brain_for

        def _handler_with_model_call(self, tail):
            brain = brain_for(None)
            return brain.chat("hi")

        decision = classify_command("synthetic", _handler_with_model_call)
        self.assertEqual(decision.mode, "needs_brain")
        # brain_for(...) alone only constructs a Brain — the consult
        # is the .chat(...) on it.
        self.assertIn("brain.chat", decision.reason)

    def test_unknown_kind_is_standalone(self):
        decision = classify_command("no_such_kind_xyz")
        self.assertEqual(decision.mode, "standalone")


class GateTests(unittest.TestCase):
    """The gate itself makes zero model calls."""

    def test_gate_is_noop_for_standalone(self):
        router = CountingRouter(["groq"])
        ctx = _ctx(router)
        decision = consult_brain("ping", object(), ctx)
        self.assertEqual(decision.mode, "standalone")
        self.assertEqual(router.chat_calls, 0)
        self.assertEqual(router.describe_calls, 0)
        # Recorded on the context for the handler to read.
        self.assertIs(ctx.extras["brain_gate"], decision)

    def test_gate_records_needs_brain_decision(self):
        router = CountingRouter(["groq"])
        ctx = _ctx(router)
        decision = consult_brain("wisdom", object(), ctx)
        self.assertEqual(decision.mode, "needs_brain")
        self.assertTrue(decision.brain_available)
        self.assertFalse(decision.hold)
        self.assertEqual(router.chat_calls, 0)


class MockTests(unittest.TestCase):
    """A mock-only router is no brain."""

    def test_mock_only_is_no_brain(self):
        ctx = _ctx(CountingRouter(["mock"]))
        self.assertTrue(model_is_mock(ctx))
        decision = consult_brain("wisdom", object(), ctx)
        self.assertFalse(decision.brain_available)

    def test_no_router_is_no_brain(self):
        ctx = _ctx(None)
        self.assertTrue(model_is_mock(ctx))

    def test_real_provider_is_a_brain(self):
        ctx = _ctx(CountingRouter(["groq", "mock"]))
        self.assertFalse(model_is_mock(ctx))
        decision = consult_brain("wisdom", object(), ctx)
        self.assertTrue(decision.brain_available)

    def test_no_model_note_names_what_is_missing(self):
        note = no_model_note("wisdom")
        self.assertIn("no model is up", note)
        self.assertIn("undigested", note)
        self.assertNotIn("Acknowledged", note)

    def test_hold_switch_flips_the_decision(self):
        # The one named switch: flip it and the gate holds instead of
        # answering. Restored afterwards — the shipped value is "answer".
        ctx = _ctx(CountingRouter(["mock"]))
        with patch.object(bd, "NO_MODEL_BEHAVIOUR", "hold"):
            decision = consult_brain("wisdom", object(), ctx)
            self.assertTrue(decision.hold)
        ctx2 = _ctx(CountingRouter(["mock"]))
        decision2 = consult_brain("wisdom", object(), ctx2)
        self.assertFalse(decision2.hold)
        self.assertEqual(bd.NO_MODEL_BEHAVIOUR, "answer")


class DigestTests(unittest.TestCase):
    """The digest pass: the brain digests, the raw line never lands."""

    def _passages(self):
        return [
            _passage("The Kybalion", "Ch. 1",
                     "The lips of wisdom are closed, except to the ears "
                     "of Understanding."),
            _passage("Tao Te Ching", "Ch. 2",
                     "Being and non-being create each other."),
        ]

    def test_digest_consults_the_loop_and_returns_its_answer(self):
        brain = ScriptedBrain([
            "Wisdom is heard only by those ready for it — being and "
            "non-being shape each other. [The Kybalion — Ch. 1]",
        ])
        chat = SimpleNamespace(platform="telegram", key="telegram:1")
        out = digest_passages(brain, chat, question="what is wisdom?",
                              passages=self._passages())
        self.assertEqual(len(brain.calls), 1)
        self.assertIn("what is wisdom?", brain.calls[0]["text"])
        self.assertEqual(len(brain.calls[0]["context_lines"]), 2)
        self.assertIsNotNone(out)
        self.assertIn("ready for it", out)

    def test_digest_output_contains_no_verbatim_raw_line(self):
        brain = ScriptedBrain([
            "The teaching is that understanding opens the lips of "
            "wisdom, and opposites create each other.",
        ])
        chat = SimpleNamespace(platform="telegram", key="telegram:1")
        out = digest_passages(brain, chat, question="what is wisdom?",
                              passages=self._passages())
        self.assertIsNotNone(out)
        self.assertFalse(contains_verbatim(
            out, [p.snippet for p in self._passages()]))

    def test_verbatim_quote_is_retried_then_refused(self):
        quoted = ("The lips of wisdom are closed, except to the ears "
                  "of Understanding.")
        brain = ScriptedBrain([quoted, quoted])
        chat = SimpleNamespace(platform="telegram", key="telegram:1")
        out = digest_passages(brain, chat, question="what is wisdom?",
                              passages=self._passages())
        self.assertIsNone(out)
        self.assertEqual(len(brain.calls), 2)
        # The retry is stricter, not the same prompt again.
        self.assertIn("STRICT", brain.calls[1]["text"])

    def test_contains_verbatim(self):
        snippet = ("The lips of wisdom are closed, except to the ears "
                   "of Understanding.")
        self.assertTrue(contains_verbatim(
            "As it says: " + snippet, [snippet]))
        self.assertFalse(contains_verbatim(
            "Wisdom opens only to understanding.", [snippet]))
        self.assertFalse(contains_verbatim("", [snippet]))

    def test_digest_with_no_brain_returns_none(self):
        chat = SimpleNamespace(platform="telegram", key="telegram:1")
        out = digest_passages(None, chat, question="what is wisdom?",
                              passages=self._passages())
        self.assertIsNone(out)

    def test_digest_with_no_passages_returns_none(self):
        brain = ScriptedBrain(["anything"])
        chat = SimpleNamespace(platform="telegram", key="telegram:1")
        out = digest_passages(brain, chat, question="what is wisdom?",
                              passages=[])
        self.assertIsNone(out)
        self.assertEqual(len(brain.calls), 0)


class WisdomAskTests(unittest.TestCase):
    """The /wisdom ask seam end to end (no model, no network)."""

    def _keeper(self, passages):
        keeper = SimpleNamespace()
        keeper.status = lambda: {"corpus": {"ingested": 2}}
        keeper.ask = lambda query, top=5: SimpleNamespace(
            synthesis="SYNTHESIS STUB", passages=passages)
        return keeper

    def _runtime(self, ctx, brain=None):
        from nomorals.agents.partner.runtime_wisdom import RuntimeWisdomMixin
        inst = object.__new__(RuntimeWisdomMixin)
        inst.context = ctx
        inst.brain = brain
        # The real _send_long_checked (runtime.py) takes keyword-only
        # title/frame_title (and more) — the ask seam passes
        # title="wisdom", frame_title="wisdom" — so the stub must
        # accept **kwargs or the seam dies with a TypeError here.
        inst._send_long_checked = lambda platform, chat, text, **kwargs: text
        return inst

    def test_no_model_gives_deterministic_part_plus_honest_note(self):
        passages = [
            _passage("The Kybalion", "Ch. 1",
                     "The lips of wisdom are closed, except to the ears "
                     "of Understanding."),
        ]
        ctx = _ctx(CountingRouter(["mock"]))
        rt = self._runtime(ctx)
        out = rt._control_wisdom_ask(
            self._keeper(passages), "what is wisdom?",
            SimpleNamespace(platform="telegram"), is_owner=True)
        # Deterministic part: the stub + the passage itself.
        self.assertIn("SYNTHESIS STUB", out)
        self.assertIn("The lips of wisdom are closed", out)
        # Honest note, never a composed answer, never mock text.
        self.assertIn("no model is up", out)
        self.assertIn("undigested", out)
        self.assertNotIn("Acknowledged", out)

    def test_brain_up_digests_and_replaces_the_stub(self):
        passages = [
            _passage("The Kybalion", "Ch. 1",
                     "The lips of wisdom are closed, except to the ears "
                     "of Understanding."),
        ]
        ctx = _ctx(CountingRouter(["groq"]))
        brain = ScriptedBrain([
            "Wisdom is heard only by those ready for it. "
            "[The Kybalion — Ch. 1]",
        ])
        rt = self._runtime(ctx, brain=brain)
        out = rt._control_wisdom_ask(
            self._keeper(passages), "what is wisdom?",
            SimpleNamespace(platform="telegram"), is_owner=True)
        self.assertNotIn("SYNTHESIS STUB", out)
        self.assertIn("ready for it", out)
        # Provenance stays: the passage is cited, not hidden.
        self.assertIn("The Kybalion", out)
        self.assertNotIn("no model is up", out)

    def test_empty_corpus_is_unchanged(self):
        ctx = _ctx(CountingRouter(["mock"]))
        rt = self._runtime(ctx)
        keeper = SimpleNamespace()
        keeper.status = lambda: {"corpus": {}}
        keeper.ask = lambda query, top=5: SimpleNamespace(
            synthesis="SYNTHESIS STUB", passages=[])
        out = rt._control_wisdom_ask(
            keeper, "what is breath",
            SimpleNamespace(platform="telegram"), is_owner=True)
        self.assertIn("corpus is empty", out)
        self.assertNotIn("no model is up", out)

    def test_bare_mixin_still_answers(self):
        # test_partner_failures_144 calls _control_wisdom_ask on a bare
        # mixin with no context/brain and empty passages — the seam
        # must not crash it.
        from nomorals.agents.partner.runtime_wisdom import RuntimeWisdomMixin
        keeper = SimpleNamespace()
        keeper.status = lambda: (_ for _ in ()).throw(
            RuntimeError("corpus unreadable"))
        keeper.ask = lambda query, top=5: SimpleNamespace(
            synthesis="SYN", passages=[])
        inst = object.__new__(RuntimeWisdomMixin)
        # Same **kwargs stub as _runtime above: the real
        # _send_long_checked takes keyword-only title/frame_title.
        inst._send_long_checked = lambda platform, chat, text, **kwargs: text
        out = inst._control_wisdom_ask(
            keeper, "when was the earth created?",
            SimpleNamespace(platform="telegram"))
        self.assertIn("SYN", out)


if __name__ == "__main__":
    unittest.main()
