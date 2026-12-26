import json
import unittest

from nomorals.tools.expansion_planner import expansion_planner


class ExpansionPlannerTests(unittest.TestCase):
    def test_status(self):
        out = expansion_planner()
        self.assertTrue(out["ok"])
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["plan_is_bytes"])
        self.assertIn("departments", out["actions"])

    def test_gap_scan_names_gaps(self):
        out = expansion_planner(
            action="gap_scan", domains=["music", "time_depth", "legal"],
            existing_departments=["music"])
        self.assertEqual(out["covered"], 1)
        self.assertEqual(out["gaps_named"], 2)
        self.assertTrue(out["all_domains_accounted"])
        self.assertEqual(out["silent_skips"], 0)

    def test_gap_scan_covered_by_named(self):
        out = expansion_planner(action="gap_scan", domains=[
            {"name": "x", "covered_by": "alpha"}])
        self.assertEqual(out["covered"], 1)

    def test_departments_beyond_existing(self):
        out = expansion_planner(
            action="departments",
            existing_departments=["time_depth", "music"])
        names = [p["name"] for p in out["new_departments"]]
        self.assertNotIn("time_depth", names)
        self.assertTrue(out["beyond_existing"])
        self.assertGreaterEqual(out["new_count"], 10)
        dup = [d["name"] for d in out["duplicates_named"]]
        self.assertIn("time_depth", dup)

    def test_departments_candidate_duplicate_named(self):
        out = expansion_planner(
            action="departments", existing_departments=["music"],
            candidates=[{"name": "music", "charter": "again"},
                        {"name": "dream_lab", "charter": "dreams",
                         "primitives": ["simulate"]}])
        names = [p["name"] for p in out["new_departments"]]
        self.assertIn("dream_lab", names)
        self.assertNotIn("music", names)
        self.assertTrue(out["all_candidates_accounted"])

    def test_department_tool_births_provisional(self):
        out = expansion_planner(action="departments", limit=2)
        for dept in out["new_departments"]:
            self.assertEqual(dept["status"], "proposed_not_built")
            self.assertFalse(dept["built"])
            for birth in dept["tool_births_needed"]:
                self.assertTrue(birth["provisional"])
                self.assertFalse(birth["proven_on_live_task"])
                self.assertFalse(birth["fixture_counts_as_live"])

    def test_primitives_missing_named(self):
        out = expansion_planner(
            action="primitives",
            departments=[{"name": "dream_lab",
                          "primitives": ["simulate", "judge"]}],
            existing_tools=["dream_lab_simulate"])
        self.assertEqual(out["present"], 1)
        self.assertEqual(out["missing_count"], 1)
        self.assertEqual(out["missing_named"][0]["tool_birth_needed"],
                         "dream_lab_judge")
        self.assertTrue(out["all_primitives_accounted"])

    def test_waves_ordered(self):
        out = expansion_planner(action="waves")
        self.assertEqual([w["wave"] for w in out["waves"]],
                         [0, 1, 2, 3, 4])
        self.assertGreater(out["new_count"], 0)

    def test_sequence_dependency_order(self):
        out = expansion_planner(action="sequence", tasks=[
            {"id": "c", "depends_on": ["b"]},
            {"id": "a"},
            {"id": "b", "depends_on": ["a"]}])
        self.assertEqual(out["order"], ["a", "b", "c"])
        self.assertTrue(out["all_tasks_accounted"])

    def test_sequence_cycle_named_not_dropped(self):
        out = expansion_planner(action="sequence", tasks=[
            {"id": "a", "depends_on": ["b"]},
            {"id": "b", "depends_on": ["a"]},
            {"id": "c", "depends_on": ["ghost"]}])
        self.assertEqual(sorted(out["cycle_named"]), ["a", "b"])
        self.assertIn("ghost", out["unknown_dependencies_named"])
        self.assertTrue(out["all_tasks_accounted"])

    def test_risk_scored_unmitigated_named(self):
        out = expansion_planner(action="risk", risks=[
            {"id": "r1", "likelihood": 1, "impact": 5,
             "unlikely": True},
            {"id": "r2", "likelihood": 5, "impact": 5,
             "mitigation": "breaker rotation"}])
        self.assertEqual(out["risks"][0]["id"], "r2")
        self.assertEqual(out["unlikely_count"], 1)
        self.assertEqual(out["unmitigated_named"], ["r1"])

    def test_risk_default_unlikely_register(self):
        out = expansion_planner(action="risk")
        self.assertGreaterEqual(out["total"], 10)
        self.assertEqual(out["unlikely_count"], out["total"])

    def test_coverage_unlikely_silent_skips_zero(self):
        out = expansion_planner(action="coverage", scenarios=[
            {"id": "a", "covered_by": "alpha"},
            {"id": "b", "likelihood": "unlikely"},
            {"id": "c", "gap": "missing", "unlikely": True}])
        self.assertEqual(out["silent_skips"], 0)
        self.assertEqual(out["covered"], 1)
        self.assertEqual(out["gaps_named"], 2)
        self.assertEqual(out["unlikely_total"], 2)
        births = [a["tool_birth_needed"] for a in out["accounted"]
                  if a["tool_birth_needed"]]
        self.assertEqual(len(births), 2)
        self.assertTrue(all(b["provisional"] for b in births))

    def test_coverage_claimed_cover_not_in_tools_named(self):
        out = expansion_planner(
            action="coverage", existing_tools=["alpha"],
            scenarios=[{"id": "a", "covered_by": "ghost_tool"}])
        self.assertEqual(out["covered"], 0)
        self.assertEqual(out["gaps_named"], 1)

    def test_coverage_default_unlikely_corpus(self):
        out = expansion_planner(action="coverage")
        self.assertGreaterEqual(out["unlikely_total"], 10)
        self.assertEqual(out["silent_skips"], 0)
        self.assertTrue(out["all_scenarios_accounted"])

    def test_plan_full_organ(self):
        out = expansion_planner(
            action="plan", goal="universal expansion",
            domains=["music", "legal"],
            existing_departments=["music"],
            scenarios=[{"id": "s1", "likelihood": "unlikely"}])
        self.assertTrue(out["ok"])
        self.assertGreater(out["new_count"], 0)
        self.assertTrue(out["all_tool_births_provisional"])
        self.assertGreater(out["tool_birth_count"], 0)
        self.assertFalse(out["built"])
        self.assertFalse(out["plan_is_bytes"])
        self.assertEqual(len(out["waves"]), 5)

    def test_verify_receipt_and_forgery(self):
        plan = expansion_planner(action="plan", goal="g")
        ok = expansion_planner(action="verify", receipt=plan)
        self.assertTrue(ok["valid"])
        forged = dict(plan, built=True, plan_is_bytes=True)
        bad = expansion_planner(action="verify", receipt=forged)
        self.assertFalse(bad["valid"])
        self.assertIn("plan_claimed_as_built_bytes", bad["critical"])

    def test_verify_fixture_claimed_live_critical(self):
        cov = expansion_planner(action="coverage", scenarios=[
            {"id": "a", "covered_by": "alpha"}])
        forged = dict(cov, fixture=True, live=True)
        bad = expansion_planner(action="verify", receipt=forged)
        self.assertFalse(bad["valid"])

    def test_caps_refused_named(self):
        out = expansion_planner(
            action="coverage",
            scenarios=[{"id": str(i)} for i in range(501)])
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "refused")
        out = expansion_planner(
            action="gap_scan", domains=[str(i) for i in range(201)])
        self.assertFalse(out["ok"])

    def test_secret_refused_not_echoed(self):
        out = expansion_planner(
            action="plan", goal="api_key='supersecretvalue123'")
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))

    def test_plain_words_route(self):
        out = expansion_planner(query="originate new departments please")
        self.assertEqual(out["action"], "departments")
        out = expansion_planner(query="unlikely scenario coverage")
        self.assertEqual(out["action"], "coverage")

    def test_unknown_action_refused(self):
        self.assertFalse(expansion_planner(action="bogus")["ok"])


if __name__ == "__main__":
    unittest.main()
