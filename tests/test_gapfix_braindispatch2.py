"""Brain-in-front-of-dispatch, slice 2 (gapfix173).

Closes the slice-1 §8 known gaps so the live classifier stops
failing open. All offline: the live probes read the real
implementations (never execute them); the mechanism tests use
synthetic functions the walker reads but never runs.

Failing-first: this file imports slice-2 names (classify_subverb,
LIVE_SESSION_KINDS, _fn_model_backed_branch, _verb_branches,
_tool_call_names_in_tree) that do not exist on the slice-1 base
b46dc7de, so it collection-errors there and passes on the lane.
"""
from __future__ import annotations

import ast
import inspect
import textwrap
import unittest

from nomorals.agents.partner.brain_dispatch import (
    LIVE_SESSION_KINDS,
    classify_command,
    classify_subverb,
    dispatch_kind_handlers,
    resolve_handler,
)
from nomorals.llm.brain import brain_for
from nomorals.tools.registry import (
    ToolRegistry,
    _fn_model_backed,
    _fn_model_backed_branch,
    _tool_call_names_in_tree,
    _verb_branches,
)
from tests.registry_census import TOOL_CENSUS

#: One built registry, shared by the live tests that need rule 3
#: (tool-name dispatch resolves through it). register_builtins +
#: derivation takes minutes on this box; rebuilding it per test
#: would make the file unusably slow. Read-only after build.
_SHARED_REGISTRY: ToolRegistry | None = None


def _shared_registry() -> ToolRegistry:
    global _SHARED_REGISTRY
    if _SHARED_REGISTRY is None:
        _SHARED_REGISTRY = ToolRegistry()
        _SHARED_REGISTRY.register_builtins()
    return _SHARED_REGISTRY


def _handler(kind: str):
    return resolve_handler(dispatch_kind_handlers()[kind])


# ── Synthetic helpers (read by the walker, never executed) ──────────

def _synthetic_model_call():
    brain = brain_for(None)
    return brain.chat("hi")


def _synthetic_pure():
    return "pure"


class _ModelEngine:
    # The model call is inline here (not a call to a module-level
    # helper): the walker descends only into nomorals code, so a
    # module-level helper in this test file would be gated out and
    # the mechanism under test would never be reached.
    def run(self):
        brain = brain_for(None)
        return brain.chat("hi")


class _PureEngine:
    def run(self):
        return _synthetic_pure()


class _HolderWithEngine:
    def _engine(self):
        return _ModelEngine()

    def handle(self):
        engine = self._engine()
        return engine.run()


class _PureHolderWithEngine:
    def _engine(self):
        return _PureEngine()

    def handle(self):
        engine = self._engine()
        return engine.run()


def _model_factory():
    def _call(prompt):
        brain = brain_for(None)
        return brain.chat(prompt)
    return _call


def _pure_factory():
    def _call(prompt):
        return "pure: " + prompt
    return _call


class _Organ:
    def answer(self, llm_fn=None):
        return llm_fn("q") if llm_fn else ""


class _FactoryHolder:
    def __init__(self):
        self._organ = _Organ()

    def handle(self):
        return self._organ.answer(llm_fn=_model_factory())


class _PureFactoryHolder:
    def __init__(self):
        self._organ = _Organ()

    def handle(self):
        return self._organ.answer(llm_fn=_pure_factory())


class _Chain:
    """A 7-method chain ending in a model call, as methods so the
    method-precise descent (which is not module-gated) follows it.
    hop1 -> ... -> hop7 -> _model: _model lands at depth 0 from hop1
    (found by the direct check) at the depth-7 default (slice 3 /
    F3, gapfix174); at the old depth-6 default it landed at depth -1
    from hop1 (cut) and at depth 0 from hop2 (found).
    """

    def hop1(self):
        return self.hop2()

    def hop2(self):
        return self.hop3()

    def hop3(self):
        return self.hop4()

    def hop4(self):
        return self.hop5()

    def hop5(self):
        return self.hop6()

    def hop6(self):
        return self.hop7()

    def hop7(self):
        return self._model()

    def _model(self):
        brain = brain_for(None)
        return brain.chat("hi")


def _dispatch_literal(self):
    tools.call("vision_describe")  # noqa: F821


def _dispatch_variable(self):
    name = "vision_describe"
    tools.call(name)  # noqa: F821


def _dispatch_ifexp(self, flag):
    name = "vision_describe" if flag else "vision_screen"
    tools.call(name)  # noqa: F821


def _dispatch_param(self, name):
    tools.call(name)  # noqa: F821


def _names_of(fn) -> set[str]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    return _tool_call_names_in_tree(tree)


class ReturnValueTests(unittest.TestCase):
    """Gap 1: model use via a returned engine/tracker is followed."""

    def test_returned_engine_model_call_is_followed(self):
        backed, _ = _fn_model_backed(
            _HolderWithEngine.handle, self_cls=_HolderWithEngine)
        self.assertTrue(backed)

    def test_returned_pure_engine_stays_standalone(self):
        backed, _ = _fn_model_backed(
            _PureHolderWithEngine.handle, self_cls=_PureHolderWithEngine)
        self.assertFalse(backed)

    def test_arena_needs_brain_via_game_engine(self):
        # _control_arena -> _game_engine() -> Arena.run_cycle ->
        # _research -> brain_for().chat(). Slice-1 fail-open, fixed.
        decision = classify_command(
            "arena", _handler("arena"), registry=_shared_registry())
        self.assertEqual(decision.mode, "needs_brain")

    def test_arena_research_needs_brain_via_tool(self):
        # tools.call("arena_researcher") — a needs-brain tool at
        # depth 6 (the 6-hop tick -> ResearchSwarm chain).
        decision = classify_command(
            "arena-research", _handler("arena-research"),
            registry=_shared_registry())
        self.assertEqual(decision.mode, "needs_brain")

    def test_searchhist_searchleads_are_genuinely_model_free(self):
        # Census says NEEDS-BRAIN; the live read says otherwise and
        # the live read is right: SearchEngine.leads() is web_search
        # (standalone) + curate (pure ranking) + DB writes, and
        # history() is pure DB reads. Census over-classification,
        # adjudicated honestly — NOT forced to flip.
        for kind in ("searchhist", "searchleads"):
            decision = classify_command(
                kind, _handler(kind), registry=_shared_registry())
            self.assertEqual(decision.mode, "standalone", kind)

    def test_checkpoint_rewind_stay_standalone(self):
        # Method-precise constraint from slice 1: checkpoint/rewind
        # are pure state operations on CodingAgent, never the model.
        for kind in ("checkpoint", "rewind"):
            decision = classify_command(
                kind, _handler(kind), registry=_shared_registry())
            self.assertEqual(decision.mode, "standalone", kind)


class FactoryClosureTests(unittest.TestCase):
    """Gap 2: a factory-returned closure is tracked to its caller."""

    def test_factory_closure_passed_onward_needs_brain(self):
        # _model_factory returns a closure that calls the model;
        # passing it as llm_fn to the organ that calls it is the
        # consult. The __init__ attribute organ is gap 4's half.
        backed, ev = _fn_model_backed(
            _FactoryHolder.handle, self_cls=_FactoryHolder)
        self.assertTrue(backed)
        self.assertIn("model-backed callback", ev)

    def test_pure_factory_closure_stays_standalone(self):
        backed, _ = _fn_model_backed(
            _PureFactoryHolder.handle, self_cls=_PureFactoryHolder)
        self.assertFalse(backed)

    def test_devask_needs_brain_via_llm_factory(self):
        # _control_devask passes llm_fn=_llm_from_context(context)
        # (a factory returning a router.complete closure) to
        # answer_dev_question, which calls it.
        decision = classify_command(
            "devask", _handler("devask"), registry=_shared_registry())
        self.assertEqual(decision.mode, "needs_brain")

    def test_ideas_needs_brain_via_expand_factory(self):
        # The develop verb passes expand_fn=make_brain_expand_fn(...)
        # (a factory returning a brain_for().complete closure) to
        # IdeaDevelopment.develop, which calls it.
        decision = classify_command(
            "ideas", _handler("ideas"), registry=_shared_registry())
        self.assertEqual(decision.mode, "needs_brain")


class VariableDispatchTests(unittest.TestCase):
    """Gap 3: tools.call(name) resolves where statically possible."""

    def test_literal_name(self):
        self.assertEqual(_names_of(_dispatch_literal),
                         {"vision_describe"})

    def test_literal_assignment(self):
        self.assertEqual(_names_of(_dispatch_variable),
                         {"vision_describe"})

    def test_ifexp_of_literals(self):
        self.assertEqual(_names_of(_dispatch_ifexp),
                         {"vision_describe", "vision_screen"})

    def test_bare_parameter_is_not_guessed(self):
        # A parameter with no default is genuinely not determinable
        # in the function alone — it resolves to nothing, never a
        # guessed name.
        self.assertEqual(_names_of(_dispatch_param), set())

    def test_sec_resolves_its_replay_names(self):
        handler = _handler("sec")
        names = _names_of(handler)
        self.assertIn("replay_run", names)
        self.assertIn("replay_diagnose", names)

    def test_sec_stays_standalone(self):
        # Census STANDALONE; the resolved tools are all standalone.
        decision = classify_command(
            "sec", _handler("sec"), registry=_shared_registry())
        self.assertEqual(decision.mode, "standalone")


class AttributeCollaboratorTests(unittest.TestCase):
    """Gap 4: self._x set in __init__ resolves to the held organ."""

    def test_init_attribute_organ_is_resolved(self):
        # _FactoryHolder.__init__ sets self._organ = _Organ(); the
        # handle() call self._organ.answer(...) resolves through it.
        # (The factory half is what makes this one needs-brain.)
        backed, _ = _fn_model_backed(
            _FactoryHolder.handle, self_cls=_FactoryHolder)
        self.assertTrue(backed)

    def test_init_attribute_pure_organ_stays_standalone(self):
        backed, _ = _fn_model_backed(
            _PureFactoryHolder.handle, self_cls=_PureFactoryHolder)
        self.assertFalse(backed)


class SubVerbTests(unittest.TestCase):
    """Gap 5: GENERIC handlers classify per sub-verb."""

    def _sub(self, kind, verb):
        return classify_subverb(kind, verb, _handler(kind),
                                registry=_shared_registry())

    def test_game_branches(self):
        self.assertEqual(_verb_branches(_handler("game"))[1].keys()
                         & {"move", "list", "math", "*"},
                         {"move", "list", "math", "*"})

    def test_game_move_needs_brain(self):
        # move -> move_fenced -> _move_inner -> drain -> announce ->
        # narrate -> _ask_narration -> the injected suggest callback.
        # Slice-1 fail-open: the chain is 8 hops and died at the
        # depth-0 pre-pass until the early return was removed.
        decision = self._sub("game", "move")
        self.assertEqual(decision.mode, "needs_brain")

    def test_game_resign_needs_brain_via_move(self):
        decision = self._sub("game", "resign")
        self.assertEqual(decision.mode, "needs_brain")

    def test_game_list_math_standalone(self):
        for verb in ("list", "math", "", "stats", "balance"):
            decision = self._sub("game", verb)
            self.assertEqual(decision.mode, "standalone", verb)

    def test_game_name_start_needs_brain(self):
        # A game name takes the runtime-set branch (fail-closed):
        # starting a game runs AI turns through runtime registries
        # (self.games / self.seat_deciders) the static walk cannot
        # resolve, so the branch cannot be cleared.
        for verb in ("trivia", "hangman", "slots"):
            decision = self._sub("game", verb)
            self.assertEqual(decision.mode, "needs_brain", verb)

    def test_game_unknown_verb_fail_closed(self):
        decision = self._sub("game", "not_a_real_verb_xyz")
        self.assertEqual(decision.mode, "needs_brain")

    def test_hub_song_needs_brain(self):
        decision = self._sub("hub", "song")
        self.assertEqual(decision.mode, "needs_brain")

    def test_hub_video_status_standalone(self):
        for verb in ("video", "status"):
            decision = self._sub("hub", verb)
            self.assertEqual(decision.mode, "standalone", verb)

    def test_hub_unknown_verb_takes_podcast_tail(self):
        # An unknown hub action takes the else tail (podcast):
        # _podcast_transcribe -> _summarize -> brain.chat.
        decision = self._sub("hub", "not_a_real_verb_xyz")
        self.assertEqual(decision.mode, "needs_brain")

    def test_whole_handler_game_still_needs_brain(self):
        # The gate itself still takes kind only; the whole-handler
        # verdict is needs-brain (engine construction wires the
        # brain callbacks), so no verb runs ungated.
        decision = classify_command(
            "game", _handler("game"), registry=_shared_registry())
        self.assertEqual(decision.mode, "needs_brain")


class DepthTests(unittest.TestCase):
    """Gap 6: the depth bound is 6, measured — and it binds."""

    def test_default_depth_is_seven(self):
        # Slice 3 (F3, gapfix174) moves the default 6 -> 7: the
        # depth-7 diag (braindispatch3-verify/diag_depth78.py) derives
        # the whole registry at 6, 7 and 8 — depth 7 flips exactly one
        # tool (dj, whose TOOL chain is 7 hops) and depth 8 flips
        # nothing more, so 7 is the exact bound.
        self.assertEqual(_fn_model_backed.__kwdefaults__["depth"], 7)

    def test_six_hop_chain_is_found(self):
        # hop2 -> hop3 -> hop4 -> hop5 -> hop6 -> hop7 -> _model:
        # the model method lands at depth 0, where the direct check
        # still fires.
        backed, _ = _fn_model_backed(_Chain.hop2, self_cls=_Chain)
        self.assertTrue(backed)

    def test_seven_hop_chain_is_found(self):
        # Slice 3 (F3, gapfix174): the default is 7 now, so the
        # 7-hop chain is found — _model lands at depth 0 from hop1.
        # The bound is still real, not a knob turned until everything
        # flips: at the old depth 6 the same chain is still cut.
        backed, _ = _fn_model_backed(_Chain.hop1, self_cls=_Chain)
        self.assertTrue(backed)
        backed6, _ = _fn_model_backed(_Chain.hop1, self_cls=_Chain,
                                      depth=6)
        self.assertFalse(backed6)

    def test_dj_needs_brain_thirteenth_true_positive(self):
        # _control_dj -> DJ.build_show -> MusicCreator.compose ->
        # _lyrics_for -> _model_lyrics -> brain_for().chat(). The
        # census says STANDALONE; the census is a human depth-1
        # miss (a DJ show composes model-written lyrics).
        decision = classify_command(
            "dj", _handler("dj"), registry=_shared_registry())
        self.assertEqual(decision.mode, "needs_brain")


class LiveSessionTests(unittest.TestCase):
    """Gap 7: the brain's live session is needs-brain by rule."""

    def test_videocall_in_live_session_kinds(self):
        self.assertIn("videocall", LIVE_SESSION_KINDS)

    def test_videocall_needs_brain_by_live_session_rule(self):
        decision = classify_command(
            "videocall", _handler("videocall"),
            registry=_shared_registry())
        self.assertEqual(decision.mode, "needs_brain")
        self.assertIn("live video session", decision.reason)

    def test_videocall_handler_itself_has_no_model_call(self):
        # The set is the reason, not the code: the handler only
        # forwards to video_live_* session tools, which are
        # infrastructure, not model-backed. The live session IS the
        # brain's work — that is the rule, named, not silent.
        backed, _ = _fn_model_backed(_handler("videocall"))
        self.assertFalse(backed)

    def test_video_live_tools_are_standalone(self):
        registry = _shared_registry()
        for name in ("video_live_start", "video_live_status",
                     "video_live_end", "video_live_snapshot"):
            self.assertFalse(registry.derived_needs_brain(name), name)


class DepthZeroPrePassTests(unittest.TestCase):
    """The depth-0 terminal-evidence pre-pass (regression tests).

    _fn_model_backed used to return False at depth <= 0 before the
    walk ever ran, so the pre-pass (a constructor-injected callback
    call IS the consult) never fired and the game move chain died
    at GameMaster._ask_narration.
    """

    def test_ask_narration_at_depth_zero_with_bindings(self):
        from nomorals.games.gamemaster import GameMaster

        bindings = {("nomorals.games.gamemaster.GameMaster",
                     "_narration_suggest"): "backed"}
        backed, ev = _fn_model_backed(
            GameMaster._ask_narration, depth=0, self_cls=GameMaster,
            bindings=bindings)
        self.assertTrue(backed)
        self.assertIn("_narration_suggest", ev)

    def test_narrate_at_depth_zero_via_lookahead(self):
        from nomorals.games.gamemaster import GameMaster

        bindings = {("nomorals.games.gamemaster.GameMaster",
                     "_narration_suggest"): "backed"}
        backed, _ = _fn_model_backed(
            GameMaster.narrate, depth=0, self_cls=GameMaster,
            bindings=bindings)
        self.assertTrue(backed)

    def test_ask_narration_at_depth_zero_without_bindings(self):
        # No bindings, no callback — the pre-pass must not invent
        # one. The method is standalone on its own.
        from nomorals.games.gamemaster import GameMaster

        backed, _ = _fn_model_backed(
            GameMaster._ask_narration, depth=0, self_cls=GameMaster,
            bindings={})
        self.assertFalse(backed)


class CensusSampleTests(unittest.TestCase):
    """The slice-1 true positives stay, and the count pin holds."""

    def test_slice1_true_positives_stay_needs_brain(self):
        # The 12 S→N true positives from slice 1 §6: the census's
        # human depth-1 read missed a real method-precise chain.
        registry = _shared_registry()
        for kind in ("apk", "director", "exec", "fix", "money",
                     "music", "novel", "readpaper", "research",
                     "think", "video", "workflow"):
            decision = classify_command(
                kind, _handler(kind), registry=registry)
            self.assertEqual(decision.mode, "needs_brain", kind)

    def test_registry_stays_matches_census(self):
        # Pin tracks the slice-1 ship base (b46dc7de, 2026-11-29).
        # The count moves when tools are added, never because of
        # the derivation itself — 812 -> 813 in slice 3 (F3,
        # gapfix174), which adds the run_command bridge tool.
        self.assertEqual(len(_shared_registry()._tools), TOOL_CENSUS)

    def test_branch_function_returns_none_without_branch_or_else(self):
        # A verb with no branch and no else has no path to analyze
        # — the caller fail-closes (classify_subverb returns
        # needs_brain for None).
        self.assertIsNone(_fn_model_backed_branch(_synthetic_pure,
                                                      "x"))


if __name__ == "__main__":
    unittest.main()
