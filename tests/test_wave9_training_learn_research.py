"""Wave 9 worker B: training + learn + research departments.

Spine: training eval depth, promotion honesty, feedback-loop /
contamination guards without artificial limits. Plus learn/research
real-gap fixes, department corporations, parallel speed, learning
true labels, standalone proofs. Local/mock only.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("NM_HOME", tempfile.mkdtemp(prefix="nm-wave9-"))


def _ex(text):
    from nomorals.training.dataset import Example, Turn
    return Example(turns=[Turn("user", text),
                          Turn("assistant", text + " answer words here")])


class TrainingEvalHonestyTests(unittest.TestCase):
    def test_empty_batteries_unverified(self):
        from nomorals.training.evaluate import (
            grade_golden_set,
            grade_multiturn_set,
            judge_golden_set,
            pairwise_judge,
        )
        self.assertIsNone(grade_golden_set([], lambda p: "x")["golden_score"])
        self.assertIsNone(
            grade_multiturn_set([], lambda p: "x")["multiturn_score"])
        self.assertIsNone(judge_golden_set(
            [], lambda p: "x", lambda p, t: (1.0, ""))["judge_score"])
        pair = pairwise_judge([], lambda p: "a", lambda p: "b",
                              lambda p, a, b: "A")
        self.assertIsNone(pair["win_rate_a"])
        self.assertFalse(pair["verified"])

    def test_judge_crashes_do_not_inflate_mean(self):
        from nomorals.training.evaluate import default_golden_cases, judge_golden_set
        calls = {"n": 0}

        def judge(prompt, text):
            calls["n"] += 1
            if calls["n"] > 1:
                raise RuntimeError("judge down")
            return 1.0, "great"

        result = judge_golden_set(default_golden_cases(),
                                  lambda p: "108", judge, workers=1)
        self.assertEqual(result["judge_scored"], 1)
        self.assertAlmostEqual(result["judge_score"], 0.25)
        self.assertFalse(result["verified"])

    def test_judge_nan_is_failure_finite_clamps(self):
        from nomorals.training.evaluate import default_golden_cases, judge_golden_set
        result = judge_golden_set(default_golden_cases()[:1],
                                  lambda p: "x",
                                  lambda p, t: (float("nan"), ""))
        self.assertEqual(result["judge_score"], 0.0)
        clamped = judge_golden_set(default_golden_cases()[:1],
                                   lambda p: "x", lambda p, t: (7.0, ""))
        self.assertEqual(clamped["judge_score"], 1.0)

    def test_pairwise_verdict_parsing_strict(self):
        from nomorals.training.evaluate import default_golden_cases, pairwise_judge
        cases = default_golden_cases()[:2]
        both = pairwise_judge(cases, lambda p: "a", lambda p: "b",
                              lambda p, a, b: "Both are equally good")
        self.assertEqual(both["ties"], 2)
        self.assertEqual(both["wins_b"], 0)
        a_wins = pairwise_judge(
            cases, lambda p: "a", lambda p: "b",
            lambda p, a, b: "A" if a == "a" else "B")
        self.assertEqual(a_wins["wins_a"], 2)

    def test_multiturn_grades_followup_answer_alone(self):
        from nomorals.training.evaluate import default_multiturn_cases, grade_multiturn_set

        def with_history(history, follow_up):
            return "I do not recall, sorry friend"

        result = grade_multiturn_set(
            default_multiturn_cases(),
            lambda p: "Adaeze, pounded yam noted!",
            with_history)
        self.assertEqual(result["multiturn_score"], 0.0)

    def test_gate_scores_honesty(self):
        from nomorals.training.evaluate import build_gate_scores
        train_only = build_gate_scores(train_loss=0.5)
        self.assertFalse(train_only["verified"])
        self.assertEqual(train_only["evidence"], ["train_loss_only"])
        nan_eval = build_gate_scores(eval_loss=float("nan"), train_loss=0.5)
        self.assertFalse(nan_eval["verified"])
        self.assertIn("eval_loss invalid", nan_eval["dropped_signals"])
        with self.assertRaises(ValueError):
            build_gate_scores(golden={"golden_score": 1.0,
                                      "golden_total": 0})
        with self.assertRaises(ValueError):
            build_gate_scores(golden={"golden_score": 1.7,
                                      "golden_total": 4})
        held = build_gate_scores(eval_loss=0.5)
        self.assertTrue(held["verified"])

    def test_contamination_and_fingerprint(self):
        from nomorals.training.evaluate import (
            contamination_report,
            default_golden_cases,
            eval_fingerprint,
        )
        cases = default_golden_cases()
        report = contamination_report(
            cases, ["What is 27 times 4? Answer with just the number. 108"])
        self.assertGreaterEqual(report["contaminated"], 1)
        self.assertFalse(report["clean"])
        self.assertEqual(eval_fingerprint(cases), eval_fingerprint(cases))
        self.assertNotEqual(eval_fingerprint(cases),
                            eval_fingerprint(cases[:2]))

    def test_parallel_grading_order_and_speed(self):
        from nomorals.training.evaluate import GoldenCase, grade_golden_set
        cases = [GoldenCase(prompt=f"q{i}", must_contain=(f"a{i}",))
                 for i in range(16)]

        def slow(prompt):
            time.sleep(0.03)
            return "a" + prompt[1:]

        started = time.time()
        result = grade_golden_set(cases, slow, workers=8)
        elapsed = time.time() - started
        self.assertEqual(result["golden_score"], 1.0)
        self.assertLess(elapsed, 0.03 * 16 * 0.7)


class TrainingPreprocessTests(unittest.TestCase):
    def test_simhash_matches_reference(self):
        from nomorals.training.preprocess import simhash

        def ref(text):
            toks = re.findall(r"\w+", text.lower())
            vec = [0] * 64
            for tok in toks:
                d = int.from_bytes(hashlib.blake2b(
                    tok.encode(), digest_size=8).digest(), "big")
                for i in range(64):
                    vec[i] += 1 if (d >> i) & 1 else -1
            return sum(1 << i for i in range(64) if vec[i] > 0)

        for text in ("hello world foo bar", "a a a b c", "x " * 50, ""):
            self.assertEqual(simhash(text), ref(text))

    def test_dedupe_and_group_split_leakage_clean(self):
        from nomorals.training.preprocess import check_leakage, dedupe, group_split
        rows = [_ex(f"topic {i} subject {i % 9} detail {i * 3}")
                for i in range(80)]
        kept = dedupe(rows + rows[:20])
        self.assertLessEqual(len(kept), len(rows))
        train, held = group_split(rows + rows[:20], eval_fraction=0.25)
        self.assertEqual(check_leakage(train, held)["leaked"], 0)
        self.assertTrue(train and held)

    def test_split_fraction_validation(self):
        from nomorals.training.preprocess import group_split, split
        rows = [_ex(f"row {i} with words") for i in range(10)]
        for bad in (-0.1, 1.5, float("nan")):
            with self.assertRaises(ValueError):
                split(rows, eval_fraction=bad)
            with self.assertRaises(ValueError):
                group_split(rows, eval_fraction=bad)

    def test_prepare_does_not_mutate_input(self):
        from nomorals.training.preprocess import prepare
        rows = [_ex(f"  spaced   prompt number {i} here  ")
                for i in range(20)]
        before = rows[0].turns[0].content
        prepare(rows)
        self.assertEqual(rows[0].turns[0].content, before)


class TrainingGateRegistryTests(unittest.TestCase):
    def setUp(self):
        from nomorals.agents.context import build_context
        from nomorals.core.config import Settings
        from nomorals.llm.registry import ModelRegistry
        from nomorals.training.registry import TrainingRegistry
        self.home = tempfile.mkdtemp(prefix="nm-wave9-gate-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.context = build_context(Settings(home=self.home))
        self.context.__enter__()
        self.addCleanup(self.context.__exit__, None, None, None)
        self.runs = TrainingRegistry(self.context.db)
        self.models = ModelRegistry(self.context.db)
        self.models.register("incumbent", kind="foundation", activate=True)
        self.models.record_eval("incumbent", {"score": 0.50})

    def _run(self, name, metrics, output=None):
        run = self.runs.start(name, base_model="incumbent",
                              output_model=output or f"{name}-model")
        self.runs.complete(run, metrics=metrics)
        return run

    def test_unverified_train_only_never_promotes(self):
        from nomorals.training.evaluate import build_gate_scores
        run = self._run("trainonly", build_gate_scores(train_loss=0.01))
        self.assertFalse(self.runs.evaluate(run))
        self.assertIn("unverified", run.metadata["gate"]["reason"])
        self.assertFalse(self.runs.promote(run))
        self.assertEqual(self.models.active().name, "incumbent")

    def test_self_challenge_refused_champion_untouched(self):
        run = self._run("selfy", {"score": 0.99, "eval_loss": 0.01},
                        output="incumbent")
        self.assertFalse(self.runs.evaluate(run))
        self.assertEqual(
            self.models.by_name("incumbent").eval_scores["score"], 0.50)

    def test_nan_metrics_not_evidence(self):
        from nomorals.core.errors import ValidationError
        run = self._run("nanrun", {"score": float("nan")})
        with self.assertRaises(ValidationError):
            self.runs.evaluate(run)

    def test_demote_without_previous_deactivates(self):
        # No incumbent displaced: fresh registry on same db, deactivate
        # incumbent first so promotion displaces nothing.
        self.models.deactivate("incumbent")
        run = self._run("solo", {"score": 0.9, "eval_loss": 0.1})
        self.assertTrue(self.runs.evaluate(run))
        self.assertTrue(self.runs.promote(run))
        self.assertEqual(self.models.active().name, "solo-model")
        self.assertTrue(self.runs.demote(run, reason="bad"))
        active = self.models.active()
        self.assertTrue(active is None or active.name != "solo-model")

    def test_settled_run_cannot_be_recompleted(self):
        from nomorals.core.errors import ValidationError
        run = self._run("settled", {"score": 0.9, "eval_loss": 0.1})
        self.runs.evaluate(run)
        self.runs.promote(run)
        with self.assertRaises(ValidationError):
            self.runs.complete(run, metrics={"score": 0.1})
        with self.assertRaises(ValidationError):
            self.runs.fail(run, error="retro")


class TrainingPreferenceContinualDistillTests(unittest.TestCase):
    def _pairs(self, n=30):
        from nomorals.training.preference import PreferencePair
        return [PreferencePair(prompt=f"prompt {i % 3}",
                               chosen="good careful answer",
                               rejected="bad sloppy answer",
                               created_at=float(i)) for i in range(n)]

    def test_held_out_grouped_no_prompt_leakage(self):
        from nomorals.training.preference import contamination, split_held_out
        train, held = split_held_out(self._pairs())
        self.assertFalse(contamination(train, held)["contaminated"])
        with self.assertRaises(ValueError):
            split_held_out(self._pairs(), held_out_fraction=1.5)

    def test_production_gate_rejects_contamination(self):
        from nomorals.training.preference import production_gate, train_preference_adapter
        pairs = self._pairs()
        adapter = train_preference_adapter(pairs)
        passed, report = production_gate(adapter, pairs[-10:],
                                         train_pairs=pairs)
        self.assertFalse(passed)
        self.assertTrue(report["contamination"]["contaminated"])

    def test_continual_shrink_whole_vector_and_buffer(self):
        from nomorals.training.continual import ReplayBuffer, confined_update
        out = confined_update({"a": 10.0, "b": 10.0}, [], shrink=0.5)
        self.assertEqual(out, {"a": 5.0, "b": 5.0})
        with self.assertRaises(ValueError):
            confined_update({}, [], lr=float("nan"))
        buf = ReplayBuffer(capacity=0)
        for i in range(5):
            buf.add(i)
        self.assertEqual(sorted(buf.sample(5)), [0, 1, 2, 3, 4])

    def test_distillation_held_out_and_provenance(self):
        from nomorals.training.distillation import (
            DistillationStore,
            capture,
            periodic_distill,
            provenance_report,
            split_pairs,
        )
        store = DistillationStore()
        for i in range(40):
            store.add(capture(f"question {i} about topic {i % 7}", "",
                              f"answer {i} with enough words to train on",
                              teacher="cloud"))
        self.assertEqual(
            provenance_report(store.pairs(), student="cloud")
            ["self_taught_share"], 1.0)
        train, held = split_pairs(store.pairs())
        self.assertFalse({p.prompt for p in train}
                         & {p.prompt for p in held})
        result = periodic_distill(store, min_pairs=10)
        self.assertEqual(result["status"], "trained")
        self.assertGreater(result["held_out_pairs"], 0)
        self.assertIn("eval_loss", result["metrics"])


class LearnTests(unittest.TestCase):
    def test_waec_fractional(self):
        from nomorals.learn.curriculum import waec_grade
        self.assertEqual(waec_grade(74.5), "B2")
        self.assertEqual(waec_grade(100), "A1")
        self.assertEqual(waec_grade(float("nan")), "F9")

    def test_numeric_diagnosis(self):
        from nomorals.learn.tutor import SocraticEngine
        engine = SocraticEngine()
        self.assertEqual(engine.diagnose("4.2", "42")[0], "wrong")
        self.assertEqual(engine.diagnose("-5", "5")[0], "wrong")
        self.assertEqual(engine.diagnose("42", "42")[0], "correct")

    def test_mastery_robust(self):
        from nomorals.learn.tutor import MasteryModel
        model = MasteryModel([])
        self.assertEqual(model.weakest(), "general")
        model.set_bkt_params("general", p_guess=5.0)
        self.assertTrue(0.0 <= model.bkt_update("general", correct=True) <= 1.0)
        for _ in range(200):
            model.halflife_update("general", correct=True)
        self.assertLessEqual(model._halflife["general"], 3650.0)

    def test_notebook_dedupe_and_nm_home(self):
        from nomorals.learn.flashcards import MistakeNotebook, notebooks_dir
        nb = MistakeNotebook()
        first = nb.record("q?", "x", "y")
        second = nb.record("q?", "x", "y")
        self.assertEqual(nb.count(), 1)
        self.assertEqual(first.id, second.id)
        self.assertIn(os.environ["NM_HOME"], str(notebooks_dir()))

    def test_exam_sim_option_e_and_negation(self):
        from nomorals.learn.curriculum import ExamSim
        sim = ExamSim(questions=[{"q": "?", "options":
                                  ["a", "b", "c", "d", "e"],
                                  "answer": "e"}])
        sim.start()
        self.assertEqual(sim.answer(0, "E")["verdict"], "correct")
        sim2 = ExamSim(questions=[{"q": "?", "options":
                                   ["mitochondria", "not mitochondria"],
                                   "answer": "mitochondria"}])
        sim2.start()
        self.assertEqual(sim2.answer(0, "not mitochondria")["verdict"],
                         "wrong")

    def test_course_build_parallel(self):
        from nomorals.learn.curriculum import CourseScope, build_course

        def slow_llm(system, user):
            time.sleep(0.05)
            return ('{"explainer": "x", "worked_examples": [], '
                    '"quiz": []}')

        started = time.time()
        course = build_course(CourseScope(topic="physics"), llm_fn=slow_llm)
        elapsed = time.time() - started
        self.assertGreater(len(course.lessons), 4)
        self.assertLess(elapsed, 0.05 * len(course.lessons) * 0.7)

    def test_study_plan_past_exam_raises(self):
        from nomorals.learn.curriculum import Course, CourseScope, study_plan
        course = Course(id="c1", title="T", scope=CourseScope(topic="x"),
                        lessons=[])
        with self.assertRaises(ValueError):
            study_plan(course, "2020-01-01", start_date="2026-01-01")


class ResearchTests(unittest.TestCase):
    def test_budget_honesty(self):
        from nomorals.research.pipeline import ResearchBudget
        with self.assertRaises(ValueError):
            ResearchBudget(float("nan"))
        budget = ResearchBudget(0.0015)
        self.assertTrue(budget.charge("web_search"))
        self.assertFalse(budget.charge("web_search"))
        self.assertTrue(budget.exhausted)
        budget.refund(0.001)
        self.assertFalse(budget.exhausted)
        with self.assertRaises(ValueError):
            budget.charge("web_search", amount=-1.0)
        with self.assertRaises(ValueError):
            budget.refund(-1.0)

    def test_domain_normalisation(self):
        from nomorals.research.pipeline import _domain_of
        self.assertEqual(_domain_of("https://www.wikipedia.org/wiki/X"),
                         "wikipedia.org")
        self.assertEqual(_domain_of("https://en.wikipedia.org:443/x"),
                         "en.wikipedia.org")
        self.assertEqual(_domain_of("https://www.www.example.com/"),
                         "www.example.com")

    def test_screening_keywords(self):
        from nomorals.research.extraction import Paper
        from nomorals.research.screening import InclusionCriteria, screen_papers
        papers = [Paper(title="Education outcomes",
                        abstract="A study of education policy.", year=2024),
                  Paper(title="Cat behaviour",
                        abstract="Cats sleep a lot.", year=2024)]
        decisions = screen_papers(
            papers, InclusionCriteria(keywords_exclude=["cat"]))
        self.assertEqual(decisions[0].decision, "include")
        self.assertEqual(decisions[1].decision, "exclude")
        empty = screen_papers(papers, InclusionCriteria(
            keywords_exclude=[""]))
        self.assertTrue(all(d.decision == "include" for d in empty))
        with self.assertRaises(ValueError):
            screen_papers(papers, InclusionCriteria(min_year=2030,
                                                    max_year=2020))

    def test_scheduler_parallel_jobs(self):
        from nomorals.research import scheduler as sched_mod
        from nomorals.research.pipeline import JobReport, ResearchJob

        class FakeDB:
            def query_one(self, sql, params):
                return None

            def execute(self, sql, params):
                return None

        with mock.patch.object(sched_mod, "ensure_schema", lambda db: None):
            scheduler = sched_mod.ResearchScheduler(
                FakeDB(), rctx=object(), tick_seconds=60)

        def slow_execute(job, rctx):
            time.sleep(0.05)
            return JobReport(job_id=job.id, findings=1, delivered=0,
                             skipped=0, errors=[])

        for i in range(8):
            scheduler.add_job(ResearchJob(id=f"job-{i}", topic="t",
                                          queries=["q"]))
        with mock.patch.object(sched_mod, "execute_job", slow_execute):
            started = time.time()
            reports = scheduler.run_due(now=time.time() + 10**7)
            elapsed = time.time() - started
        self.assertEqual(len(reports), 8)
        self.assertLess(elapsed, 0.05 * 8 * 0.7)


class DepartmentCorporationTests(unittest.TestCase):
    def _check_department(self, dept):
        import importlib
        mod = importlib.import_module(f"nomorals.{dept}.department")
        self.assertTrue(mod.health()["ok"], dept)
        self.assertTrue(mod.qa_self_check()["ok"], dept)
        self.assertTrue(mod.self_test()["ok"], dept)
        self.assertTrue(mod.capability_matrix()
                        ["capability_invariant_holds"], dept)
        reg = mod.specialist_registry()
        self.assertEqual(reg["unowned_capabilities"], [], dept)
        self.assertEqual(reg["uncovered_modules"], [], dept)
        speed = mod.speed_proof(items=16, workers=8, delay_s=0.03)
        self.assertTrue(speed["ok"], (dept, speed))
        fairness = mod.fairness_proof(rounds=12)
        self.assertTrue(fairness["ok"], (dept, fairness))
        run = getattr(mod, f"run_{dept}_department")
        self.assertTrue(run("health")["ok"], dept)
        self.assertFalse(run("nonsense-action")["ok"], dept)
        stats = mod.learning_stats()
        self.assertIn("local_metrics", stats, dept)

    def test_training_department(self):
        self._check_department("training")

    def test_learn_department(self):
        self._check_department("learn")

    def test_research_department(self):
        self._check_department("research")

    def test_modules_on_disk_covered(self):
        import importlib
        for dept in ("training", "learn", "research"):
            mod = importlib.import_module(f"nomorals.{dept}.department")
            base = Path(mod.__file__).parent
            on_disk = {str(p.relative_to(base))[:-3]
                       for p in base.rglob("*.py")
                       if "__pycache__" not in str(p)}
            listed = set(mod.MODULES)
            self.assertEqual(on_disk - listed, set(), dept)


if __name__ == "__main__":
    unittest.main()
