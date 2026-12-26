"""Mutation runner: verdicts/score over an injected runner must not lie."""
import unittest

from nomorals.agents.mutation_oracle import generate_mutants
from nomorals.agents.mutation_runner import (
    RUNNER_STATUSES,
    VERDICTS,
    evaluate_mutants,
)


def _mutant(mid, operator="comparison_flip"):
    return {
        "id": mid,
        "operator": operator,
        "lineno": 3,
        "col": 4,
        "description": f"{operator} at line 3",
        "source": "def f(x):\n    return x < 18\n",
    }


def _by_id(outcomes):
    def runner(mutant):
        return outcomes[mutant["id"]]

    return runner


class TestEvaluateMutants(unittest.TestCase):
    def test_killed_survived_score_and_named_survivors(self):
        mutants = [_mutant("a"), _mutant("b", "return_drop")]
        out = evaluate_mutants(
            mutants,
            _by_id({"a": {"status": "failed"}, "b": {"status": "passed"}}),
            baseline={"status": "passed"},
        )
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["mutation_score"], 0.5)
        self.assertEqual(out["counts"]["killed"], 1)
        self.assertEqual(out["counts"]["survived"], 1)
        self.assertEqual([s["id"] for s in out["survivors"]], ["b"])
        self.assertEqual(out["survivors"][0]["operator"], "return_drop")
        self.assertTrue(out["baseline_checked"])
        self.assertFalse(out["truncated"])

    def test_timeout_and_error_excluded_from_denominator(self):
        mutants = [_mutant("a"), _mutant("b"), _mutant("c"), _mutant("d")]
        out = evaluate_mutants(
            mutants,
            _by_id({
                "a": {"status": "failed"},
                "b": {"status": "passed"},
                "c": {"status": "timeout", "duration_ms": 5000},
                "d": {"status": "error", "detail": "collection failed"},
            }),
        )
        self.assertTrue(out["ok"], out)
        # 1 killed / (1 killed + 1 survived); timeout+error do not inflate.
        self.assertEqual(out["mutation_score"], 0.5)
        self.assertEqual([t["id"] for t in out["timeouts"]], ["c"])
        self.assertEqual([e["id"] for e in out["errors"]], ["d"])
        self.assertFalse(out["baseline_checked"])  # never implied

    def test_empty_and_garbage_refuse_by_name(self):
        runner = _by_id({})
        cases = [
            ([], runner, {}),
            (None, runner, {}),
            ("mutants", runner, {}),
            ([{"source": "x = 1"}], runner, {}),          # missing id
            ([{"id": "a"}], runner, {}),                  # missing source
            ([_mutant("a"), _mutant("a")], runner, {}),   # duplicate id
            ([_mutant("a")], "not-callable", {}),
            ([_mutant("a")], runner, {"limit": 0}),
            ([_mutant("a")], runner, {"limit": True}),
            ([_mutant("a")], runner, {"limit": 513}),
            ([_mutant("a")], runner, {"baseline": {"status": "nope"}}),
            ([_mutant("a")], runner, {"baseline": "passed"}),
        ]
        for mutants, run, kwargs in cases:
            out = evaluate_mutants(mutants, run, **kwargs)
            self.assertFalse(out["ok"], (mutants, kwargs, out))
            self.assertEqual(out["error"], "bad_input")
            self.assertIsNone(out["mutation_score"])
            self.assertEqual(out["verdicts"], [])

    def test_baseline_not_green_refuses_before_any_run(self):
        calls = []

        def runner(mutant):
            calls.append(mutant["id"])
            return {"status": "failed"}

        for status in ("failed", "timeout", "error"):
            out = evaluate_mutants(
                [_mutant("a")], runner, baseline={"status": status})
            self.assertFalse(out["ok"])
            self.assertEqual(out["error"], "baseline_not_green")
        self.assertEqual(calls, [])  # no mutant evaluated against red suite

    def test_runner_raising_is_error_verdict_and_continues(self):
        def runner(mutant):
            if mutant["id"] == "a":
                raise RuntimeError("sandbox died")
            return {"status": "failed"}

        out = evaluate_mutants([_mutant("a"), _mutant("b")], runner)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["counts"]["error"], 1)
        self.assertEqual(out["counts"]["killed"], 1)
        self.assertEqual(out["mutation_score"], 1.0)
        self.assertIn("RuntimeError", out["verdicts"][0]["detail"])
        self.assertIsNone(out["verdicts"][0]["runner_status"])

    def test_garbage_outcome_is_error_not_trusted(self):
        garbage = [
            None, "passed", {}, {"status": "green"},
            {"status": "passed", "detail": 42},
            {"status": "passed", "duration_ms": -1},
            {"status": "passed", "duration_ms": float("nan")},
            {"status": "passed", "duration_ms": True},
        ]
        for outcome in garbage:
            out = evaluate_mutants(
                [_mutant("a")], lambda m, o=outcome: o)
            self.assertFalse(out["ok"], outcome)
            self.assertEqual(out["error"], "no_conclusive_verdicts")
            self.assertIsNone(out["mutation_score"])  # never vacuous score
            self.assertEqual(out["verdicts"][0]["verdict"], "error")
            self.assertEqual(out["verdicts"][0]["detail"],
                             "garbage runner outcome")

    def test_all_timeout_is_no_conclusive_not_empty_success(self):
        out = evaluate_mutants(
            [_mutant("a"), _mutant("b")],
            lambda m: {"status": "timeout"})
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "no_conclusive_verdicts")
        self.assertEqual(out["counts"]["timeout"], 2)
        self.assertIsNone(out["mutation_score"])

    def test_truncation_is_named_and_order_preserved(self):
        mutants = [_mutant(str(i)) for i in range(5)]
        seen = []

        def runner(mutant):
            seen.append(mutant["id"])
            return {"status": "passed"}

        out = evaluate_mutants(mutants, runner, limit=2)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["truncated"])
        self.assertEqual(out["total_mutants"], 5)
        self.assertEqual(out["evaluated"], 2)
        self.assertEqual(seen, ["0", "1"])
        self.assertEqual([s["id"] for s in out["survivors"]], ["0", "1"])
        self.assertEqual(out["mutation_score"], 0.0)

    def test_runner_cannot_corrupt_mutant_identity(self):
        def runner(mutant):
            mutant["id"] = "forged"
            mutant["operator"] = "forged"
            return {"status": "passed"}

        original = _mutant("a")
        out = evaluate_mutants([original], runner)
        self.assertEqual(out["survivors"][0]["id"], "a")
        self.assertEqual(out["survivors"][0]["operator"], "comparison_flip")
        self.assertEqual(original["id"], "a")

    def test_detail_is_truncated_with_marker(self):
        out = evaluate_mutants(
            [_mutant("a")],
            lambda m: {"status": "error", "detail": "x" * 900})
        detail = out["verdicts"][0]["detail"]
        self.assertTrue(detail.endswith("...[truncated]"))
        self.assertLess(len(detail), 900)

    def test_keyboard_interrupt_propagates(self):
        def runner(mutant):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            evaluate_mutants([_mutant("a")], runner)

    def test_composes_with_generator_slice1(self):
        generated = generate_mutants(
            "def f(x):\n    return x >= 18\n",
            operators=("comparison_flip", "int_const_nudge"))
        self.assertTrue(generated["ok"], generated)
        self.assertEqual(len(generated["mutants"]), 2)

        def runner(mutant):
            # A boundary test at 18 catches the flip, not the nudge to 19
            # only if it also probes 18..19; here it probes just the flip.
            if mutant["operator"] == "comparison_flip":
                return {"status": "failed", "detail": "f(18) is False"}
            return {"status": "passed"}

        out = evaluate_mutants(
            generated["mutants"], runner, baseline={"status": "passed"})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["mutation_score"], 0.5)
        self.assertEqual(out["survivors"][0]["operator"], "int_const_nudge")

    def test_catalogues(self):
        self.assertEqual(VERDICTS, ("killed", "survived", "timeout", "error"))
        self.assertEqual(
            RUNNER_STATUSES, ("passed", "failed", "timeout", "error"))


if __name__ == "__main__":
    unittest.main()
