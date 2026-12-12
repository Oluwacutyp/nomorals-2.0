"""Standalone round: context compress-before-drop + honesty fixes.

Probe-style coverage for the verified defects: drop-before-compress,
summarizers ignoring ``max_tokens``, keep-marker dishonesty, waste
double-counting, marker overshoot, incomplete allocations, global token
counter mutation, snapshot collisions/schema/meta loss, skills opt-in +
journaling side effects, and configurable caps (params / NM_CONTEXT_*).
"""

from __future__ import annotations

import inspect
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.context import (
    BUDGET_PROFILES,
    DEFAULT_ALLOCATIONS,
    SECTION_NAMES,
    BuiltContext,
    ContextBudget,
    ContextEngine,
    Section,
    SnapshotStore,
    WasteDetector,
    cache_plan,
    compress_section,
    extractive_summary,
    get_token_counter,
    salient_extract,
    set_token_counter,
    snapshot_from_dict,
    summarize_then_truncate,
    token_count,
)
from nomorals.context.budget import ContextBudget as _Budget


class _Memory:
    def build_context(self, query: str) -> str:
        return "memory fact " + "alpha beta gamma delta " * 40


def _probe_built(total: int = 600) -> BuiltContext:
    history = [
        ("user", f"message {i} " + "filler words about the project plan " * 8)
        for i in range(30)
    ]
    return ContextEngine(budget=ContextBudget(total=total)).build(
        mission={"goal": "ship it", "acceptance_criteria": ["it works"]},
        history=history,
        user_profile={"name": "x", "bio": "word " * 80},
        tools=[{"name": f"tool{i}", "description": "does things " * 10}
               for i in range(10)],
        memory=_Memory(),
    )


class CompressBeforeDropTest(unittest.TestCase):
    def test_over_budget_probe_retains_compressed_sections(self) -> None:
        built = _probe_built(600)
        names = [s.name for s in built.sections]
        for expected in ("mission", "history", "user_profile", "tools",
                         "memory"):
            self.assertIn(expected, names)
        self.assertEqual(built.dropped, [])
        self.assertLessEqual(built.total_tokens, 600)
        self.assertFalse(built.over_budget)
        # Retained because compressed, not because the budget was ignored.
        self.assertIn("history", built.truncated)

    def test_drop_only_when_still_over_after_compression(self) -> None:
        # Load-bearing pinned text alone exceeds the budget: flexible
        # sections are then dropped, lowest priority first.
        engine = ContextEngine(budget=ContextBudget(total=120))
        big_keep = "CRITICAL " + "pinned fact " * 60
        extra = [
            Section(name="mission", content=big_keep, priority=90.0,
                    load_bearing=True, keep=(big_keep,)),
            Section(name="tools", content="tool words " * 50, priority=60.0),
            Section(name="history", content="old words " * 50,
                    priority=20.0, volatile=True),
        ]
        built = engine.build(extra_sections=extra)
        self.assertIn("history", built.dropped)
        self.assertTrue(built.over_budget)
        self.assertGreater(built.load_bearing_overrun, 0)
        self.assertIn("CRITICAL", built.text)

    def test_fit_signature_documented(self) -> None:
        self.assertEqual(
            list(inspect.signature(_Budget.fit).parameters),
            ["self", "sections"])
        doc = _Budget.fit.__doc__ or ""
        self.assertIn("does NOT", doc)
        self.assertIn("compress", doc)


class SummarizerBoundsTest(unittest.TestCase):
    def test_extractive_single_paragraph_respects_max(self) -> None:
        text = " ".join(f"w{i}" for i in range(2000))
        out = extractive_summary(text, 50)
        self.assertLessEqual(token_count(out), 50)
        self.assertIn("omitted", out)

    def test_extractive_two_paragraphs_respects_max(self) -> None:
        text = ("alpha " * 500) + "\n\n" + ("beta " * 500)
        out = extractive_summary(text, 40)
        self.assertLessEqual(token_count(out), 40)
        self.assertIn("omitted", out)

    def test_salient_few_sentences_respects_max(self) -> None:
        text = " ".join(f"word{i}" for i in range(1500)) + "."
        out = salient_extract(text, 45)
        self.assertLessEqual(token_count(out), 45)
        self.assertIn("omitted", out)

    def test_compact_history_summary_bounded(self) -> None:
        # The 2268-token "summary" defect: older span is effectively one
        # paragraph, so the old extractive summary returned it whole.
        history = [("user", f"entry {i} " + "detailed discussion " * 60)
                   for i in range(20)]
        engine = ContextEngine()
        compacted, info = engine.compact_history(history, keep_last_n=2)
        self.assertTrue(info["compacted"])
        self.assertLessEqual(info["summary_tokens"], info["summary_room"])
        older_tokens = sum(token_count(t) for _, t in history[:18])
        self.assertLess(info["summary_tokens"], older_tokens // 2)
        self.assertIn("compact boundary", compacted[0][1])

    def test_summarizer_overshoot_and_crash_enforced(self) -> None:
        text = " ".join(f"w{i}" for i in range(1000))
        out, truncated = summarize_then_truncate(
            text, 60, summarizer=lambda t, m: "huge " * 500)
        self.assertTrue(truncated)
        self.assertLessEqual(token_count(out), 60)

        def boom(t: str, m: int) -> str:
            raise RuntimeError("summarizer down")

        out, truncated = summarize_then_truncate(text, 60, summarizer=boom)
        self.assertTrue(truncated)
        self.assertLessEqual(token_count(out), 60)
        self.assertIn("truncated", out)

    def test_salient_wired_into_section_compression(self) -> None:
        dense = "Deploy failed: ERR_9042 on host 10.0.0.7 at step 12."
        filler = "\n".join(
            "the weather is rather pleasant today indeed" for _ in range(40))
        section = Section(name="memory", content=filler + "\n" + dense,
                          priority=25.0)
        compress_section(section, 60)
        self.assertIn("ERR_9042", section.content)
        self.assertLessEqual(section.tokens, 60)


class KeepHonestyTest(unittest.TestCase):
    def test_absent_keep_pinned_and_reported(self) -> None:
        engine = ContextEngine(budget=ContextBudget(total=4000))
        extra = [Section(
            name="project", content="project body words here",
            priority=40.0, keep=("PINNED BUT ABSENT FACT",))]
        built = engine.build(extra_sections=extra)
        self.assertIn("PINNED BUT ABSENT FACT", built.text)
        self.assertEqual(built.missing_keep.get("project"),
                         ["PINNED BUT ABSENT FACT"])
        self.assertEqual(built.report()["missing_keep"]["project"],
                         ["PINNED BUT ABSENT FACT"])
        self.assertEqual(built.meta["missing_keep"]["project"],
                         ["PINNED BUT ABSENT FACT"])
        section = built.section("project")
        assert section is not None
        self.assertEqual(section.missing_keep, ("PINNED BUT ABSENT FACT",))

    def test_marker_does_not_claim_kept_text_omitted(self) -> None:
        keep = "ACCEPTANCE: " + "the widget must frobnicate reliably " * 4
        text = keep + "\n" + " ".join(f"filler{i}" for i in range(800))
        section = Section(name="mission", content=text, priority=90.0,
                          load_bearing=True, keep=(keep,))
        original = section.tokens
        compress_section(section, 80)
        self.assertIn(keep, section.content)
        match = re.search(r"~(\d+) of ~(\d+) tokens omitted", section.content)
        assert match is not None
        removed, claimed_original = int(match.group(1)), int(match.group(2))
        self.assertEqual(claimed_original, original)
        # Removed excludes the pinned keep text that survived.
        self.assertLessEqual(removed, original - token_count(keep) + 2)

    def test_keep_over_allocation_flagged_not_cut(self) -> None:
        keep = "PINNED " + "critical detail " * 40
        section = Section(name="mission", content=keep + " extra " * 100,
                          priority=90.0, load_bearing=True, keep=(keep,))
        compress_section(section, 30)
        self.assertIn(keep, section.content)
        self.assertTrue(section.over_allocation)
        self.assertGreater(section.tokens, 30)

    def test_over_budget_load_bearing_flagged_in_report(self) -> None:
        built = ContextEngine(budget=ContextBudget(total=60)).build(
            mission={"goal": "g",
                     "acceptance_criteria": ["it ships " + "reliably " * 30],
                     "required_artifacts": ["artifact://abc123"]},
            history=[("user", "hi " * 100)],
        )
        self.assertIn("it ships", built.text)
        self.assertTrue(built.over_budget)
        report = built.report()
        self.assertTrue(report["over_budget"])
        self.assertTrue(
            report["load_bearing_overrun"] > 0
            or report["over_allocation"])


class MarkerOvershootTest(unittest.TestCase):
    def test_compressed_result_within_allocation(self) -> None:
        for cap in (16, 25, 40, 80, 200):
            section = Section(
                name="history", priority=20.0,
                content="\n".join(f"- [user] message {i} with words"
                                  for i in range(100)))
            compress_section(section, cap, keep_tail=True)
            self.assertLessEqual(section.tokens, cap, f"cap={cap}")
            self.assertTrue(section.truncated)

    def test_summaries_within_max_including_marker(self) -> None:
        paras = "\n\n".join(
            f"Paragraph {i} discusses deployment ERR_{i} on host 10.0.0.{i} "
            "with considerable detail about the pipeline." for i in range(15))
        for cap in (20, 35, 60, 120):
            self.assertLessEqual(
                token_count(extractive_summary(paras, cap)), cap)
            self.assertLessEqual(
                token_count(salient_extract(paras, cap)), cap)


class AllocationCompletenessTest(unittest.TestCase):
    def test_default_allocations_complete_and_sum_to_one(self) -> None:
        self.assertEqual(set(DEFAULT_ALLOCATIONS), set(SECTION_NAMES))
        for name in ("skills", "goals", "memory"):
            self.assertIn(name, DEFAULT_ALLOCATIONS)
        self.assertAlmostEqual(sum(DEFAULT_ALLOCATIONS.values()), 1.0)

    def test_profiles_complete_and_sum_to_one(self) -> None:
        for name, profile in BUDGET_PROFILES.items():
            with self.subTest(profile=name):
                self.assertEqual(set(profile), set(SECTION_NAMES))
                self.assertAlmostEqual(sum(profile.values()), 1.0)

    def test_explicit_zero_share_and_floor_env(self) -> None:
        budget = ContextBudget(total=8000, history=0.0)
        self.assertEqual(budget.allocation_for("history"), 0)
        with mock.patch.dict(os.environ,
                             {"NM_CONTEXT_ALLOCATION_FLOOR": "0"}):
            small = ContextBudget(total=100)
            self.assertEqual(small.allocation_for("user_profile"), 5)


class WasteDeoverlapTest(unittest.TestCase):
    def test_reclaimable_never_exceeds_total(self) -> None:
        # Same tokens are duplicate + stale + low-entropy + oversized.
        blob = "- [user] " + "repeated payload words here " * 12
        lines = [blob] * 30
        section = Section(name="history", content="\n".join(lines),
                          priority=20.0)
        built = BuiltContext(text=section.render(), sections=[section],
                             total_tokens=section.tokens)
        report = WasteDetector(
            stale_history_window=2, min_stale_tokens=10).analyze(
                built, ContextBudget(total=800))
        self.assertTrue(report.findings)
        self.assertEqual(report.total_tokens, section.tokens)
        self.assertLessEqual(report.total_reclaimable, section.tokens)
        self.assertLessEqual(report.total_wasted, section.tokens)
        self.assertLessEqual(
            sum(f.reclaimable_tokens for f in report.findings),
            section.tokens)
        self.assertEqual(report.to_dict()["total_tokens"], section.tokens)


class TokenCounterScopeTest(unittest.TestCase):
    def tearDown(self) -> None:
        set_token_counter(None)

    def test_engine_counter_does_not_mutate_global(self) -> None:
        self.assertIsNone(get_token_counter())
        engine = ContextEngine(
            budget=ContextBudget(total=500),
            token_counter=lambda text: len(text.split()) * 100)
        built = engine.build(mission={"goal": "ship it"},
                             history=[("user", "hello world " * 20)])
        # The instance counter priced the build (sections compressed hard)…
        self.assertTrue(built.truncated or built.over_budget)
        # …but the module global is untouched for everyone else.
        self.assertIsNone(get_token_counter())
        self.assertLess(token_count("hello world"), 100)
        other = ContextEngine(budget=ContextBudget(total=500)).build(
            mission={"goal": "ship it"})
        self.assertFalse(other.over_budget)

    def test_global_counter_still_opt_in(self) -> None:
        set_token_counter(lambda text: 42)
        self.assertEqual(token_count("anything"), 42)


class _FakeSkillDoc:
    def __init__(self, doc_id: str) -> None:
        self.id = doc_id
        self.body = f"Skill body for {doc_id}. " + "guidance words " * 20

    def header(self) -> str:
        return f"Skill {self.id}"


class _FakeSkillbook:
    def __init__(self, n: int = 5) -> None:
        self.docs = [_FakeSkillDoc(f"s{i}") for i in range(n)]
        self.recorded: list[tuple[list[str], str]] = []
        self.route_limits: list[int] = []

    def route(self, query: str, *, limit: int = 3):
        self.route_limits.append(limit)
        return [(doc, 1.0) for doc in self.docs[:limit]]

    def record_load(self, skill_ids, *, mission_id: str) -> None:
        self.recorded.append((list(skill_ids), mission_id))


class SkillsOptInTest(unittest.TestCase):
    def _engine(self, total: int = 8000, **kwargs) -> tuple[ContextEngine, _FakeSkillbook]:
        engine = ContextEngine(budget=ContextBudget(total=total), **kwargs)
        book = _FakeSkillbook()
        engine._skillbook = book
        return engine, book

    def test_skills_off_by_default_no_journal(self) -> None:
        engine, book = self._engine()
        built = engine.build(mission={"id": "m1", "goal": "deploy widget"})
        self.assertIsNone(built.section("skills"))
        self.assertEqual(book.recorded, [])
        self.assertEqual(book.route_limits, [])

    def test_skills_opt_in_journals_when_survives(self) -> None:
        engine, book = self._engine()
        built = engine.build(mission={"id": "m1", "goal": "deploy widget"},
                             include_skills=True)
        self.assertIsNotNone(built.section("skills"))
        self.assertEqual(book.recorded, [(["s0", "s1"], "m1")])
        self.assertEqual(built.meta["skills_loaded"], ["s0", "s1"])

    def test_skills_dropped_no_journal(self) -> None:
        # Load-bearing keep alone busts the budget; skills get dropped.
        engine, book = self._engine(total=60)
        built = engine.build(
            mission={"id": "m1", "goal": "deploy " + "widget " * 40,
                     "acceptance_criteria": ["criterion " * 30]},
            include_skills=True)
        self.assertIn("skills", built.dropped)
        self.assertEqual(book.recorded, [])
        self.assertNotIn("skills_loaded", built.meta)

    def test_preview_never_journals(self) -> None:
        engine, book = self._engine()
        engine.preview(mission={"id": "m1", "goal": "deploy widget"},
                       include_skills=True)
        self.assertEqual(book.recorded, [])

    def test_constructor_opt_in_and_route_limit_cap(self) -> None:
        engine, book = self._engine(include_skills=True,
                                    skills_route_limit=3)
        built = engine.build(mission={"id": "m1", "goal": "deploy"})
        self.assertEqual(book.route_limits, [3])
        self.assertEqual(built.meta["skills_loaded"], ["s0", "s1", "s2"])
        with mock.patch.dict(os.environ,
                             {"NM_CONTEXT_SKILLS_ROUTE_LIMIT": "1"}):
            engine2, book2 = self._engine()
            engine2.build(mission={"id": "m2", "goal": "deploy"},
                          include_skills=True)
            self.assertEqual(book2.route_limits, [1])


class SnapshotTest(unittest.TestCase):
    def _built(self, ordering: str = "cache") -> BuiltContext:
        return ContextEngine(budget=ContextBudget(total=8000)).build(
            mission={"goal": "g", "acceptance_criteria": ["a1"]},
            history=[("user", "hello")], ordering=ordering)

    def test_meta_round_trips(self) -> None:
        built = self._built()
        with tempfile.TemporaryDirectory() as tmp:
            store = SnapshotStore(tmp)
            store.save("point", built)
            restored = store.load("point")
            described = store.describe("point")
        self.assertEqual(restored.meta["ordering"], "cache")
        self.assertEqual(restored.meta["tagged"], built.meta["tagged"])
        self.assertIn("cache_plan", restored.meta)
        self.assertEqual(described["ordering"], "cache")

    def test_name_collisions_avoided(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SnapshotStore(tmp)
            store.save("a/b", self._built())
            other = ContextEngine().build(mission={"goal": "different"})
            store.save("a_b", other)
            store.save("a b", other)
            self.assertEqual(sorted(store.list()), ["a b", "a/b", "a_b"])
            self.assertIn("hello", store.load("a/b").text)
            self.assertNotIn("hello", store.load("a_b").text)
            self.assertTrue(store.delete("a/b"))
            self.assertEqual(sorted(store.list()), ["a b", "a_b"])

    def test_schema_validation_clear_errors(self) -> None:
        for bad, fragment in (
            ("not a dict", "expected a JSON object"),
            ({"text": "x"}, "missing 'schema'"),
            ({"schema": 99, "text": "x"}, "unsupported schema version 99"),
            ({"schema": "1"}, "'schema' must be an integer"),
            ({"schema": 1, "sections": "nope"}, "'sections' must be a list"),
            ({"schema": 1, "sections": [{"content": "x"}]}, "missing a string 'name'"),
            ({"schema": 1, "sections": [{"name": "s", "keep": [1]}]},
             "keep must be a list of strings"),
            ({"schema": 1, "meta": []}, "'meta' must be an object"),
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as ctx:
                    snapshot_from_dict(bad)  # type: ignore[arg-type]
                self.assertIn("invalid context snapshot", str(ctx.exception))
                self.assertIn(fragment, str(ctx.exception))

    def test_corrupt_json_clear_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SnapshotStore(tmp)
            Path(tmp, "broken.json").write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                store.load("broken")
            self.assertIn("not valid JSON", str(ctx.exception))

    def test_prune_env_cap_and_zero_unlimited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SnapshotStore(tmp)
            for i in range(4):
                store.save(f"snap{i}", self._built())
            with mock.patch.dict(os.environ,
                                 {"NM_CONTEXT_SNAPSHOT_KEEP": "0"}):
                self.assertEqual(store.prune(), [])
                self.assertEqual(len(store.list()), 4)
            with mock.patch.dict(os.environ,
                                 {"NM_CONTEXT_SNAPSHOT_KEEP": "2"}):
                deleted = store.prune()
                self.assertEqual(len(deleted), 2)
                self.assertEqual(len(store.list()), 2)


class CapsConfigurableTest(unittest.TestCase):
    def _goals(self, n: int) -> list[dict]:
        return [{"title": f"goal {i}", "goal_class": "general",
                 "percent": 10, "basis": "self-reported"} for i in range(n)]

    def test_goals_cap_param_env_unlimited(self) -> None:
        engine = ContextEngine(budget=ContextBudget(total=20000))
        built = engine.build(goals=self._goals(12))
        section = built.section("goals")
        assert section is not None
        self.assertIn("(+4 more goals not shown)", section.content)
        built = engine.build(goals=self._goals(12), goals_max=0)
        section = built.section("goals")
        assert section is not None
        self.assertIn("goal 11", section.content)
        self.assertNotIn("more goals not shown", section.content)
        with mock.patch.dict(os.environ, {"NM_CONTEXT_GOALS_MAX": "2"}):
            built = engine.build(goals=self._goals(12))
            section = built.section("goals")
            assert section is not None
            self.assertIn("(+10 more goals not shown)", section.content)

    def test_outputs_and_artifact_caps_env(self) -> None:
        engine = ContextEngine(budget=ContextBudget(total=20000))
        mission = {"goal": "g", "state": {"outputs": {
            f"out{i}": "x" * 300 for i in range(6)}}}
        artifacts = [{"id": "a1", "metadata": {"summary": "y" * 300}}]
        with mock.patch.dict(os.environ, {
                "NM_CONTEXT_OUTPUTS_KEPT": "0",
                "NM_CONTEXT_OUTPUT_CHARS": "10",
                "NM_CONTEXT_ARTIFACT_SUMMARY_CHARS": "5"}):
            built = engine.build(mission=mission, artifacts=artifacts)
        mission_section = built.section("mission")
        artifacts_section = built.section("artifacts")
        assert mission_section is not None and artifacts_section is not None
        self.assertIn("- out0: " + "x" * 10, mission_section.content)
        self.assertNotIn("x" * 11, mission_section.content)
        self.assertIn("yyyyy", artifacts_section.content)
        self.assertNotIn("yyyyyy", artifacts_section.content)

    def test_compact_keep_last_n_env_and_zero(self) -> None:
        history = [("user", f"message {i} about things") for i in range(10)]
        engine = ContextEngine()
        with mock.patch.dict(os.environ,
                             {"NM_CONTEXT_COMPACT_KEEP_LAST_N": "2"}):
            compacted, info = engine.compact_history(history)
            self.assertTrue(info["compacted"])
            self.assertEqual(len(compacted), 3)  # marker + 2 verbatim
        compacted, info = engine.compact_history(history, keep_last_n=0)
        self.assertTrue(info["compacted"])
        self.assertEqual(len(compacted), 1)  # marker only

    def test_cache_breakpoints_env_and_unlimited(self) -> None:
        sections = [Section(name=f"s{i}", content="words " * (i + 2))
                    for i in range(6)]
        with mock.patch.dict(os.environ,
                             {"NM_CONTEXT_CACHE_BREAKPOINTS": "2"}):
            self.assertEqual(len(cache_plan(sections).breakpoints), 2)
        with mock.patch.dict(os.environ,
                             {"NM_CONTEXT_CACHE_BREAKPOINTS": "0"}):
            self.assertEqual(len(cache_plan(sections).breakpoints), 6)
        self.assertEqual(
            len(cache_plan(sections, max_breakpoints=1).breakpoints), 1)

    def test_cache_breakpoints_duplicate_names(self) -> None:
        sections = [Section(name="dup", content="words " * 30),
                    Section(name="dup", content="words " * 2),
                    Section(name="dup", content="words " * 3)]
        plan = cache_plan(sections, max_breakpoints=1)
        self.assertEqual(len(plan.breakpoints), 1)


class LegacyStepPromptPinTest(unittest.TestCase):
    """Byte-identical legacy mode — including with NM_CONTEXT_* caps set."""

    def _reference(self, mission, step) -> str:
        outputs = mission.state.get("outputs") or {}
        prior = "\n".join(
            f"- {name}: {str(value)[:300]}"
            for name, value in list(outputs.items())[-4:])
        parts = [f"Mission goal: {mission.goal}",
                 f"Current step: {step.goal or step.name}"]
        if prior:
            parts.append(f"Already produced:\n{prior}")
        return "\n\n".join(parts)

    def test_legacy_byte_identical(self) -> None:
        mission = SimpleNamespace(
            goal="Ship it",
            state={"outputs": {f"s{i}": "v" * 400 for i in range(9)}})
        step = SimpleNamespace(goal="Build", name="build")
        engine = ContextEngine(outputs_kept=1, output_chars=5)
        self.assertEqual(engine.build_step_prompt(mission, step),
                         self._reference(mission, step))
        with mock.patch.dict(os.environ, {
                "NM_CONTEXT_OUTPUTS_KEPT": "1",
                "NM_CONTEXT_OUTPUT_CHARS": "5",
                "NM_CONTEXT_GOALS_MAX": "1"}):
            self.assertEqual(engine.build_step_prompt(mission, step),
                             self._reference(mission, step))
        empty = SimpleNamespace(goal="G", state={})
        step2 = SimpleNamespace(goal="", name="recon")
        self.assertEqual(engine.build_step_prompt(empty, step2),
                         self._reference(empty, step2))


if __name__ == "__main__":
    unittest.main()
