import hashlib
import json
import unittest

from nomorals.tools.universal_devon import universal_devon


class UniversalDevonTests(unittest.TestCase):
    def test_status(self):
        out = universal_devon()
        self.assertTrue(out["ok"])
        self.assertEqual(out["silent_skips"], 0)

    def test_birth_provisional_without_proof(self):
        out = universal_devon(
            action="birth", goal="g", gap="no tool does X",
            proposed_tool={"name": "x_tool"},
            registry_names=["alpha", "beta"])
        self.assertTrue(out["provisional"])
        self.assertFalse(out["proven_on_live_task"])
        self.assertEqual(out["census_after_planned"], 3)
        expect = hashlib.sha256(
            "alpha\nbeta\nx_tool".encode()).hexdigest()
        self.assertEqual(out["identity_after_sha256"], expect)

    def test_birth_fixture_never_live(self):
        out = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(out["fixture_proven"])
        self.assertTrue(out["provisional"])
        self.assertFalse(out["live"])
        self.assertFalse(out["fixture_counts_as_live"])

    def test_birth_live_proof_not_provisional(self):
        out = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "x_tool"},
            proof={"kind": "live", "task": "real task",
                   "evidence_hash": "abc"})
        self.assertTrue(out["proven_on_live_task"])
        self.assertFalse(out["provisional"])
        self.assertTrue(out["live"])

    def test_second_use_hits_registry(self):
        out = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "alpha"},
            registry_names=["alpha"])
        self.assertTrue(out["already_registered"])
        self.assertTrue(out["second_use_hits_registry"])
        self.assertEqual(out["census_after_planned"], 1)

    def test_birth_requires_named_gap_and_name(self):
        self.assertFalse(universal_devon(
            action="birth", proposed_tool={"name": "x_tool"})["ok"])
        self.assertFalse(universal_devon(
            action="birth", gap="g",
            proposed_tool={"name": "Bad Name"})["ok"])

    def test_coverage_silent_skips_zero(self):
        out = universal_devon(action="coverage", scenarios=[
            {"id": "a", "covered_by": "alpha"},
            {"id": "b", "gap": "missing"},
            {"id": "c"}])
        self.assertEqual(out["silent_skips"], 0)
        self.assertEqual(out["covered"], 1)
        self.assertEqual(out["gaps_named"], 2)
        self.assertTrue(out["all_scenarios_accounted"])

    def test_coverage_cap_refused(self):
        out = universal_devon(action="coverage",
                              scenarios=[{"id": str(i)}
                                         for i in range(501)])
        self.assertFalse(out["ok"])

    def test_ultralight_measured(self):
        out = universal_devon(
            action="ultralight",
            steps=[{"tokens": 100, "time_ms": 50},
                   {"tokens": 50, "time_ms": 25}],
            token_budget=200, time_budget_ms=100,
            baseline_tokens=1500)
        self.assertEqual(out["total_tokens"], 150)
        self.assertTrue(out["within_token_budget"])
        self.assertEqual(out["compression_ratio"], 10.0)

    def test_ultralight_over_budget_named(self):
        out = universal_devon(action="ultralight",
                              steps=[{"tokens": 999, "time_ms": 1}],
                              token_budget=10)
        self.assertFalse(out["within_token_budget"])

    def test_think_alternatives_and_contrarian(self):
        out = universal_devon(action="think", question="q",
                              alternatives=[
                                  {"id": "a", "argument": "x",
                                   "score": 2, "risks": ["slow"]},
                                  {"id": "b", "argument": "y",
                                   "score": 1}])
        self.assertEqual(out["chosen"], "a")
        self.assertTrue(out["contrarian"]["dissent_preserved"])
        self.assertIn("slow", out["contrarian"]["challenge"])

    def test_think_single_alternative_warning(self):
        out = universal_devon(action="think", alternatives=[
            {"id": "a", "argument": "x", "score": 1}])
        self.assertTrue(out["single_alternative_warning"])

    def test_plan_births_for_gaps(self):
        out = universal_devon(action="plan", goal="g", scenarios=[
            {"id": "a", "covered_by": "alpha"},
            {"id": "b", "gap": "missing"}])
        self.assertEqual(len(out["tool_births_needed"]), 1)
        self.assertEqual(out["silent_skips"], 0)

    def test_verify_receipt_and_forgery(self):
        birth = universal_devon(action="birth", gap="g",
                                proposed_tool={"name": "x_tool"})
        ok = universal_devon(action="verify", receipt=birth)
        self.assertTrue(ok["valid"])
        forged = dict(birth, proven_on_live_task=True, live=True)
        bad = universal_devon(action="verify", receipt=forged)
        self.assertFalse(bad["valid"])

    def test_secret_refused_not_echoed(self):
        out = universal_devon(
            action="birth", gap="api_key='supersecretvalue'",
            proposed_tool={"name": "x_tool"})
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue", json.dumps(out))

    def test_plain_words_route(self):
        out = universal_devon(query="scenario coverage please",
                              scenarios=[{"id": "a",
                                          "covered_by": "alpha"}])
        self.assertEqual(out["action"], "coverage")


if __name__ == "__main__":
    unittest.main()
