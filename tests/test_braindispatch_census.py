"""Braindispatch slice 5 (F5) — the census as a CI check.

This file IS the F5 CI gate (spec SURVEY.md §7): it reproduces the
§3 census from the live derivation and pins it, so a stale flag fails
the build — a new model-backed organ cannot land unflagged, and a
walker regression cannot silently flip a kind back to STANDALONE.

What it pins (from the live registry + live chain map, never from a
stale copy):

* The kind census — every one of the 435 rows in
  ``tests/fixtures/braindispatch/census_kinds_v4.csv`` (the v3
  census with the pulse row corrected to NEEDS-BRAIN — see
  :class:`PulseCorrectionTests`): 392 matched, and the mismatch
  set is EXACTLY the 43 named misses in :data:`PINNED_MISSES`.
  A new mismatch — or a missing old one — fails. The counts alone
  would not catch a fix and a break cancelling out; the set does.
* The job census — the F4 pin (6 needs-brain of the 19 named job
  tools), so a job tool's flag cannot flip without the census
  moving with it.
* The pulse correction — the kind now derives NEEDS-BRAIN and
  agrees with the tool, and the ``/pulse`` slash path consults
  the brain.
* The walker fix itself — ``_dedent_source`` parses a function
  whose docstring carries a column-0 line, where
  ``textwrap.dedent`` fails and the walker used to report
  "source-unparseable" (STANDALONE by silent default).

The comparison is proven live, not vacuous:
:func:`test_tampered_expectation_is_caught` flips one pinned
expectation and asserts the check reports exactly that mismatch.

Cost: one registry build per process (shared module-level, warm
via the F3 disk cache in CI — see ``.github/workflows/shared-ci.yml``,
"Restore needs-brain derivation cache"); the classification reuses
the process-wide walker cache, so the 435 rows cost the one build.
"""
# mypy: ignore-errors

from __future__ import annotations

import ast
import csv
import inspect
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace

from nomorals.agents.partner import brain_dispatch as bd
from nomorals.llm.brain import brain_for
from nomorals.tools.registry import (
    ToolRegistry,
    _dedent_source,
    _fn_model_backed,
    _verb_branches,
)
from tests.registry_census import NEEDS_BRAIN_CENSUS, TOOL_CENSUS

CENSUS_CSV = (Path(__file__).resolve().parent / "fixtures"
              / "braindispatch" / "census_kinds_v4.csv")

MODE_TO_CLASS = {
    "standalone": "STANDALONE",
    "needs_brain": "NEEDS-BRAIN",
    "brain_adjacent": "BRAIN-ADJACENT",
    "brain_admin": "STANDALONE",  # exempt by construction; reads STANDALONE
}

#: Hand-adjudicated sub-verb expectations (slice-2 diagnosis, carried
#: verbatim from ~/workspace/braindispatch4-verify/reproduce_census.py):
#: game needs-brain: the verbs whose branch reaches the brain — move /
#: resign via the DM narration drain; accept/invite/pvp/quit/relay/table
#: via the engine/relay construction (which wires the model-backed
#: suggest callback); game-name starts via the runtime-set branch (AI
#: turns at start through runtime registries); unknown fail-closed.
#: Everything else is engine state / DB / relay reads. hub needs-brain:
#: song (model-written lyrics) and unknown (the else tail is the
#: podcast path).
#: Slice-12 adjudication: quiz and reclaim join the needs-brain set —
#: measured live, both reach the brain through the same engine
#: construction (quiz via _control_quiz → _game_engine →
#: _game_table_sink → register_with_engine's model-backed callback;
#: reclaim via GameEngine.reclaim → _finish → _drain_dm_feed →
#: GameMaster.narrate → _ask_narration → the constructor-injected
#: narration/dm suggest callbacks → brain_for(...).chat(...)).
#: Slice-43 adjudication: league and jam join on the same evidence —
#: measured live with _fn_model_backed, both reach the brain through
#: the engine construction: _control_jam → _game_engine →
#: _game_table_sink → _game_suggest (direct brain_for(...).chat(...));
#: _control_league → _control_film_league → _game_engine → the same
#: chain (and register_with_engine's model-backed closure). The math
#: leg of league (_control_math) is standalone on its own, but the
#: census classifies per verb and the film leg reaches the brain, so
#: the verb is NEEDS-BRAIN — the same granularity as move/quiz.
GAME_NEEDS_BRAIN = {"accept", "invite", "jam", "league", "move", "pvp",
                    "quit", "quiz", "reclaim", "relay", "resign",
                    "table"}
GAME_NAMES = ("trivia", "hangman", "slots")
UNKNOWN_VERB = "not_a_real_verb_xyz"
HUB_NEEDS_BRAIN = {"song"}

#: The 40 known walker-vs-census disagreements (kind, census class,
#: live class), measured on the F4 ship base (378/418) and unchanged
#: by the F5 walker fix — the fix moves the pulse ROW (STANDALONE ->
#: NEEDS-BRAIN in the v4 CSV), not the miss set: pulse matched
#: STANDALONE/STANDALONE before and matches NEEDS-BRAIN/NEEDS-BRAIN
#: now. 37 are S->N (the walker is MORE sensitive than the human
#: depth-1 census — real chains the census missed); 6 are N->S
#: (checkpoint/checkpoints/rewind/searchhist/searchleads/gtrip —
#: adjudicated STANDALONE per the §4 method-precise rule, the
#: census's NEEDS-BRAIN is the over-classification).
#: Wave-14M note (2026-12-22): one census run taken while other
#: wave-14 workers were still editing the tree derived inbox and
#: money STANDALONE; on the settled tree both derive NEEDS-BRAIN
#: again (inbox -> control_email -> draft_reply llm.complete;
#: money -> handle_money_command -> GigApplier brain_for), so
#: the original miss set stands — matched 392.
PINNED_MISSES = frozenset({
    ("apk", "STANDALONE", "NEEDS-BRAIN"),
    ("browser", "STANDALONE", "NEEDS-BRAIN"),
    ("charagent", "STANDALONE", "NEEDS-BRAIN"),
    ("checkpoint", "NEEDS-BRAIN", "STANDALONE"),
    ("checkpoints", "NEEDS-BRAIN", "STANDALONE"),
    ("daily", "STANDALONE", "NEEDS-BRAIN"),
    ("day", "STANDALONE", "NEEDS-BRAIN"),
    ("director", "STANDALONE", "NEEDS-BRAIN"),
    ("dj", "STANDALONE", "NEEDS-BRAIN"),
    ("dm", "STANDALONE", "NEEDS-BRAIN"),
    ("engage", "STANDALONE", "NEEDS-BRAIN"),
    ("exec", "STANDALONE", "NEEDS-BRAIN"),
    ("explain", "STANDALONE", "NEEDS-BRAIN"),
    ("fix", "STANDALONE", "NEEDS-BRAIN"),
    ("gift", "STANDALONE", "NEEDS-BRAIN"),
    ("game/tournament", "STANDALONE", "NEEDS-BRAIN"),
    ("gtrip", "NEEDS-BRAIN", "STANDALONE"),
    ("level", "STANDALONE", "NEEDS-BRAIN"),
    ("mastery", "STANDALONE", "NEEDS-BRAIN"),
    ("mission", "STANDALONE", "NEEDS-BRAIN"),
    ("money", "STANDALONE", "NEEDS-BRAIN"),
    ("music", "STANDALONE", "NEEDS-BRAIN"),
    ("novel", "STANDALONE", "NEEDS-BRAIN"),
    ("npc", "STANDALONE", "NEEDS-BRAIN"),
    ("predict", "STANDALONE", "NEEDS-BRAIN"),
    ("game/pledges", "STANDALONE", "NEEDS-BRAIN"),
    ("readpaper", "STANDALONE", "NEEDS-BRAIN"),
    ("regex", "STANDALONE", "NEEDS-BRAIN"),
    ("repurpose", "STANDALONE", "NEEDS-BRAIN"),
    ("research", "STANDALONE", "NEEDS-BRAIN"),
    ("rewind", "NEEDS-BRAIN", "STANDALONE"),
    ("searchhist", "NEEDS-BRAIN", "STANDALONE"),
    ("searchleads", "NEEDS-BRAIN", "STANDALONE"),
    # Wave-14 reconciler re-pin (measured live 2026-12-22): /scene
    # 3d reaches tools.vision.describe through _control_scene's
    # vision_describe closure — a real model-backed chain the
    # human census classed STANDALONE. Walker is right; recorded
    # as a miss, not hidden.
    ("scene", "STANDALONE", "NEEDS-BRAIN"),
    ("skill", "STANDALONE", "NEEDS-BRAIN"),
    ("stats", "STANDALONE", "NEEDS-BRAIN"),
    ("think", "STANDALONE", "NEEDS-BRAIN"),
    ("title", "STANDALONE", "NEEDS-BRAIN"),
    ("triage", "STANDALONE", "NEEDS-BRAIN"),
    ("trial", "STANDALONE", "NEEDS-BRAIN"),
    ("upgrade", "STANDALONE", "NEEDS-BRAIN"),
    ("video", "STANDALONE", "NEEDS-BRAIN"),
    ("workflow", "STANDALONE", "NEEDS-BRAIN"),
})

#: The F4 job census (6 needs-brain of the 19 named job tools),
#: duplicated here deliberately: this file is the CI check, so it
#: must fail if a job tool's flag flips even if the F4 file moves.
JOB_NEEDS_BRAIN = ("pulse", "motivation", "improve", "autonomy",
                   "arena_researcher", "day")
JOB_STANDALONE = ("briefing", "research_organ_tick",
                  "wisdom_organ_tick", "memory", "train_mine",
                  "monitor", "betdesk", "marketdesk",
                  "__agent_modes_tick__", "__group_rhythm_tick__",
                  "__delegation_manager_tick__", "__agency_shift__",
                  "__own_domain_mail_tick__")

_SHARED_REGISTRY: ToolRegistry | None = None


def _shared_registry() -> ToolRegistry:
    global _SHARED_REGISTRY
    if _SHARED_REGISTRY is None:
        _SHARED_REGISTRY = ToolRegistry()
        _SHARED_REGISTRY.register_builtins()
    return _SHARED_REGISTRY


def _compare(rows: list[tuple[str, str, str]]
             ) -> tuple[int, list[tuple[str, str, str]]]:
    """(matched, misses) for (label, want, got) rows. Pure: the
    tamper test reuses it against a flipped expectation."""
    matched = 0
    misses: list[tuple[str, str, str]] = []
    for label, want, got in rows:
        if got == want:
            matched += 1
        else:
            misses.append((label, want, got))
    return matched, misses


_CENSUS_ROWS: list[tuple[str, str, str]] | None = None


def _census_rows(registry: ToolRegistry
                 ) -> list[tuple[str, str, str]]:
    """All 435 (label, want, got) rows from the live derivation.

    Same shape as ~/workspace/braindispatch4-verify/
    reproduce_census.py: plain kinds via classify_command, the two
    GENERIC kinds (game, hub) expanded per sub-verb against the
    slice-2 hand adjudication. Cached per process — the walker
    cache makes the second call cheap.
    """
    global _CENSUS_ROWS
    if _CENSUS_ROWS is not None:
        return _CENSUS_ROWS
    mapping = bd.dispatch_kind_handlers()
    rows: list[tuple[str, str, str]] = []
    with CENSUS_CSV.open(newline="") as fh:
        for row in csv.DictReader(fh):
            kind, want = row["kind"], row["class"]
            if want == "GENERIC":
                handler_name = mapping.get(kind, "")
                handler = bd.resolve_handler(handler_name) \
                    if handler_name else None
                _var, branches, _else = _verb_branches(handler)
                if kind == "game":
                    verbs = sorted(v for v in branches if v != "*") \
                        + list(GAME_NAMES) + [UNKNOWN_VERB]
                else:  # hub
                    verbs = sorted(branches) + [UNKNOWN_VERB]
                for verb in verbs:
                    decision = bd.classify_subverb(
                        kind, verb, handler, registry=registry)
                    got = MODE_TO_CLASS[decision.mode]
                    if kind == "game":
                        want_v = ("NEEDS-BRAIN" if (
                            verb in GAME_NEEDS_BRAIN
                            or verb in GAME_NAMES
                            or verb == UNKNOWN_VERB) else "STANDALONE")
                    else:
                        want_v = ("NEEDS-BRAIN" if (
                            verb in HUB_NEEDS_BRAIN
                            or verb == UNKNOWN_VERB) else "STANDALONE")
                    rows.append((f"{kind}/{verb}", want_v, got))
                continue
            handler_name = mapping.get(kind, "")
            handler = bd.resolve_handler(handler_name) \
                if handler_name else None
            decision = bd.classify_command(kind, handler,
                                           registry=registry)
            rows.append((kind, want, MODE_TO_CLASS[decision.mode]))
    _CENSUS_ROWS = rows
    return rows


# ── Synthetic helper (read by the walker, never executed) ────────────

class _ColumnZeroDocstring:
    """A handler-shaped method whose docstring carries a column-0 line.

    The defect class F5 fixes: ``textwrap.dedent`` on this source
    strips nothing (the column-0 line makes the common prefix
    empty), so ``ast.parse`` fails with "unexpected indent" and the
    walker used to report the function as STANDALONE.
    """

    def handle(self):
        """One line.

/column-zero line inside the docstring
        """
        brain = brain_for(None)
        return brain.chat("hi")


def _router(*providers: str) -> SimpleNamespace:
    return SimpleNamespace(providers=list(providers))


# ── 1. The census as a CI check ──────────────────────────────────────

class CensusReproductionTests(unittest.TestCase):
    def test_kind_census_reproduces(self):
        rows = _census_rows(_shared_registry())
        # Slice 43 re-pin: slice 40 added the game/league and
        # game/jam verbs, so 433 -> 435 rows; both derive
        # NEEDS-BRAIN through the engine construction (see the
        # GAME_NEEDS_BRAIN adjudication above), so 391 -> 393
        # matched and the miss set is unchanged.
        self.assertEqual(len(rows), 435)
        matched, misses = _compare(rows)
        self.assertEqual(matched, 392)
        self.assertEqual(set(misses), set(PINNED_MISSES))

    def test_job_census_reproduces(self):
        reg = _shared_registry()
        for name in JOB_NEEDS_BRAIN:
            self.assertTrue(reg.derived_needs_brain(name),
                            f"{name} must derive NEEDS-BRAIN")
        for name in JOB_STANDALONE:
            self.assertFalse(reg.derived_needs_brain(name),
                             f"{name} must derive STANDALONE")

    def test_registry_counts_hold(self):
        reg = _shared_registry()
        self.assertEqual(len(reg._tools), TOOL_CENSUS)
        # Slice 42: NO exclusion. voice_status used to raise
        # ImportError on a machine without torch (TorchMoji
        # frontend), so slice 18 counted every tool except it.
        # The walker now degrades instead of raising (an
        # attribute whose access raises is unresolvable, and a
        # derivation that still raises degrades to a deferred
        # False), so voice_status derives False like any other
        # status tool and all 1069 tools are counted. A NEW
        # derivation failure still fails loudly through the
        # pinned count below.
        counted = sum(1 for n in reg._tools
                      if reg.derived_needs_brain(n))
        self.assertEqual(counted, NEEDS_BRAIN_CENSUS)

    def test_tampered_expectation_is_caught(self):
        """Red-by-construction: flip one pinned expectation and the
        check must report exactly that mismatch — the comparison is
        live, not vacuous."""
        rows = _census_rows(_shared_registry())
        tampered = [("pulse", "STANDALONE", got) if label == "pulse"
                    else (label, want, got)
                    for label, want, got in rows]
        matched, misses = _compare(tampered)
        self.assertEqual(matched, 391)
        self.assertEqual(set(misses),
                         set(PINNED_MISSES)
                         | {("pulse", "STANDALONE", "NEEDS-BRAIN")})


# ── 2. The pulse correction ──────────────────────────────────────────

class PulseCorrectionTests(unittest.TestCase):
    def test_pulse_kind_agrees_with_pulse_tool(self):
        reg = _shared_registry()
        self.assertTrue(reg.derived_needs_brain("pulse"))
        decision = bd.classify_command(
            "pulse", bd.resolve_handler(
                bd.dispatch_kind_handlers()["pulse"]), registry=reg)
        self.assertEqual(decision.mode, "needs_brain")

    def test_pulse_slash_path_consults_the_brain(self):
        reg = _shared_registry()
        ctx = SimpleNamespace(tools=reg,
                              router=_router("mock"),
                              extras={})
        decision = bd.consult_brain("pulse", None, ctx)
        self.assertEqual(decision.mode, "needs_brain")
        self.assertFalse(decision.brain_available)

    def test_standalone_command_still_passes_through(self):
        reg = _shared_registry()
        ctx = SimpleNamespace(tools=reg,
                              router=_router("mock"),
                              extras={})
        decision = bd.consult_brain("ping", None, ctx)
        self.assertEqual(decision.mode, "standalone")


# ── 3. The walker fix ────────────────────────────────────────────────

class WalkerDedentTests(unittest.TestCase):
    def test_dedent_source_parses_column_zero_docstring(self):
        fn = _ColumnZeroDocstring.handle
        src = inspect.getsource(fn)
        with self.assertRaises(SyntaxError):
            ast.parse(textwrap.dedent(src))
        tree = ast.parse(_dedent_source(src))
        self.assertIsInstance(tree, ast.Module)
        backed, evidence = _fn_model_backed(fn)
        self.assertTrue(backed, evidence)

    def test_dedent_source_matches_textwrap_on_normal_source(self):
        """Behavior-preserving: where dedent works, the helper's
        output is byte-identical (the common prefix IS the def's
        indent). The column-0 case is excluded here — dedent fails
        on it by design (see the test above)."""
        for fn in (_shared_registry, _compare, _router):
            src = inspect.getsource(fn)
            self.assertEqual(_dedent_source(src), textwrap.dedent(src))


if __name__ == "__main__":
    unittest.main()
