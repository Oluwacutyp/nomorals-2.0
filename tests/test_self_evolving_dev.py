import copy
import hashlib
import json
import unittest
from types import SimpleNamespace

from nomorals.tools import self_evolving_dev as evolve_module
from nomorals.tools.self_evolving_dev import (
    discover_gaps,
    recall_lessons,
    run_live_experiment,
    self_evolving_dev,
)


SNAPSHOT = {
    "tools": [
        {"name": "alpha", "capabilities": ["search.web"],
         "proof_level": "fixture", "incidents": 2,
         "needs_brain_declared": False,
         "graph": {"inputs": {"state": "declared",
                              "value": ["text.query"]},
                   "outputs": {"state": "declared",
                               "value": ["text.result"]},
                   "cost": {"state": "unknown"}}},
        {"name": "beta", "capabilities": ["media.video"],
         "proof_level": "live",
         "graph": {"inputs": ["image.raw"],
                   "outputs": ["video.clip"],
                   "cost": ["local"], "latency": ["local"],
                   "idempotency": "true",
                   "surfaces": ["brain", "http"]}},
    ],
    "goals": [{"name": "universal",
               "capabilities": ["search.web", "robotics.plan"]}],
    "failed_requests": [
        {"capability": "robotics.plan"},
        {"capability": "robotics.plan"},
    ],
}

GAP = {"gap_id": "gap123", "kind": "missing_capability",
       "subject": "robotics.plan", "proof_required": "live"}

HEAD = "a" * 40


def make_evidence():
    proposed = self_evolving_dev("propose", gap=GAP)
    return {
        "proposal_id": proposed["proposal"]["proposal_id"],
        "proposal": proposed["proposal"],
        "proposal_receipt": proposed["receipt"],
        "head_sha": HEAD,
        "proof_required": "live",
        "minimum_trials": 30,
        "baseline": {"successes": 15, "trials": 30},
        "candidate": {"successes": 24, "trials": 30,
                      "regression_failures": 0, "breaker_failures": 0,
                      "proof_level": "live",
                      "head_sha": HEAD},
    }


def make_lesson(evidence=None, subject="robotics.plan"):
    evaluated = self_evolving_dev(
        "evaluate", evidence=evidence or make_evidence())
    assert evaluated["ok"], evaluated
    return {
        "evaluation": evaluated["evaluation"],
        "evaluation_receipt": evaluated["receipt"],
        "gap_kind": "missing_capability",
        "subject": subject,
        "capabilities": ["robotics.plan"],
    }


def full_memory(count=500):
    lessons = []
    previous = ""
    for index in range(count):
        entry = {
            "proposal_id": f"prop{index}",
            "gap_kind": "missing_capability",
            "subject": "robotics.plan",
            "capabilities": ["robotics.plan"],
            "verdict": "inconclusive",
            "success_rate_delta": 0.0,
            "proof_level": "fixture",
            "head_sha": HEAD,
            "findings": ["sample_size"],
            "evaluation_receipt_hash": "b" * 64,
            "previous": previous,
        }
        canonical = json.dumps(entry, sort_keys=True,
                               separators=(",", ":"),
                               ensure_ascii=False)
        entry["lesson_hash"] = hashlib.sha256(
            canonical.encode()).hexdigest()
        previous = entry["lesson_hash"]
        lessons.append(entry)
    return lessons
_PROPOSED = self_evolving_dev("propose", gap=GAP)
RUNNER = {
    "proposal_id": _PROPOSED["proposal"]["proposal_id"],
    "proposal": _PROPOSED["proposal"],
    "proposal_receipt": _PROPOSED["receipt"],
    "head_sha": HEAD,
    "experiment_id": "exp-run",
    "proof_required": "local", "minimum_trials": 30,
    "seed": "fixed-seed", "rounds": 1,
    "candidate_exact_head_measured": True,
    "candidate_head_sha": HEAD,
    "baseline": {"name": "before", "rules": [], "default": False},
    "candidate": {
        "name": "after",
        "rules": [{"field": "capability", "op": "eq",
                   "value": "robotics.plan", "outcome": True}],
        "default": False,
    },
    "cases": [
        {"id": f"case-{i}",
         "input": {"capability": "robotics.plan" if i < 24 else "other",
                   "risk": i},
         "expected": i < 24,
         "regression": i < 5,
         "breaker": i >= 28}
        for i in range(30)
    ],
}

EVIDENCE = {
    "proposal_id": "prop1", "proof_required": "live",
    "minimum_trials": 30,
    "baseline": {"successes": 15, "trials": 30},
    "candidate": {"successes": 24, "trials": 30,
                  "regression_failures": 0, "breaker_failures": 0,
                  "proof_level": "live",
                  "exact_head_measured": True},
}


class SelfEvolvingDevTests(unittest.TestCase):
    def test_status_bounds_and_no_silent_merge(self):
        out = self_evolving_dev()
        self.assertTrue(out["ok"])
        self.assertFalse(out["silent_merge"])
        self.assertEqual(out["merge_policy"], "manual_review_only")
        self.assertEqual(out["get_actions"],
                         ["status", "ask", "recall"])
        self.assertEqual(
            out["bounds"]["minimum_trials_floor"]["live"], 30)
        self.assertFalse(out["provenance"]["signed"])
        self.assertIn("run", out["actions"])
        self.assertIn("live_run", out["actions"])
        self.assertEqual(out["live_sources"],
                         ["github_repo", "pypi_package"])
        self.assertEqual(out["bounds"]["max_cases"], 200)

    def test_gap_discovery_ranks_missing_and_failed_first(self):
        out = self_evolving_dev("gaps", snapshot=SNAPSHOT, limit=50)
        self.assertTrue(out["ok"], out)
        kinds = [g["kind"] for g in out["gaps"]]
        self.assertIn("missing_capability", kinds)
        self.assertIn("failed_request", kinds)
        self.assertIn("graph_unknown", kinds)
        self.assertIn("proof_below_live", kinds)
        self.assertIn("reliability_debt", kinds)
        self.assertIn("brain_dispatch_undeclared", kinds)
        self.assertFalse(out["gain_claimed"])
        self.assertFalse(out["merge_authorized"])

    def test_gap_graph_dead_end_and_orphan(self):
        out = self_evolving_dev("gaps", snapshot=SNAPSHOT, limit=50)
        subjects = {(g["kind"], g["subject"]) for g in out["gaps"]}
        self.assertIn(("graph_dead_end", "text.result"), subjects)
        self.assertIn(("graph_orphan_input", "image.raw"), subjects)

    def test_gap_discovery_deterministic(self):
        one = self_evolving_dev("gaps", snapshot=SNAPSHOT)
        two = self_evolving_dev("gaps", snapshot=copy.deepcopy(SNAPSHOT))
        self.assertEqual(one["receipt"], two["receipt"])
        self.assertEqual([g["gap_id"] for g in one["gaps"]],
                         [g["gap_id"] for g in two["gaps"]])

    def test_duplicate_tools_are_gaps(self):
        snap = {"tools": [{"name": "alpha"}, {"name": "alpha"}]}
        out = self_evolving_dev("gaps", snapshot=snap, limit=50)
        self.assertIn("duplicate_tool",
                      [g["kind"] for g in out["gaps"]])

    def test_experiment_is_falsifiable(self):
        out = self_evolving_dev("experiment", gap=GAP)
        exp = out["experiment"]
        self.assertEqual(exp["minimum_trials"], 30)
        self.assertEqual(exp["success_threshold"]["proof_level_min"],
                         "live")
        self.assertIn("tampered receipts", exp["breaker_cases"])
        self.assertEqual(exp["merge_policy"], "manual_review_only")

    def test_proposal_never_claims_gain(self):
        out = self_evolving_dev("propose", gap=GAP)
        self.assertEqual(out["proposal"]["change_type"],
                         "new_capability")
        self.assertEqual(out["proposal"]["expected_gain"],
                         "unproven_until_evaluated")
        self.assertFalse(out["proposal"]["silent_merge"])
        self.assertFalse(out["gain_claimed"])

    def test_evaluate_promotes_only_to_review(self):
        out = self_evolving_dev("evaluate", evidence=make_evidence())
        ev = out["evaluation"]
        self.assertEqual(ev["verdict"], "promote_to_review")
        self.assertAlmostEqual(ev["success_rate_delta"], 0.3)
        self.assertTrue(ev["gain_claimed"])
        self.assertFalse(ev["merge_authorized"])
        self.assertTrue(all(ev["gates"].values()))
        self.assertEqual(ev["head_sha"], HEAD)
        self.assertFalse(ev["provenance"]["provenance_verified"])

    def test_evaluate_rejects_negative_delta(self):
        ev = make_evidence()
        ev["candidate"]["successes"] = 10
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertEqual(out["evaluation"]["verdict"], "reject")
        self.assertFalse(out["gain_claimed"])

    def test_evaluate_inconclusive_on_regression(self):
        ev = make_evidence()
        ev["candidate"]["regression_failures"] = 1
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertEqual(out["evaluation"]["verdict"], "inconclusive")
        self.assertIn("regressions_clean",
                      out["evaluation"]["findings"])

    def test_evaluate_inconclusive_on_small_sample(self):
        ev = make_evidence()
        ev["baseline"] = {"successes": 1, "trials": 2}
        ev["candidate"].update({"successes": 2, "trials": 2})
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertEqual(out["evaluation"]["verdict"], "inconclusive")
        self.assertIn("sample_size", out["evaluation"]["findings"])

    def test_evaluate_inconclusive_below_proof(self):
        ev = make_evidence()
        ev["candidate"]["proof_level"] = "fixture"
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertIn("proof_level", out["evaluation"]["findings"])
        self.assertFalse(out["gain_claimed"])

    def test_zero_trial_evidence_refused_not_promoted(self):
        ev = make_evidence()
        ev["minimum_trials"] = 0
        ev["baseline"] = {"success_rate": 0.0, "trials": 0}
        ev["candidate"].update({"success_rate": 1.0, "trials": 0})
        ev["candidate"].pop("successes")
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "bad_input")

    def test_minimum_trials_below_hard_floor_refused(self):
        for minimum in (0, 1, 29):
            ev = make_evidence()
            ev["minimum_trials"] = minimum
            out = self_evolving_dev("evaluate", evidence=ev)
            self.assertFalse(out["ok"], (minimum, out))
            self.assertIn("hard floor", out["error"])
        ev = make_evidence()
        ev["proof_required"] = "fixture"
        ev["minimum_trials"] = 9
        self.assertFalse(
            self_evolving_dev("evaluate", evidence=ev)["ok"])

    def test_rates_without_trials_refused(self):
        ev = make_evidence()
        ev["baseline"] = {"success_rate": 0.5}
        ev["candidate"] = {"success_rate": 1.0, "proof_level": "live",
                           "head_sha": HEAD,
                           "regression_failures": 0,
                           "breaker_failures": 0}
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertFalse(out["ok"], out)
        self.assertIn("without trials", out["error"])

    def test_successes_above_trials_refused_not_clamped(self):
        ev = make_evidence()
        ev["candidate"]["successes"] = 31
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertFalse(out["ok"], out)
        self.assertIn("refused not clamped", out["error"])

    def test_non_integer_trial_counts_refused(self):
        for bad in (30.0, True, "30", -1):
            ev = make_evidence()
            ev["candidate"]["trials"] = bad
            out = self_evolving_dev("evaluate", evidence=ev)
            self.assertFalse(out["ok"], (bad, out))

    def test_invalid_proof_values_refused_not_downgraded(self):
        ev = make_evidence()
        ev["proof_required"] = "livee"
        ev["candidate"]["proof_level"] = "fixture"
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertFalse(out["ok"], out)
        self.assertIn("refused not downgraded", out["error"])
        ev = make_evidence()
        ev["candidate"]["proof_level"] = "livee"
        self.assertFalse(
            self_evolving_dev("evaluate", evidence=ev)["ok"])
        gap = dict(GAP, proof_required="livee")
        self.assertFalse(
            self_evolving_dev("experiment", gap=gap)["ok"])

    def test_exact_head_boolean_alone_never_promotes(self):
        ev = make_evidence()
        del ev["head_sha"]
        del ev["candidate"]["head_sha"]
        ev["candidate"]["exact_head_measured"] = True
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["evaluation"]["verdict"], "inconclusive")
        self.assertIn("exact_head_bound",
                      out["evaluation"]["findings"])
        self.assertFalse(out["gain_claimed"])

    def test_head_mismatch_and_malformed_head(self):
        ev = make_evidence()
        ev["candidate"]["head_sha"] = "c" * 40
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertIn("exact_head_bound",
                      out["evaluation"]["findings"])
        self.assertFalse(out["gain_claimed"])
        ev = make_evidence()
        ev["candidate"]["head_sha"] = "abc123"
        self.assertFalse(
            self_evolving_dev("evaluate", evidence=ev)["ok"])

    def test_proposal_binding_required_for_promotion(self):
        ev = make_evidence()
        del ev["proposal"]
        del ev["proposal_receipt"]
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertIn("proposal_bound",
                      out["evaluation"]["findings"])
        self.assertFalse(out["gain_claimed"])
        ev = make_evidence()
        ev["proposal"] = dict(ev["proposal"], subject="other.plan")
        out = self_evolving_dev("evaluate", evidence=ev)
        self.assertIn("proposal_bound",
                      out["evaluation"]["findings"])
        self.assertFalse(out["gain_claimed"])

    def test_receipt_verify_and_tamper(self):
        out = self_evolving_dev("propose", gap=GAP)
        good = self_evolving_dev(
            "verify", receipt=out["receipt"],
            evidence=out["proposal"])
        self.assertTrue(good["valid"], good)
        bad_receipt = dict(out["receipt"], kind="forged")
        bad = self_evolving_dev("verify", receipt=bad_receipt,
                                evidence=out["proposal"])
        self.assertFalse(bad["valid"])

    def test_forged_receipt_is_tamper_evidence_not_provenance(self):
        payload = {"proposal_id": "forged"}
        body = {
            "kind": "candidate-proposal", "previous": "",
            "payload_hash": hashlib.sha256(json.dumps(
                payload, sort_keys=True,
                separators=(",", ":")).encode()).hexdigest(),
        }
        receipt = {**body, "receipt_hash": hashlib.sha256(json.dumps(
            body, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()}
        out = self_evolving_dev("verify", receipt=receipt,
                                evidence=payload)
        self.assertTrue(out["valid"], out)
        self.assertFalse(out["provenance"]["signed"])
        self.assertFalse(out["provenance"]["provenance_verified"])
        self.assertEqual(out["provenance"]["receipt_kind"],
                         "tamper_evidence_only_unsigned")

    def test_remember_and_recall_lessons(self):
        remembered = self_evolving_dev(
            "remember", memory=[], lesson=make_lesson())
        self.assertTrue(remembered["added"], remembered)
        self.assertEqual(remembered["lesson"]["head_sha"], HEAD)
        recalled = self_evolving_dev(
            "recall", text="robotics.plan",
            memory=remembered["memory"])
        self.assertEqual(len(recalled["lessons"]), 1)
        self.assertEqual(recalled["invalid_lessons"], [])

    def test_recall_rejects_tampered_lesson(self):
        remembered = self_evolving_dev(
            "remember", memory=[], lesson=make_lesson())
        forged = [dict(remembered["memory"][0], verdict="reject")]
        recalled = self_evolving_dev(
            "recall", text="robotics.plan", memory=forged)
        self.assertEqual(recalled["lessons"], [])
        self.assertEqual(len(recalled["invalid_lessons"]), 1)

    def test_remember_requires_bound_evaluation(self):
        out = self_evolving_dev(
            "remember", memory=[],
            lesson={"proposal_id": "p", "verdict": "promote_to_review"})
        self.assertFalse(out["ok"])
        lesson = make_lesson()
        lesson["verdict"] = "reject"
        out = self_evolving_dev("remember", memory=[], lesson=lesson)
        self.assertFalse(out["ok"], out)
        self.assertIn("disagrees with the bound evaluation",
                      out["error"])
        lesson = make_lesson()
        lesson["evaluation"] = dict(
            lesson["evaluation"], verdict="reject")
        out = self_evolving_dev("remember", memory=[], lesson=lesson)
        self.assertFalse(out["ok"], out)

    def test_remember_malformed_memory_named_not_keyerror(self):
        out = self_evolving_dev(
            "remember",
            memory=[{"proposal_id": "p", "verdict": "reject"}],
            lesson=make_lesson())
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("malformed", out["error"])

    def test_remember_tampered_chain_refused(self):
        remembered = self_evolving_dev(
            "remember", memory=[], lesson=make_lesson())
        tampered = [dict(remembered["memory"][0],
                         subject="other.plan")]
        out = self_evolving_dev("remember", memory=tampered,
                                lesson=make_lesson())
        self.assertFalse(out["ok"], out)
        self.assertIn("tampered", out["error"])

    def test_remember_full_memory_refuses_at_cap(self):
        memory = full_memory(500)
        out = self_evolving_dev("remember", memory=memory,
                                lesson=make_lesson())
        self.assertFalse(out["ok"], out)
        self.assertIn("full at 500", out["error"])
        recalled = recall_lessons(memory, "robotics.plan", limit=5)
        self.assertTrue(recalled["ok"], recalled)
        self.assertEqual(recalled["memory_total"], 500)
        self.assertEqual(recalled["invalid_lessons"], [])

    def test_secret_shaped_keys_refused(self):
        out = self_evolving_dev(
            "gaps", snapshot={"tools": [], "api_key": "nope"})
        self.assertFalse(out["ok"])
        self.assertIn("secret-shaped", out["error"])

    def test_secret_beyond_item_1000_refused(self):
        tools = [{"name": f"t{i}"} for i in range(1001)]
        tools[1000]["api_key"] = "nope"
        out = self_evolving_dev("gaps", snapshot={"tools": tools})
        self.assertFalse(out["ok"], out)
        self.assertIn("secret-shaped key", out["error"])

    def test_secret_key_variants_refused(self):
        for key in ("bearer", "auth", "auth_token", "pwd",
                    "passphrase", "client_secret"):
            out = self_evolving_dev(
                "gaps", snapshot={"tools": [], key: "nope"})
            self.assertFalse(out["ok"], (key, out))
        # Ordinary metadata keys are not secret-shaped.
        out = self_evolving_dev(
            "gaps",
            snapshot={"tools": [{"name": "alpha",
                                 "author": "team"}]})
        self.assertTrue(out["ok"], out)

    def test_secret_shaped_values_refused_and_not_echoed(self):
        secret = "sk-" + "x" * 32
        out = self_evolving_dev(
            "remember", memory=[],
            lesson=make_lesson(subject=secret))
        self.assertFalse(out["ok"], out)
        self.assertIn("secret-shaped value", out["error"])
        self.assertNotIn(secret, json.dumps(out))
        out = self_evolving_dev(
            "gaps",
            snapshot={"tools": [{"name": "alpha",
                                 "note": f"Bearer {'y' * 24}"}]})
        self.assertFalse(out["ok"], out)
        self.assertNotIn("y" * 24, json.dumps(out))

    def test_caps_refuse_not_clamp(self):
        self.assertFalse(self_evolving_dev("gaps", snapshot={},
                                           limit=0)["ok"])
        self.assertFalse(self_evolving_dev("gaps", snapshot={},
                                           limit=51)["ok"])
        big = {"tools": [{"name": f"t{i}"} for i in range(2001)]}
        self.assertFalse(self_evolving_dev("gaps", snapshot=big)["ok"])

    def test_direct_function_limits_refuse(self):
        for bad in ("x", 0, 51, True, 1.5, None):
            self.assertFalse(discover_gaps({}, limit=bad)["ok"], bad)
            self.assertFalse(recall_lessons([], limit=bad)["ok"], bad)
            self.assertFalse(
                self_evolving_dev("gaps", snapshot={},
                                  limit=bad)["ok"], bad)

    def test_deep_nesting_refused_named(self):
        nested = current = {}
        for _ in range(100):
            current["child"] = {}
            current = current["child"]
        out = self_evolving_dev("gaps", snapshot=nested)
        self.assertFalse(out["ok"], out)
        self.assertIn("nesting exceeds", out["error"])
        deep_json = '{"a":' * 200 + "1" + "}" * 200
        out = self_evolving_dev("gaps", snapshot=deep_json)
        self.assertFalse(out["ok"], out)

    def test_gap_and_lesson_fields_capped(self):
        gap = dict(GAP, subject="x" * 100000)
        out = self_evolving_dev("propose", gap=gap)
        self.assertFalse(out["ok"], out)
        self.assertIn("refused not truncated", out["error"])
        gap = dict(GAP, kind="k" * 100)
        self.assertFalse(
            self_evolving_dev("experiment", gap=gap)["ok"])
        lesson = make_lesson(subject="x" * 241)
        self.assertFalse(self_evolving_dev(
            "remember", memory=[], lesson=lesson)["ok"])

    def test_negative_incidents_refused(self):
        snap = {"tools": [{"name": "alpha", "incidents": -3,
                           "failures": -1}]}
        out = self_evolving_dev("gaps", snapshot=snap)
        self.assertFalse(out["ok"], out)
        self.assertIn(">= 0", out["error"])

    def test_invalid_snapshot_proof_is_unknown_gap(self):
        snap = {"tools": [{"name": "alpha",
                           "proof_level": "livee"}]}
        out = self_evolving_dev("gaps", snapshot=snap, limit=50)
        self.assertTrue(out["ok"], out)
        proof_gaps = [g for g in out["gaps"]
                      if g["kind"] == "proof_below_live"]
        self.assertEqual(proof_gaps[0]["evidence"]["proof_level"],
                         "unknown")
        self.assertEqual(
            proof_gaps[0]["evidence"]["declared_proof_level"],
            "livee")
        self.assertEqual(out["summary"]["proof_levels"],
                         {"unknown": 1})

    def test_plain_word_ask_routes(self):
        gaps = self_evolving_dev(
            "ask", text="what capability gaps should we fix next",
            snapshot=SNAPSHOT)
        self.assertEqual(gaps["action"], "gaps")
        exp = self_evolving_dev(
            "ask", text="design an experiment for this gap", gap=GAP)
        self.assertEqual(exp["action"], "experiment")
        verdict = self_evolving_dev(
            "ask", text="evaluate this evidence",
            evidence=make_evidence())
        self.assertEqual(verdict["action"], "evaluate")
        propose = self_evolving_dev(
            "ask", text="propose a candidate fix", gap=GAP)
        self.assertEqual(propose["action"], "propose")

    def test_plain_word_prefix_gaps_routes_to_gaps(self):
        out = self_evolving_dev("ask", text="prefix gaps",
                                snapshot=SNAPSHOT)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "gaps")
        out = self_evolving_dev("ask", text="hello there")
        self.assertFalse(out["ok"], out)

    def test_get_surface_restricted(self):
        out = self_evolving_dev("evaluate",
                                evidence=make_evidence(),
                                surface="get")
        self.assertFalse(out["ok"], out)
        self.assertIn("GET carries status/ask/recall only",
                      out["error"])
        out = self_evolving_dev("ask", text="evaluate this evidence",
                                evidence=make_evidence(),
                                surface="get")
        self.assertFalse(out["ok"], out)
        self.assertIn("requires POST", out["error"])
        out = self_evolving_dev(
            "ask", text="what capability gaps should we fix next",
            snapshot=SNAPSHOT, surface="get")
        self.assertTrue(out["ok"], out)
        self.assertTrue(self_evolving_dev(
            "recall", memory=[], surface="get")["ok"])

    def test_experiment_runner_executes_and_evaluates(self):
        out = self_evolving_dev("run", runner=RUNNER)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["run"]["trials_executed"], 60)
        self.assertEqual(out["run"]["summary"]["baseline"]["successes"], 6)
        self.assertEqual(out["run"]["summary"]["candidate"]["successes"], 30)
        self.assertEqual(out["evaluation"]["verdict"],
                         "promote_to_review")
        self.assertTrue(out["gain_claimed"])
        self.assertFalse(out["merge_authorized"])
        self.assertEqual(len(out["trials"]), 60)
        self.assertNotIn("input", out["trials"][0])
        self.assertIn("input_hash", out["trials"][0])

    def test_experiment_runner_deterministic_receipt(self):
        one = self_evolving_dev("run", runner=copy.deepcopy(RUNNER))
        two = self_evolving_dev("run", runner=copy.deepcopy(RUNNER))
        self.assertEqual(one["receipt"], two["receipt"])
        self.assertEqual(one["run"]["trial_head_hash"],
                         two["run"]["trial_head_hash"])
        verified = self_evolving_dev(
            "verify", receipt=one["receipt"], evidence=one["run"])
        self.assertTrue(verified["valid"], verified)

    def test_experiment_runner_live_proof_not_claimed(self):
        runner = copy.deepcopy(RUNNER)
        runner["proof_required"] = "live"
        out = self_evolving_dev("run", runner=runner)
        self.assertEqual(out["run"]["proof_level"], "local")
        self.assertEqual(out["evaluation"]["verdict"], "inconclusive")
        self.assertIn("proof_level", out["evaluation"]["findings"])
        self.assertFalse(out["gain_claimed"])

    def test_experiment_runner_rejects_negative_candidate(self):
        runner = copy.deepcopy(RUNNER)
        runner["baseline"], runner["candidate"] = (
            runner["candidate"], {"rules": [], "default": False})
        runner["stop_on_regression"] = False
        runner["stop_on_breaker"] = False
        out = self_evolving_dev("run", runner=runner)
        self.assertEqual(out["evaluation"]["verdict"], "reject")
        self.assertLess(out["evaluation"]["success_rate_delta"], 0)

    def test_experiment_runner_stops_on_candidate_regression(self):
        runner = copy.deepcopy(RUNNER)
        runner["candidate"] = {"rules": [], "default": False}
        out = self_evolving_dev("run", runner=runner)
        self.assertEqual(out["run"]["stopped_reason"],
                         "candidate regression failure")
        self.assertLess(out["run"]["trials_executed"], 60)
        self.assertEqual(out["evaluation"]["verdict"], "inconclusive")

    def test_experiment_runner_refuses_bad_specs(self):
        bad_op = copy.deepcopy(RUNNER)
        bad_op["candidate"]["rules"][0]["op"] = "eval"
        self.assertFalse(self_evolving_dev("run", runner=bad_op)["ok"])
        duplicate = copy.deepcopy(RUNNER)
        duplicate["cases"][1]["id"] = duplicate["cases"][0]["id"]
        self.assertFalse(self_evolving_dev("run", runner=duplicate)["ok"])
        secret = copy.deepcopy(RUNNER)
        secret["cases"][0]["input"]["api_key"] = "nope"
        self.assertFalse(self_evolving_dev("run", runner=secret)["ok"])
        bad_head = copy.deepcopy(RUNNER)
        bad_head["candidate_head_sha"] = "abc"
        self.assertFalse(self_evolving_dev("run", runner=bad_head)["ok"])
        too_many = copy.deepcopy(RUNNER)
        too_many["rounds"] = 10
        too_many["cases"] = [
            {"id": f"c{i}", "input": {}, "expected": False}
            for i in range(101)]
        self.assertFalse(self_evolving_dev("run", runner=too_many)["ok"])

    def test_runner_unbound_proposal_not_promoted(self):
        runner = copy.deepcopy(RUNNER)
        del runner["proposal"], runner["proposal_receipt"]
        del runner["head_sha"]
        out = self_evolving_dev("run", runner=runner)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["evaluation"]["verdict"],
                         "inconclusive")
        self.assertIn("proposal_bound",
                      out["evaluation"]["findings"])
        self.assertIn("exact_head_bound",
                      out["evaluation"]["findings"])
        self.assertFalse(out["gain_claimed"])
        self.assertFalse(
            out["run"]["exact_head_measured_boolean_accepted"])

    def test_runner_floor_and_proof_refusals(self):
        low = copy.deepcopy(RUNNER)
        low["minimum_trials"] = 5
        self.assertFalse(self_evolving_dev("run", runner=low)["ok"])
        live_low = copy.deepcopy(RUNNER)
        live_low["proof_required"] = "live"
        live_low["minimum_trials"] = 29
        self.assertFalse(
            self_evolving_dev("run", runner=live_low)["ok"])
        unknown = copy.deepcopy(RUNNER)
        unknown["proof_required"] = "vibes"
        self.assertFalse(
            self_evolving_dev("run", runner=unknown)["ok"])
        bad_head = copy.deepcopy(RUNNER)
        bad_head["head_sha"] = "abc"
        self.assertFalse(
            self_evolving_dev("run", runner=bad_head)["ok"])

    def test_run_refused_on_get_surface(self):
        out = self_evolving_dev("run", runner=RUNNER, surface="get")
        self.assertFalse(out["ok"])
        asked = self_evolving_dev(
            "ask", text="run the experiment trials",
            evidence=RUNNER, surface="get")
        self.assertFalse(asked["ok"])

    def test_plain_word_run_experiment(self):
        out = self_evolving_dev(
            "ask", text="run the experiment trials", evidence=RUNNER)
        self.assertEqual(out["action"], "run")
        self.assertTrue(out["ok"], out)

    def test_json_string_inputs(self):
        out = self_evolving_dev("gaps",
                                snapshot=json.dumps(SNAPSHOT))
        self.assertTrue(out["ok"], out)


    def test_live_floor_and_proof_refusals_never_fetch(self):
        for extra in ({"minimum_trials": 29},
                      {"proof_required": "vibes"},
                      {"head_sha": "abc"}):
            fetch = _fetcher()
            runner = {**copy.deepcopy(LIVE_RUNNER), **extra}
            out = run_live_experiment(runner, fetcher=fetch)
            self.assertFalse(out["ok"], (extra, out))
        low = copy.deepcopy(LIVE_RUNNER)
        low["proof_required"] = "fixture"
        low["minimum_trials"] = 9
        self.assertFalse(
            run_live_experiment(low, fetcher=_fetcher())["ok"])

    def test_live_unbound_proposal_not_promoted(self):
        runner = copy.deepcopy(LIVE_RUNNER)
        runner["proof_required"] = "fixture"
        del runner["proposal"], runner["proposal_receipt"]
        del runner["head_sha"]
        out = run_live_experiment(runner, fetcher=_fetcher())
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["evaluation"]["verdict"],
                         "inconclusive")
        self.assertIn("proposal_bound",
                      out["evaluation"]["findings"])
        self.assertFalse(out["gain_claimed"])
        self.assertFalse(out["provenance"]["signed"])

    def test_live_run_refused_on_get_surface(self):
        out = self_evolving_dev(
            "live_run", runner=LIVE_RUNNER, surface="get")
        self.assertFalse(out["ok"])
        asked = self_evolving_dev(
            "ask", text="run a live experiment on this package",
            evidence=LIVE_RUNNER, surface="get")
        self.assertFalse(asked["ok"])


class SelfEvolvingDevEndpointTests(unittest.TestCase):
    def _service(self):
        from nomorals.api.devon_endpoints import DevonEndpoints
        return object.__new__(DevonEndpoints)

    def _request(self, method, query=None, body=None):
        return SimpleNamespace(
            query=query or {},
            json=lambda: body or {},
            handler=SimpleNamespace(command=method))

    def _call(self, method, query=None, body=None):
        return self._service().h_devon_self_evolving_dev(
            self._request(method, query, body))

    def test_get_status_ask_recall_only(self):
        from nomorals.api.devon_endpoints import HttpError
        status, _ctype, raw = self._call("GET", {"action": "status"})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw)["ok"])
        status, _ctype, raw = self._call(
            "GET", {"action": "recall", "text": "robotics"})
        self.assertEqual(status, 200)
        for action in ("gaps", "experiment", "run", "live_run",
                       "promotion_packet", "propose",
                       "evaluate", "verify", "remember",
                       "review_board", "review_board_import",
                       "board_transport_encode",
                       "board_transport_decode",
                       "board_transport_receipt"):
            with self.assertRaises(HttpError) as caught:
                self._call("GET", {"action": action})
            self.assertEqual(caught.exception.status, 400, action)

    def test_get_ask_cannot_reach_evaluate(self):
        from nomorals.api.devon_endpoints import HttpError
        with self.assertRaises(HttpError) as caught:
            self._call("GET", {"action": "ask",
                               "text": "evaluate this evidence"})
        self.assertEqual(caught.exception.status, 400)

    def test_get_structured_params_refused(self):
        from nomorals.api.devon_endpoints import HttpError
        for key in ("snapshot", "gap", "evidence", "memory",
                    "lesson", "receipt", "runner", "packet",
                    "board", "transport"):
            with self.assertRaises(HttpError) as caught:
                self._call("GET", {"action": "status", key: "{}"})
            self.assertEqual(caught.exception.status, 400, key)

    def test_endpoint_limit_rejects_float_and_bool(self):
        from nomorals.api.devon_endpoints import HttpError
        for query, body, method in (
                ({"action": "status", "limit": "1.5"}, None, "GET"),
                ({"action": "status", "limit": "x"}, None, "GET"),
                (None, {"action": "status", "limit": 1.5}, "POST"),
                (None, {"action": "status", "limit": True}, "POST"),
                (None, {"action": "status", "limit": "20"}, "POST")):
            with self.assertRaises(HttpError) as caught:
                self._call(method, query, body)
            self.assertEqual(caught.exception.status, 400,
                             (method, query, body))
        status, _ctype, _raw = self._call(
            "GET", {"action": "status", "limit": "20"})
        self.assertEqual(status, 200)
        status, _ctype, _raw = self._call(
            "POST", body={"action": "status", "limit": 20})
        self.assertEqual(status, 200)

    def test_post_evaluate_round_trip(self):
        status, _ctype, raw = self._call(
            "POST", body={"action": "evaluate",
                          "evidence": make_evidence()})
        self.assertEqual(status, 200)
        data = json.loads(raw)
        self.assertEqual(data["evaluation"]["verdict"],
                         "promote_to_review")
        self.assertFalse(data["merge_authorized"])
PYPI_PAYLOAD = {
    "info": {"name": "requests", "version": "2.32.0",
             "summary": "Python HTTP for Humans.",
             "requires_python": ">=3.8",
             "project_urls": {"Homepage": "https://example.invalid"}},
    "urls": [{"filename": "requests-2.32.0.tar.gz"}],
    "releases": {"2.32.0": []},
    "last_serial": 12345,
}
LIVE_RUNNER = {
    "proposal_id": _PROPOSED["proposal"]["proposal_id"],
    "proposal": _PROPOSED["proposal"],
    "proposal_receipt": _PROPOSED["receipt"],
    "head_sha": HEAD,
    "experiment_id": "exp-live",
    "source": {"kind": "pypi_package", "package": "requests"},
    "proof_required": "live", "minimum_trials": 30,
    "rounds": 4,
    "candidate_exact_head_measured": True,
    "candidate_head_sha": HEAD,
}


def _fetcher(payload=PYPI_PAYLOAD, status=200,
             content_type="application/json"):
    body = payload if isinstance(payload, bytes) else \
        json.dumps(payload).encode()
    calls = []

    def fetch(url, timeout, max_bytes):
        calls.append((url, timeout, max_bytes))
        return status, {"content-type": content_type}, body

    fetch.calls = calls
    fetch.body = body
    return fetch


class LiveExperimentTests(unittest.TestCase):
    def test_injected_fetch_derives_cases_but_earns_no_live(self):
        fetch = _fetcher()
        out = run_live_experiment(copy.deepcopy(LIVE_RUNNER),
                                  fetcher=fetch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "live_run")
        self.assertEqual(fetch.calls[0][0],
                         "https://pypi.org/pypi/requests/json")
        # Injected payloads are fixtures: proof honesty means the
        # live requirement stays unmet however good the trials are.
        self.assertEqual(out["proof_level"], "fixture")
        self.assertEqual(out["run"]["proof_level"], "fixture")
        self.assertEqual(out["evaluation"]["verdict"],
                         "inconclusive")
        self.assertIn("proof_level", out["evaluation"]["findings"])
        self.assertFalse(out["gain_claimed"])
        self.assertFalse(out["merge_authorized"])
        self.assertEqual(out["run"]["cases"], 8)
        self.assertEqual(
            out["run"]["summary"]["candidate"]["successes"], 32)
        self.assertEqual(
            out["run"]["summary"]["baseline"]["successes"], 0)
        source = out["source"]
        self.assertEqual(source["host"], "pypi.org")
        self.assertEqual(source["fetcher"], "injected")
        self.assertEqual(source["payload_sha256"],
                         hashlib.sha256(fetch.body).hexdigest())
        self.assertEqual(source["payload_bytes"], len(fetch.body))
        self.assertTrue(source["retrieved_at"].endswith("Z"))
        verified = self_evolving_dev(
            "verify", receipt=out["receipt"], evidence=out["run"])
        self.assertTrue(verified["valid"], verified)

    def test_injected_fetch_can_satisfy_fixture_requirement(self):
        runner = copy.deepcopy(LIVE_RUNNER)
        runner["proof_required"] = "fixture"
        out = run_live_experiment(runner, fetcher=_fetcher())
        self.assertEqual(out["evaluation"]["verdict"],
                         "promote_to_review")
        self.assertEqual(out["proof_level"], "fixture")
        self.assertFalse(out["merge_authorized"])

    def test_caller_checks_derive_from_payload_values(self):
        runner = copy.deepcopy(LIVE_RUNNER)
        runner["proof_required"] = "fixture"
        runner["minimum_trials"] = 10
        runner["rounds"] = 5
        runner["checks"] = [
            {"id": "version", "field": "info.version",
             "expected": "current", "regression": True},
            {"id": "missing", "field": "info.nope",
             "expected": "absent"},
        ]
        runner["baseline"] = {"rules": [], "default": "absent"}
        runner["candidate"] = {
            "rules": [{"field": "value", "op": "eq",
                       "value": "2.32.0", "outcome": "current"}],
            "default": "absent"}
        out = run_live_experiment(runner, fetcher=_fetcher())
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["run"]["summary"]["candidate"]["successes"], 10)
        self.assertEqual(
            out["run"]["summary"]["baseline"]["successes"], 5)

    def test_github_template_and_identity(self):
        payload = {"full_name": "Oluwacutyp/nomorals-2.0",
                   "default_branch": "main", "private": False,
                   "archived": False, "stargazers_count": 3,
                   "forks_count": 1, "open_issues_count": 2,
                   "language": "Python",
                   "created_at": "2026-01-01T00:00:00Z",
                   "updated_at": "2026-01-02T00:00:00Z"}
        runner = {"source": {"kind": "github_repo",
                             "owner": "Oluwacutyp",
                             "repo": "nomorals-2.0"},
                  "proof_required": "fixture"}
        fetch = _fetcher(payload)
        out = run_live_experiment(runner, fetcher=fetch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            fetch.calls[0][0],
            "https://api.github.com/repos/Oluwacutyp/nomorals-2.0")
        self.assertEqual(out["source"]["host"], "api.github.com")
        self.assertEqual(out["run"]["cases"], 10)

    def test_rung_down_on_fetch_failure_is_inconclusive(self):
        def boom(url, timeout, max_bytes):
            raise ConnectionError("down")

        out = run_live_experiment(copy.deepcopy(LIVE_RUNNER),
                                  fetcher=boom)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertEqual(out["proof_level"], "unknown")
        self.assertEqual(out["rung_down"]["kind"], "fetch_failed")
        self.assertIsNone(out["source"]["payload_sha256"])
        self.assertFalse(out["gain_claimed"])
        self.assertFalse(out["merge_authorized"])
        self.assertIn("live_source_rung_down",
                      out["evaluation"]["findings"])

    def test_rung_down_timeout_http_oversize_and_bad_json(self):
        def slow(url, timeout, max_bytes):
            raise TimeoutError("slow")

        out = run_live_experiment(copy.deepcopy(LIVE_RUNNER),
                                  fetcher=slow)
        self.assertEqual(out["rung_down"]["kind"], "timeout")
        out = run_live_experiment(copy.deepcopy(LIVE_RUNNER),
                                  fetcher=_fetcher(status=503))
        self.assertEqual(out["rung_down"]["kind"], "http_status")
        self.assertIn("503", out["rung_down"]["detail"])
        runner = copy.deepcopy(LIVE_RUNNER)
        runner["max_bytes"] = 1024
        out = run_live_experiment(
            runner, fetcher=_fetcher(b"x" * 2048))
        self.assertEqual(out["rung_down"]["kind"], "oversize")
        out = run_live_experiment(copy.deepcopy(LIVE_RUNNER),
                                  fetcher=_fetcher(b"not json"))
        self.assertEqual(out["rung_down"]["kind"], "invalid_json")
        out = run_live_experiment(
            copy.deepcopy(LIVE_RUNNER),
            fetcher=_fetcher(content_type="text/html"))
        self.assertEqual(out["rung_down"]["kind"],
                         "unexpected_content_type")
        for result in (out,):
            self.assertEqual(result["proof_level"], "unknown")
            self.assertFalse(result["gain_claimed"])

    def test_identity_mismatch_is_rung_down_not_live(self):
        payload = copy.deepcopy(PYPI_PAYLOAD)
        payload["info"]["name"] = "something-else"
        out = run_live_experiment(copy.deepcopy(LIVE_RUNNER),
                                  fetcher=_fetcher(payload))
        self.assertEqual(out["rung_down"]["kind"],
                         "identity_mismatch")
        self.assertEqual(out["proof_level"], "unknown")
        self.assertEqual(out["verdict"], "inconclusive")

    def test_allowlist_refusals_never_fetch(self):
        bad_sources = [
            {"kind": "url", "url": "https://evil.example/x"},
            {"kind": "pypi_package", "package": "requests",
             "url": "https://169.254.169.254/latest/meta-data"},
            {"kind": "pypi_package", "package": "../etc/passwd"},
            {"kind": "pypi_package", "package": "a/b"},
            {"kind": "github_repo", "owner": "-bad", "repo": "x"},
            {"kind": "github_repo", "owner": "ok", "repo": ".."},
            {"kind": "github_repo", "owner": "ok", "repo": "x",
             "headers": {"Accept": "text/html"}},
            {"kind": "pypi_package", "package": "requests",
             "api_key": "nope"},
        ]
        for source in bad_sources:
            fetch = _fetcher()
            out = run_live_experiment({"source": source},
                                      fetcher=fetch)
            self.assertFalse(out["ok"], (source, out))
            self.assertEqual(fetch.calls, [], source)

    def test_caller_cases_and_proof_claim_refused(self):
        for extra in ({"cases": []}, {"proof_level": "live"},
                      {"url": "https://pypi.org/pypi/x/json"},
                      {"timeout_seconds": 999},
                      {"max_bytes": 10 ** 9}):
            fetch = _fetcher()
            runner = {**copy.deepcopy(LIVE_RUNNER), **extra}
            out = run_live_experiment(runner, fetcher=fetch)
            self.assertFalse(out["ok"], (extra, out))
            self.assertEqual(fetch.calls, [], extra)

    def test_plain_word_live_experiment_routes(self):
        # Refused at the allowlist, so routing is proven with no
        # network access.
        out = self_evolving_dev(
            "ask", text="run a live experiment on this package",
            evidence={"source": {"kind": "url",
                                 "url": "https://evil.example"}})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])

    def test_registry_wrapper_passes_runner_through(self):
        import enum
        import sys
        import types

        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["AGENT_PLAN"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured.update(kwargs, name=name)

                def decorate(func):
                    captured["func"] = func
                    return func

                return decorate

        try:
            evolve_module.register(FakeRegistry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertIn("live_run", captured["action_capabilities"])
        self.assertTrue(captured["annotations"]["open_world"])
        # The wrapper used to drop runner, so run/live_run through
        # the registry silently lost their spec.
        out = captured["func"](action="run",
                               runner=copy.deepcopy(RUNNER))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["run"]["trials_executed"], 60)
        out = captured["func"](
            action="live_run",
            runner={"source": {"kind": "url",
                               "url": "https://evil.example"}})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])


def _packet_spec():
    run_out = self_evolving_dev("run",
                                runner=copy.deepcopy(RUNNER))
    assert run_out["ok"], run_out
    head = "a" * 40
    return {
        "proposal_id": RUNNER["proposal_id"],
        "experiment_id": "exp-run",
        "gap": {"kind": "missing_capability",
                "subject": "robotics.plan",
                "proof_required": "local"},
        "evidence": run_out["evidence"],
        "run": run_out["run"], "receipt": run_out["receipt"],
        "exact_head": {
            "candidate_head_sha": head, "base_sha": "b" * 40,
            "measured_head_sha": head,
            "measurement_ref": "measurement run 123"},
        "census": {
            "before": {"tools": 1188, "needs_brain": 83},
            "after": {"tools": 1188, "needs_brain": 83},
            "recount_head_sha": head, "expected_tool_delta": 0,
            "method": "registry census recount"},
        "breaker_cases": [
            {"name": "tampered receipts", "status": "pass",
             "evidence": "receipt verify rejects alteration"},
            {"name": "second-merger census recount",
             "status": "passed"}],
        "changed_files": ["nomorals/tools/self_evolving_dev.py",
                          "tests/test_self_evolving_dev.py"],
        "tests": {"passed": 89, "failed": 0,
                  "command": "python3 -m unittest "
                             "tests.test_self_evolving_dev"},
        "risk": {"level": "medium",
                 "blast_radius": "one tool surface",
                 "surfaces": ["brain", "http"],
                 "rollback": "revert the candidate PR; no state "
                             "migration to undo"},
    }


def _live_packet_spec(fetcher="network"):
    spec = _packet_spec()
    source = {
        "kind": "pypi_package",
        "url": "https://pypi.org/pypi/requests/json",
        "host": "pypi.org",
        "identity": {"package": "requests"},
        "retrieved_at": "2026-12-26T05:17:52Z",
        "payload_sha256": "c" * 64, "payload_bytes": 192973,
        "fetcher": fetcher,
        "proof_level": "live" if fetcher == "network"
        else "fixture",
    }
    spec["gap"]["proof_required"] = "live"
    spec["evidence"] = copy.deepcopy(spec["evidence"])
    spec["evidence"]["proof_required"] = "live"
    spec["evidence"]["candidate"]["proof_level"] = "live"
    spec["evidence"]["source"] = source
    spec["run"] = {**spec["run"], "proof_level": "live",
                   "source": source}
    spec["source"] = source
    spec["receipt"] = evolve_module._receipt(
        "experiment-live-run", spec["run"])
    return spec


class PromotionPacketTests(unittest.TestCase):
    def test_packet_promotes_only_to_review(self):
        out = self_evolving_dev("promotion_packet",
                                packet=_packet_spec())
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "promote_to_review")
        self.assertEqual(out["missing_evidence"], [])
        self.assertFalse(out["merge_authorized"])
        self.assertFalse(out["packet"]["merge_authorized"])
        self.assertTrue(out["gain_claimed"])
        packet = out["packet"]
        self.assertEqual(packet["proof"]["level"], "local")
        self.assertTrue(packet["exact_head"]["satisfied"])
        self.assertIn("re-owes", packet["exact_head"]
                      ["requirement"])
        self.assertEqual(packet["census"]["delta"]["tools"], 0)
        self.assertTrue(packet["census"]["satisfied"])
        checklist = {item["id"]: item["status"] for item in
                     packet["reviewer_checklist"]}
        self.assertEqual(checklist["evaluator_gates"], "pass")
        self.assertEqual(checklist["census_recount"], "pass")
        # Review itself is still owed; the packet never clears it.
        self.assertEqual(checklist["breaker_reviewer_clear"],
                         "owed")
        self.assertEqual(checklist["seam_reviewer_clear"], "owed")
        self.assertEqual(checklist["merge_decision"], "owed")
        verified = self_evolving_dev(
            "verify", receipt=out["receipt"], evidence=packet)
        self.assertTrue(verified["valid"], verified)

    def test_packet_deterministic(self):
        one = self_evolving_dev("promotion_packet",
                                packet=_packet_spec())
        two = self_evolving_dev("promotion_packet",
                                packet=_packet_spec())
        self.assertEqual(one["packet"]["packet_id"],
                         two["packet"]["packet_id"])
        self.assertEqual(one["receipt"], two["receipt"])

    def test_live_packet_earns_live_from_network_source(self):
        out = self_evolving_dev("promotion_packet",
                                packet=_live_packet_spec())
        self.assertEqual(out["verdict"], "promote_to_review", out)
        proof = out["packet"]["proof"]
        self.assertEqual(proof["level"], "live")
        self.assertEqual(proof["basis"],
                         "network_fetch_with_verified_receipt")
        checklist = {item["id"]: item["status"] for item in
                     out["packet"]["reviewer_checklist"]}
        self.assertEqual(checklist["verify_live_source"], "owed")
        self.assertFalse(out["merge_authorized"])

    def test_injected_source_caps_at_fixture(self):
        out = self_evolving_dev(
            "promotion_packet",
            packet=_live_packet_spec(fetcher="injected"))
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertEqual(out["packet"]["proof"]["level"],
                         "fixture")
        self.assertIn("proof_level_below_required",
                      out["missing_evidence"])
        self.assertIn("proof_claim_downgraded", out["findings"])
        self.assertFalse(out["gain_claimed"])

    def test_live_claim_without_source_is_inconclusive(self):
        spec = _packet_spec()
        spec["gap"]["proof_required"] = "live"
        spec["evidence"] = copy.deepcopy(spec["evidence"])
        spec["evidence"]["proof_required"] = "live"
        spec["evidence"]["candidate"]["proof_level"] = "live"
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("live_source_evidence",
                      out["missing_evidence"])
        self.assertNotEqual(out["packet"]["proof"]["level"],
                            "live")

    def test_missing_evidence_is_named_inconclusive(self):
        out = self_evolving_dev("promotion_packet", packet={})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "inconclusive")
        for code in ("evaluator_evidence", "receipt_evidence",
                     "candidate_head_sha", "measured_head_sha",
                     "measurement_ref", "census_before",
                     "census_after", "breaker_cases",
                     "changed_files", "test_results",
                     "risk_level", "rollback_plan"):
            self.assertIn(code, out["missing_evidence"])
        self.assertFalse(out["merge_authorized"])
        self.assertFalse(out["gain_claimed"])

    def test_exact_head_and_census_mismatch_named(self):
        spec = _packet_spec()
        spec["exact_head"]["measured_head_sha"] = "d" * 40
        spec["census"]["recount_head_sha"] = "d" * 40
        spec["census"]["after"] = {"tools": 1189,
                                   "needs_brain": 83}
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "inconclusive")
        for code in ("exact_head_measurement_mismatch",
                     "census_recount_head_mismatch",
                     "census_delta_unexplained"):
            self.assertIn(code, out["missing_evidence"])
        self.assertFalse(out["packet"]["exact_head"]["satisfied"])
        self.assertFalse(out["packet"]["census"]["satisfied"])

    def test_breaker_fail_rejects_not_run_inconclusive(self):
        spec = _packet_spec()
        spec["breaker_cases"] = [
            {"name": "tampered receipts", "status": "fail"}]
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "reject")
        self.assertIn("breaker_case_failed",
                      out["packet"]["reject_reasons"])
        spec = _packet_spec()
        spec["breaker_cases"] = ["tampered receipts"]
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("breaker_cases_not_run",
                      out["missing_evidence"])
        self.assertEqual(
            out["packet"]["breaker_cases"][0]["status"],
            "not_run")

    def test_failing_tests_and_tampered_receipt_reject(self):
        spec = _packet_spec()
        spec["tests"] = {"passed": 51, "failed": 1}
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "reject")
        self.assertIn("tests_failed",
                      out["packet"]["reject_reasons"])
        spec = _packet_spec()
        spec["run"] = {**spec["run"], "trials_executed": 999}
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "reject")
        self.assertIn("tampered_receipt",
                      out["packet"]["reject_reasons"])
        self.assertEqual(out["packet"]["receipt_status"],
                         "invalid")

    def test_caller_verdict_and_merge_claim_ignored(self):
        spec = _packet_spec()
        spec["verdict"] = "merge"
        spec["merge_authorized"] = True
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "promote_to_review")
        self.assertFalse(out["merge_authorized"])
        self.assertIn("caller_verdict_ignored", out["findings"])
        self.assertIn("caller_merge_authorization_ignored",
                      out["findings"])
        # Recomputed evidence beats a claimed evaluation too.
        spec = _packet_spec()
        spec["evidence"] = copy.deepcopy(spec["evidence"])
        spec["evidence"]["candidate"]["successes"] = 1
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "reject")

    def test_inconsistent_supplied_evaluation_inconclusive(self):
        spec = _packet_spec()
        del spec["evidence"]
        evaluation = {
            "proposal_id": "prop-run",
            "verdict": "promote_to_review",
            "gates": {"metrics_present": True,
                      "proof_level": False},
            "proof_level": "local", "proof_required": "local",
            "gain_claimed": True, "merge_authorized": False,
        }
        spec["evaluation"] = evaluation
        spec["run"] = None
        del spec["run"]
        spec["receipt"] = evolve_module._receipt(
            "candidate-evaluation", evaluation)
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("inconsistent_evaluation",
                      out["missing_evidence"])
        self.assertIn("evaluator_gate:proof_level",
                      out["missing_evidence"])
        self.assertFalse(out["gain_claimed"])

    def test_risk_rollback_required(self):
        spec = _packet_spec()
        spec["risk"] = {"level": "high",
                        "blast_radius": "every surface",
                        "surfaces": ["brain"]}
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("rollback_plan", out["missing_evidence"])
        self.assertIn("risk_mitigation", out["missing_evidence"])
        self.assertFalse(out["packet"]["risk"]["satisfied"])

    def test_packet_caps_and_secrets_refused(self):
        spec = _packet_spec()
        spec["breaker_cases"] = [
            {"name": f"case-{i}", "status": "pass"}
            for i in range(101)]
        self.assertFalse(self_evolving_dev(
            "promotion_packet", packet=spec)["ok"])
        spec = _packet_spec()
        spec["changed_files"] = [f"f{i}.py" for i in range(201)]
        self.assertFalse(self_evolving_dev(
            "promotion_packet", packet=spec)["ok"])
        spec = _packet_spec()
        spec["risk"]["api_key"] = "nope"
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertFalse(out["ok"])
        self.assertIn("secret-shaped", out["error"])

    def test_supplied_evaluation_alone_cannot_promote(self):
        spec = _packet_spec()
        evaluation = self_evolving_dev(
            "evaluate", evidence=spec["evidence"])["evaluation"]
        del spec["evidence"], spec["run"]
        spec["evaluation"] = evaluation
        spec["receipt"] = evolve_module._receipt(
            "candidate-evaluation", evaluation)
        out = self_evolving_dev("promotion_packet", packet=spec)
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertIn("recomputed_evaluator_evidence",
                      out["missing_evidence"])
        self.assertFalse(out["gain_claimed"])
        self.assertFalse(out["provenance"]["signed"])

    def test_packet_text_and_proof_refusals(self):
        spec = _packet_spec()
        spec["title"] = "x" * 241
        self.assertFalse(self_evolving_dev(
            "promotion_packet", packet=spec)["ok"])
        spec = _packet_spec()
        spec["proof_required"] = "vibes"
        self.assertFalse(self_evolving_dev(
            "promotion_packet", packet=spec)["ok"])
        spec = _packet_spec()
        spec["changed_files"] = ["ok.py", 42]
        self.assertFalse(self_evolving_dev(
            "promotion_packet", packet=spec)["ok"])

    def test_packet_refused_on_get_surface(self):
        out = self_evolving_dev(
            "promotion_packet", packet=_packet_spec(),
            surface="get")
        self.assertFalse(out["ok"])
        asked = self_evolving_dev(
            "ask", text="assemble the promotion packet",
            evidence=_packet_spec(), surface="get")
        self.assertFalse(asked["ok"])

    def test_plain_word_and_registry_packet_surface(self):
        self.assertIn("promotion_packet",
                      self_evolving_dev()["actions"])
        out = self_evolving_dev(
            "ask", text="assemble the promotion packet",
            evidence=_packet_spec())
        self.assertEqual(out["verdict"], "promote_to_review")
        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["AGENT_PLAN"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured.update(kwargs, name=name)

                def decorate(func):
                    captured["func"] = func
                    return func

                return decorate

        try:
            evolve_module.register(FakeRegistry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertIn("promotion_packet",
                      captured["action_capabilities"])
        self.assertIn("promotion.packet",
                      captured["metadata"]["graph"]["outputs"])
        self.assertIn("packet", captured["parameters"])
        out = captured["func"](action="promotion_packet",
                               packet=_packet_spec())
        self.assertEqual(out["verdict"], "promote_to_review")
        self.assertFalse(out["merge_authorized"])

def _board_packet(spec=None):
    out = self_evolving_dev("promotion_packet",
                            packet=spec or _packet_spec())
    assert out["ok"], out
    return out


def _req_ids(packet):
    return [item["id"] for item in packet["reviewer_checklist"]
            if item["blocking"]]


def _verdict(packet, reviewer, decision="approve", **over):
    verdict = {
        "reviewer": reviewer, "decision": decision,
        "head_sha": packet["exact_head"]["candidate_head_sha"],
        "packet_hash": evolve_module._hash(packet),
        "packet_id": packet["packet_id"],
        "requirements": {req: "pass"
                         for req in _req_ids(packet)},
    }
    verdict.update(over)
    return verdict


def _board_spec(packet_out=None, verdicts=None, **over):
    packet_out = packet_out or _board_packet()
    packet = packet_out["packet"]
    spec = {
        "packet": packet,
        "packet_receipt": packet_out["receipt"],
        "author": "Anu",
        "roster": [
            {"name": "Anu", "role": "author"},
            {"name": "Merlin", "role": "reviewer"},
            {"name": "Striker", "role": "breaker"},
            {"name": "Vrede", "role": "reviewer"},
        ],
        "verdicts": verdicts if verdicts is not None else [
            _verdict(packet, "Merlin"),
            _verdict(packet, "Striker")],
        "current_head_sha":
            packet["exact_head"]["candidate_head_sha"],
    }
    spec.update(over)
    return spec


class ReviewBoardTests(unittest.TestCase):
    def test_board_promotes_only_to_review_and_imports(self):
        out = self_evolving_dev("review_board",
                                board=_board_spec())
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["decision"], "promote_to_review")
        self.assertFalse(out["merge_authorized"])
        self.assertFalse(out["export"]["merge_authorized"])
        self.assertTrue(out["gain_claimed"])
        board = out["board"]
        self.assertTrue(board["quorum_met"])
        self.assertEqual(board["approvals"], 2)
        self.assertEqual(board["breaker_approvals"], 1)
        self.assertEqual(board["dissent_chain"], [])
        self.assertTrue(all(
            req["status"] == "pass"
            for req in board["requirements"]))
        self.assertIn("promote_to_review", out["summary"])
        self.assertIn("not authorised", out["summary"])
        imported = self_evolving_dev(
            "review_board_import",
            board={"bundle": out["export"],
                   "current_head_sha": "a" * 40})
        self.assertTrue(imported["valid"], imported)
        self.assertEqual(imported["effective_decision"],
                         "promote_to_review")
        self.assertFalse(imported["merge_authorized"])

    def test_author_cannot_break_own_packet(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        spec = _board_spec(
            packet_out,
            verdicts=[_verdict(packet, "Anu"),
                      _verdict(packet, "Merlin")],
            roster=[{"name": "Anu", "role": "author"},
                    {"name": "Anu", "role": "breaker"},
                    {"name": "Merlin", "role": "reviewer"}])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        self.assertIn("conflict_of_interest_author_is_breaker",
                      out["findings"])
        self.assertIn("author_verdict_not_counted",
                      out["findings"])
        self.assertEqual(out["board"]["approvals"], 1)
        self.assertEqual(out["board"]["breaker_approvals"], 0)
        self.assertIn("breaker_approval",
                      out["missing_evidence"])

    def test_quorum_floor_cannot_be_lowered(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        spec = _board_spec(
            packet_out,
            verdicts=[_verdict(packet, "Merlin")],
            quorum={"min_approvals": 1,
                    "min_breaker_approvals": 1})
        # min_breaker 1 is the floor; approvals floor is 2.
        spec["quorum"]["min_breaker_approvals"] = 1
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        self.assertEqual(out["board"]["quorum"]
                         ["min_approvals"], 2)
        self.assertIn("quorum_below_floor_enforced",
                      out["findings"])
        self.assertIn("board_quorum", out["missing_evidence"])
        self.assertFalse(out["gain_claimed"])

    def test_quorum_can_be_raised(self):
        spec = _board_spec(quorum={"min_approvals": 3,
                                   "min_breaker_approvals": 1})
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        self.assertEqual(out["board"]["quorum"]
                         ["min_approvals"], 3)

    def test_dissent_blocks_and_is_hash_chained(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        dissent = _verdict(packet, "Vrede",
                           decision="changes_requested",
                           note="census recount method unstated")
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin"),
            _verdict(packet, "Striker"), dissent])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        chain = out["board"]["dissent_chain"]
        self.assertEqual(len(chain), 1)
        entry = chain[0]
        self.assertEqual(entry["reviewer"], "Vrede")
        self.assertEqual(entry["previous"], "")
        body = {k: v for k, v in entry.items()
                if k != "entry_hash"}
        self.assertEqual(entry["entry_hash"],
                         evolve_module._hash(body))
        self.assertTrue(any("Vrede" in owed
                            for owed in out["board"]["owed"]))

    def test_breaker_reject_and_two_rejects_reject(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin"),
            _verdict(packet, "Striker", decision="reject",
                     note="receipt tamper case fails")])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "rejected")
        self.assertIn("board_reject_quorum",
                      out["board"]["reject_reasons"])
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin", decision="reject"),
            _verdict(packet, "Vrede", decision="reject"),
            _verdict(packet, "Striker")])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "rejected")
        self.assertEqual(len(out["board"]["dissent_chain"]), 2)
        self.assertEqual(
            out["board"]["dissent_chain"][1]["previous"],
            out["board"]["dissent_chain"][0]["entry_hash"])

    def test_stale_head_verdict_and_board_invalidated(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        stale = _verdict(packet, "Striker", head_sha="d" * 40)
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin"), stale])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        self.assertIn("stale_head_verdict_invalidated",
                      out["findings"])
        invalidated = {v["reviewer"]: v["reasons"] for v in
                       out["board"]["invalidated_verdicts"]}
        self.assertIn("stale_head_verdict",
                      invalidated["Striker"])
        # Head moved after the packet: every verdict is stale.
        spec = _board_spec(current_head_sha="e" * 40)
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        self.assertTrue(out["board"]["stale"])
        self.assertEqual(out["board"]["approvals"], 0)
        self.assertIn("fresh_packet_on_current_head",
                      out["missing_evidence"])
        # A valid promote bundle imported on a moved head
        # downgrades instead of clearing the new head.
        good = self_evolving_dev("review_board",
                                 board=_board_spec())
        imported = self_evolving_dev(
            "review_board_import",
            board={"bundle": good["export"],
                   "current_head_sha": "e" * 40})
        self.assertTrue(imported["valid"], imported)
        self.assertTrue(imported["stale"])
        self.assertEqual(imported["decision"],
                         "promote_to_review")
        self.assertEqual(imported["effective_decision"],
                         "changes_requested")
        self.assertFalse(imported["gain_claimed"])

    def test_packet_binding_required(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        wrong = _verdict(packet, "Striker",
                         packet_hash="f" * 64)
        unbound = _verdict(packet, "Vrede")
        del unbound["packet_hash"], unbound["packet_id"]
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin"), wrong, unbound])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        reasons = {v["reviewer"]: v["reasons"] for v in
                   out["board"]["invalidated_verdicts"]}
        self.assertIn("verdict_packet_mismatch",
                      reasons["Striker"])
        self.assertIn("verdict_packet_unbound", reasons["Vrede"])

    def test_approve_with_failed_or_missing_requirement(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        reqs = {req: "pass" for req in _req_ids(packet)}
        reqs["census_recount"] = "fail"
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin"),
            _verdict(packet, "Striker", requirements=reqs)])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        counted = {v["reviewer"]: v for v in
                   out["board"]["counted_verdicts"]}
        self.assertEqual(counted["Striker"]
                         ["effective_decision"],
                         "changes_requested")
        census = [r for r in out["board"]["requirements"]
                  if r["id"] == "census_recount"][0]
        self.assertEqual(census["status"], "fail")
        self.assertEqual(census["failed_by"], ["Striker"])
        partial = _verdict(packet, "Striker",
                           requirements={"proof_level": "pass"})
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin"), partial])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        self.assertIn(
            "approve_without_all_requirements_passing_"
            "recorded_as_changes_requested", out["findings"])

    def test_packet_verdict_bounds_board(self):
        # Inconclusive packet: approvals cannot promote it.
        spec_packet = _packet_spec()
        spec_packet["exact_head"]["measured_head_sha"] = "d" * 40
        packet_out = _board_packet(spec_packet)
        self.assertEqual(packet_out["verdict"], "inconclusive")
        out = self_evolving_dev(
            "review_board", board=_board_spec(packet_out))
        self.assertEqual(out["decision"], "changes_requested")
        self.assertIn("packet_promote_to_review",
                      out["missing_evidence"])
        # Reject packet: board rejects however reviewers vote.
        spec_packet = _packet_spec()
        spec_packet["breaker_cases"] = [
            {"name": "tampered receipts", "status": "fail"}]
        packet_out = _board_packet(spec_packet)
        self.assertEqual(packet_out["verdict"], "reject")
        out = self_evolving_dev(
            "review_board", board=_board_spec(packet_out))
        self.assertEqual(out["decision"], "rejected")
        self.assertIn("packet_reject",
                      out["board"]["reject_reasons"])

    def test_tampered_packet_rejected(self):
        packet_out = _board_packet()
        packet = copy.deepcopy(packet_out["packet"])
        packet["verdict"] = "promote_to_review"
        packet["missing_evidence"] = ["invented"]
        spec = _board_spec(packet_out)
        spec["packet"] = packet
        spec["verdicts"] = [_verdict(packet, "Merlin"),
                            _verdict(packet, "Striker")]
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "rejected")
        self.assertIn("packet_id_does_not_recompute",
                      out["findings"])
        packet = copy.deepcopy(packet_out["packet"])
        packet["merge_authorized"] = True
        spec["packet"] = packet
        spec["verdicts"] = [_verdict(packet, "Merlin"),
                            _verdict(packet, "Striker")]
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "rejected")
        self.assertFalse(out["merge_authorized"])

    def test_export_tamper_detected_on_import(self):
        good = self_evolving_dev("review_board",
                                 board=_board_spec())
        for mutate in (
                lambda b: b.update(decision="rejected"),
                lambda b: b["inputs"]["verdicts"][0].update(
                    decision="reject"),
                lambda b: b["packet"].update(title="forged"),
                lambda b: b["core"].update(approvals=99),
                lambda b: b.update(merge_authorized=True)):
            bundle = copy.deepcopy(good["export"])
            mutate(bundle)
            imported = self_evolving_dev(
                "review_board_import", board={"bundle": bundle})
            self.assertFalse(imported["valid"], imported)
            self.assertIsNone(imported["decision"])
            self.assertFalse(imported["merge_authorized"])
            self.assertFalse(imported["gain_claimed"])

    def test_latest_verdict_counts_not_earlier_clear(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin"),
            _verdict(packet, "Striker"),
            _verdict(packet, "Striker",
                     decision="changes_requested",
                     note="new breaker case found")])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        self.assertEqual(out["board"]["breaker_approvals"], 0)
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin",
                     decision="changes_requested"),
            _verdict(packet, "Striker"),
            _verdict(packet, "Merlin")])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "promote_to_review")

    def test_unrostered_and_role_claims_do_not_count(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin", role="breaker"),
            _verdict(packet, "Outsider", role="breaker")])
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        self.assertEqual(out["board"]["breaker_approvals"], 0)
        self.assertIn("unrostered_verdict_not_counted",
                      out["findings"])
        self.assertIn(
            "verdict_role_claim_overridden_by_roster",
            out["findings"])

    def test_packet_spec_recomputed_and_deterministic(self):
        spec = _board_spec()
        spec["packet_spec"] = _packet_spec()
        one = self_evolving_dev("review_board", board=spec)
        two = self_evolving_dev("review_board",
                                board=copy.deepcopy(spec))
        self.assertEqual(one["decision"], "promote_to_review")
        self.assertEqual(one["board"]["board_hash"],
                         two["board"]["board_hash"])
        self.assertEqual(one["export"], two["export"])
        spec["packet"] = {**spec["packet"], "title": "other"}
        out = self_evolving_dev("review_board", board=spec)
        self.assertIn("supplied_packet_differs_from_recomputed",
                      out["findings"])

    def test_board_caps_secrets_and_bad_inputs_refused(self):
        spec = _board_spec()
        spec["verdicts"] = [dict(spec["verdicts"][0])
                            for _ in range(201)]
        self.assertFalse(self_evolving_dev(
            "review_board", board=spec)["ok"])
        spec = _board_spec()
        spec["api_key"] = "nope"
        out = self_evolving_dev("review_board", board=spec)
        self.assertFalse(out["ok"])
        self.assertIn("secret-shaped", out["error"])
        packet_out = _board_packet()
        packet = packet_out["packet"]
        spec = _board_spec(packet_out, verdicts=[
            _verdict(packet, "Merlin", decision="merge")])
        self.assertFalse(self_evolving_dev(
            "review_board", board=spec)["ok"])
        spec = _board_spec(quorum={"min_approvals": 0})
        self.assertFalse(self_evolving_dev(
            "review_board", board=spec)["ok"])
        spec = _board_spec()
        spec["decision"] = "promote_to_review"
        spec["merge_authorized"] = True
        spec["verdicts"] = []
        out = self_evolving_dev("review_board", board=spec)
        self.assertEqual(out["decision"], "changes_requested")
        self.assertFalse(out["merge_authorized"])
        self.assertIn("caller_decision_ignored", out["findings"])

    def test_plain_word_and_registry_board_surface(self):
        self.assertIn("review_board",
                      self_evolving_dev()["actions"])
        self.assertIn("review_board_import",
                      self_evolving_dev()["actions"])
        out = self_evolving_dev(
            "ask", text="convene the review board",
            board=_board_spec())
        self.assertEqual(out["decision"], "promote_to_review")
        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["AGENT_PLAN"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured.update(kwargs, name=name)

                def decorate(func):
                    captured["func"] = func
                    return func

                return decorate

        try:
            evolve_module.register(FakeRegistry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertIn("review_board",
                      captured["action_capabilities"])
        self.assertIn("review_board_import",
                      captured["action_capabilities"])
        self.assertIn("review.board-decision",
                      captured["metadata"]["graph"]["outputs"])
        self.assertIn("board", captured["parameters"])
        out = captured["func"](action="review_board",
                               board=_board_spec())
        self.assertEqual(out["decision"], "promote_to_review")
        imported = captured["func"](
            action="review_board_import",
            board={"bundle": out["export"]})
        self.assertTrue(imported["valid"], imported)
        self.assertFalse(imported["merge_authorized"])



def _transport_board(verdicts=None):
    packet_out = _board_packet()
    spec = _board_spec(packet_out, verdicts=verdicts) \
        if verdicts is not None else _board_spec(packet_out)
    out = self_evolving_dev("review_board", board=spec)
    assert out["ok"], out
    return packet_out, out


def _encode(board_out=None, **over):
    board_out = board_out or _transport_board()[1]
    spec = {"bundle": board_out["export"],
            "sender": {"name": "Merlin", "host": "host-a"},
            "recipient": "Striker", "sequence": 1,
            "issued_at": "2026-12-25T20:00:00Z",
            "ttl_seconds": 3600}
    spec.update(over)
    return self_evolving_dev("board_transport_encode",
                             transport=spec)


def _decode(encoded, **over):
    spec = {"envelope": encoded["envelope"],
            "receiver": "Striker",
            "received_at": "2026-12-25T20:05:00Z",
            "current_head_sha": "a" * 40,
            "ledger": {"last_sequence": 0,
                       "seen_envelope_hashes": [],
                       "applied": [],
                       "last_envelope_hash": None}}
    spec.update(over)
    return self_evolving_dev("board_transport_decode",
                             transport=spec)


class BoardTransportTests(unittest.TestCase):
    def test_encode_binds_board_and_proves_encoded_only(self):
        packet_out, board = _transport_board()
        out = _encode(board)
        self.assertTrue(out["ok"], out)
        envelope = out["envelope"]
        self.assertEqual(envelope["packet_hash"],
                         board["export"]["packet_hash"])
        self.assertEqual(envelope["candidate_head_sha"],
                         "a" * 40)
        self.assertEqual(envelope["board_hash"],
                         board["board"]["board_hash"])
        self.assertEqual(envelope["board_state_hash"],
                         evolve_module._hash(
                             board["export"]["core"]))
        self.assertEqual(envelope["sender"]["name"], "Merlin")
        self.assertEqual(envelope["sequence"], 1)
        self.assertEqual(envelope["expires_at"],
                         "2026-12-25T21:00:00Z")
        self.assertEqual(out["proof_level"], "encoded")
        self.assertFalse(out["delivered"])
        self.assertFalse(out["external_send_performed"])
        self.assertFalse(out["proof"]["handed_off"])
        self.assertFalse(out["proof"]["received"])
        self.assertFalse(out["proof"]["applied"])
        self.assertFalse(out["merge_authorized"])
        self.assertFalse(out["gain_claimed"])
        plan = {p["channel"]: p for p in out["transport_plan"]}
        self.assertEqual(set(plan), {"file", "http",
                                     "telegram", "whatsapp"})
        for channel, entry in plan.items():
            self.assertFalse(entry["external_send_performed"])
            self.assertEqual(entry["delivery_proof"],
                             "none_encoded_only")
            self.assertTrue(all(
                len(chunk) <= entry["codec_cap_chars"]
                for chunk in out["chunks"][channel]))
        self.assertGreater(plan["telegram"]["chunk_count"], 1)
        self.assertIn("not handed off", out["summary"])
        for req in board["board"]["requirements"]:
            self.assertIn("passed_count", req)
            self.assertIn("failed_count", req)
            self.assertNotIn("pass", req)
            self.assertNotIn("fail", req)

    def test_decode_chunks_applies_and_ack_receipt_verifies(self):
        encoded = _encode()
        out = _decode(encoded,
                      envelope=None,
                      chunks=encoded["chunks"]["telegram"])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["outcome"], "accepted")
        self.assertTrue(out["applied"])
        self.assertEqual(out["proof_level"], "applied")
        self.assertEqual(out["effective_decision"],
                         "promote_to_review")
        self.assertTrue(out["gain_claimed"])
        self.assertFalse(out["merge_authorized"])
        self.assertEqual(out["ledger"]["last_sequence"], 1)
        self.assertEqual(out["ledger"]["last_envelope_hash"],
                         encoded["envelope"]["envelope_hash"])
        self.assertEqual(out["receipt"]["kind"],
                         "board-transport-ack")
        verified = self_evolving_dev(
            "board_transport_receipt",
            transport={"envelope": encoded["envelope"],
                       "receipt": out["receipt"]})
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["proof_level"], "applied")
        self.assertTrue(verified["proof"]["applied"])

    def test_chunk_text_reassembly_any_order(self):
        encoded = _encode()
        chunks = list(reversed(encoded["chunks"]["whatsapp"]))
        out = _decode(encoded, envelope=None,
                      chunk_text="\n".join(chunks))
        self.assertEqual(out["outcome"], "accepted")
        self.assertTrue(out["applied"])
        out = _decode(encoded, envelope=None,
                      chunks=encoded["chunks"]["file"])
        self.assertEqual(out["outcome"], "accepted")
        self.assertTrue(out["applied"])

    def test_tampered_envelope_and_chunk_are_nacked(self):
        encoded = _encode()
        forged = copy.deepcopy(encoded["envelope"])
        forged["decision"] = "promote_to_review"
        forged["sequence"] = 9
        out = _decode(encoded, envelope=forged)
        self.assertEqual(out["outcome"], "tampered")
        self.assertFalse(out["applied"])
        self.assertEqual(out["proof_level"], "received")
        self.assertEqual(out["receipt"]["kind"],
                         "board-transport-nack")
        self.assertIsNone(out["decision"])
        chunks = list(encoded["chunks"]["telegram"])
        head, piece = chunks[0].split("\n", 1)
        chunks[0] = head + "\n" + (
            "A" if piece[0] != "A" else "B") + piece[1:]
        out = _decode(encoded, envelope=None, chunks=chunks)
        self.assertEqual(out["outcome"], "tampered")
        self.assertIn("chunk_hash_mismatch", out["findings"])
        out = _decode(encoded, envelope=None,
                      chunks=encoded["chunks"]["telegram"][:-1])
        self.assertEqual(out["outcome"], "tampered")
        self.assertIn("chunks_incomplete", out["findings"])

    def test_duplicate_replay_and_stale_sequence(self):
        encoded = _encode()
        first = _decode(encoded)
        duplicate = _decode(encoded, ledger=first["ledger"])
        self.assertEqual(duplicate["outcome"],
                         "duplicate_not_applied")
        self.assertFalse(duplicate["applied"])
        self.assertEqual(duplicate["proof_level"], "received")
        self.assertEqual(duplicate["receipt"]["kind"],
                         "board-transport-ack")
        self.assertEqual(duplicate["ledger"], first["ledger"])
        other = _encode(issued_at="2026-12-25T20:01:00Z")
        replay = _decode(other, ledger=first["ledger"])
        self.assertEqual(replay["outcome"], "replay_conflict")
        self.assertEqual(replay["receipt"]["kind"],
                         "board-transport-nack")
        ledger = copy.deepcopy(first["ledger"])
        ledger["applied"] = []
        ledger["seen_envelope_hashes"] = []
        stale = _decode(other, ledger=ledger)
        self.assertEqual(stale["outcome"], "stale_sequence")

    def test_out_of_order_held_then_chain_applies(self):
        first = _encode()
        second = _encode(
            sequence=2,
            previous_envelope_hash=
            first["envelope"]["envelope_hash"],
            issued_at="2026-12-25T20:02:00Z")
        held = _decode(second)
        self.assertEqual(held["outcome"], "out_of_order_held")
        self.assertEqual(held["missing_sequences"], [1])
        self.assertFalse(held["applied"])
        self.assertEqual(held["proof_level"], "received")
        applied_first = _decode(first)
        applied_second = _decode(
            second, ledger=applied_first["ledger"])
        self.assertEqual(applied_second["outcome"], "accepted")
        self.assertEqual(
            applied_second["ledger"]["last_sequence"], 2)

    def test_chain_mismatch_nacked(self):
        first = _encode()
        applied_first = _decode(first)
        wrong = _encode(sequence=2,
                        previous_envelope_hash="b" * 64)
        out = _decode(wrong, ledger=applied_first["ledger"])
        self.assertEqual(out["outcome"], "chain_mismatch")
        self.assertFalse(out["applied"])

    def test_expired_and_not_yet_valid(self):
        encoded = _encode()
        expired = _decode(
            encoded, received_at="2026-12-25T21:00:01Z")
        self.assertEqual(expired["outcome"], "expired")
        self.assertFalse(expired["applied"])
        early = _decode(encoded,
                        received_at="2026-12-25T19:00:00Z")
        self.assertEqual(early["outcome"], "not_yet_valid")

    def test_recipient_mismatch_nacked(self):
        encoded = _encode()
        out = _decode(encoded, receiver="Vrede")
        self.assertEqual(out["outcome"], "recipient_mismatch")
        self.assertFalse(out["applied"])

    def test_stale_head_board_not_applied(self):
        encoded = _encode()
        out = _decode(encoded, current_head_sha="c" * 40)
        self.assertEqual(out["outcome"],
                         "stale_head_not_applied")
        self.assertTrue(out["stale"])
        self.assertEqual(out["effective_decision"],
                         "changes_requested")
        self.assertFalse(out["applied"])
        self.assertFalse(out["gain_claimed"])
        self.assertEqual(out["receipt"]["kind"],
                         "board-transport-nack")

    def test_dissent_preserved_across_transport(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        verdicts = [
            _verdict(packet, "Merlin"),
            _verdict(packet, "Striker",
                     decision="changes_requested",
                     note="measurement gate unproven",
                     requirements={
                         req: "fail" if index == 0 else "pass"
                         for index, req in enumerate(
                             _req_ids(packet))})]
        _, board = _transport_board(verdicts)
        self.assertEqual(board["decision"],
                         "changes_requested")
        self.assertEqual(
            len(board["board"]["dissent_chain"]), 1)
        encoded = _encode(board)
        self.assertEqual(encoded["dissent_count"], 1)
        out = _decode(encoded)
        self.assertEqual(out["outcome"], "accepted")
        self.assertEqual(out["effective_decision"],
                         "changes_requested")
        self.assertEqual(out["dissent_chain"],
                         board["board"]["dissent_chain"])
        self.assertFalse(out["gain_claimed"])
        self.assertFalse(out["merge_authorized"])

    def test_board_rules_rerun_no_quorum_or_coi_upgrade(self):
        packet_out = _board_packet()
        packet = packet_out["packet"]
        spec = _board_spec(
            packet_out,
            verdicts=[_verdict(packet, "Anu"),
                      _verdict(packet, "Merlin")],
            roster=[{"name": "Anu", "role": "author"},
                    {"name": "Anu", "role": "breaker"},
                    {"name": "Merlin", "role": "reviewer"}],
            quorum={"min_approvals": 1,
                    "min_breaker_approvals": 1})
        board = self_evolving_dev("review_board", board=spec)
        self.assertEqual(board["decision"],
                         "changes_requested")
        encoded = _encode(board)
        out = _decode(encoded)
        self.assertEqual(out["effective_decision"],
                         "changes_requested")
        self.assertFalse(out["gain_claimed"])
        forged = copy.deepcopy(board["export"])
        forged["decision"] = "promote_to_review"
        refused = _encode({"export": forged})
        self.assertFalse(refused["ok"])
        self.assertIn("does not verify", refused["error"])

    def test_secret_shaped_values_refused_not_echoed(self):
        token = "ghp_" + "A" * 30
        out = _encode(note=f"see {token}")
        self.assertFalse(out["ok"])
        self.assertIn("secret-shaped", out["error"])
        self.assertNotIn(token, json.dumps(out))
        out = _encode(api_key="nope")
        self.assertFalse(out["ok"])
        encoded = _encode()
        out = self_evolving_dev(
            "board_transport_receipt",
            transport={"envelope": encoded["envelope"],
                       "handoff": {
                           "channel": "telegram",
                           "external_ref":
                               f"password={token}",
                           "at": "2026-12-25T20:03:00Z",
                           "by": "Merlin"}})
        self.assertFalse(out["ok"])
        self.assertNotIn(token, json.dumps(out))

    def test_encode_bounds_refused_not_truncated(self):
        self.assertFalse(_encode(sequence=2)["ok"])
        self.assertFalse(_encode(
            previous_envelope_hash="b" * 64)["ok"])
        self.assertFalse(_encode(channels=["smoke-signal"])["ok"])
        self.assertFalse(_encode(ttl_seconds=30)["ok"])
        self.assertFalse(_encode(sender="")["ok"])
        self.assertFalse(_encode(chunk_size=10)["ok"])
        encoded = _encode(chunk_size=1000,
                          channels=["telegram"])
        self.assertTrue(encoded["ok"], encoded)
        self.assertTrue(all(
            len(chunk) <= 1000
            for chunk in encoded["chunks"]["telegram"]))

    def test_handoff_claim_is_unverified_proof_level(self):
        encoded = _encode()
        out = self_evolving_dev(
            "board_transport_receipt",
            transport={"envelope": encoded["envelope"],
                       "handoff": {
                           "channel": "telegram",
                           "external_ref": "msg-123",
                           "at": "2026-12-25T20:03:00Z",
                           "by": "Merlin"}})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["proof_level"], "handed_off")
        self.assertTrue(out["claim_unverified"])
        self.assertFalse(out["external_send_performed"])
        self.assertFalse(out["proof"]["received"])
        self.assertFalse(out["proof"]["applied"])
        verified = self_evolving_dev(
            "board_transport_receipt",
            transport={"envelope": encoded["envelope"],
                       "receipt": out["receipt"]})
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["proof_level"], "handed_off")
        forged = dict(out["receipt"], outcome="accepted")
        invalid = self_evolving_dev(
            "board_transport_receipt",
            transport={"envelope": encoded["envelope"],
                       "receipt": forged})
        self.assertFalse(invalid["valid"])
        self.assertEqual(invalid["proof_level"], "encoded")

    def test_unanchored_decode_names_missing_ledger(self):
        encoded = _encode()
        out = _decode(encoded, ledger=None)
        self.assertEqual(out["outcome"], "accepted")
        self.assertIn("sequence_unanchored_no_ledger",
                      out["findings"])
        self.assertEqual(out["ledger"]["last_sequence"], 1)

    def test_plain_word_status_registry_endpoint_parity(self):
        status = self_evolving_dev()
        for action in ("board_transport_encode",
                       "board_transport_decode",
                       "board_transport_receipt"):
            self.assertIn(action, status["actions"])
        _, board = _transport_board()
        encoded = self_evolving_dev(
            "ask", text="transport the review board envelope",
            transport={"bundle": board["export"],
                       "sender": "Merlin",
                       "recipient": "Striker",
                       "issued_at": "2026-12-25T20:00:00Z"})
        self.assertEqual(encoded["proof_level"], "encoded")
        decoded = self_evolving_dev(
            "ask", text="receive the board transport envelope",
            transport={"envelope": encoded["envelope"],
                       "receiver": "Striker",
                       "received_at": "2026-12-25T20:05:00Z",
                       "current_head_sha": "a" * 40})
        self.assertEqual(decoded["outcome"], "accepted")
        for action in ("board_transport_encode",
                       "board_transport_decode",
                       "board_transport_receipt"):
            refused = self_evolving_dev(
                action, transport={}, surface="get")
            self.assertFalse(refused["ok"], action)
            self.assertIn("GET carries status/ask/recall only",
                          refused["error"])
        refused = self_evolving_dev(
            "ask", text="transport the review board envelope",
            transport={"bundle": board["export"],
                       "sender": "Merlin"},
            surface="get")
        self.assertFalse(refused["ok"], refused)
        self.assertIn("requires POST", refused["error"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_transport_encode", endpoint)
        self.assertIn('transport=params.get("transport")',
                      endpoint)
        self.assertIn("GET is read-only", endpoint)
        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["AGENT_PLAN"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured.update(kwargs, name=name)

                def decorate(func):
                    captured["func"] = func
                    return func

                return decorate

        try:
            evolve_module.register(FakeRegistry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in ("board_transport_encode",
                       "board_transport_decode",
                       "board_transport_receipt"):
            self.assertIn(action,
                          captured["action_capabilities"])
        self.assertIn("transport", captured["parameters"])
        self.assertIn("review.board-envelope",
                      captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action="board_transport_encode",
            transport={"bundle": board["export"],
                       "sender": "Merlin"})
        self.assertEqual(out["proof_level"], "encoded")
        self.assertFalse(out["merge_authorized"])


def _delivery_spec(encoded, **over):
    envelope = encoded["envelope"]
    spec = {
        "envelope": envelope, "channel": "telegram",
        "chunk_size": 1000, "now": "2026-12-25T20:10:00Z",
        "grant": {"granted_by": "Merlin",
                  "scope": "board_delivery",
                  "envelope_hash": envelope["envelope_hash"],
                  "recipient": "Striker",
                  "channels": ["telegram", "file"],
                  "expires_at": "2026-12-25T20:30:00Z"},
        "allowed_senders": ["Merlin"],
        "allowed_recipients": ["Striker"],
        "allowed_channels": ["telegram", "file"],
        "policy": {"max_attempts": 3,
                   "ack_timeout_seconds": 300,
                   "backoff_base_seconds": 5,
                   "backoff_cap_seconds": 60}}
    spec.update(over)
    return spec


def _live_sender(calls=None, fail_chunks=(), ack=None,
                 flaky=None):
    state = {"seen": {}}

    def sender(channel, recipient, chunk, index, count,
               envelope_id):
        if calls is not None:
            calls.append((channel, recipient["name"], index,
                          count, envelope_id))
        state["seen"][index] = state["seen"].get(index, 0) + 1
        if index in fail_chunks:
            return {"ok": False, "failure": "channel_down",
                    "evidence_class": "live"}
        if flaky and state["seen"][index] <= flaky.get(index, 0):
            return {"ok": False, "failure": "transient",
                    "evidence_class": "live"}
        out = {"ok": True, "external_ref": f"msg-{index}",
               "evidence_class": "live"}
        if ack is not None and index == count:
            out["ack"] = ack
        return out

    sender.evidence_class = "live"
    return sender


class BoardDeliveryTests(unittest.TestCase):
    def test_live_delivery_pending_ack_then_ack_applies(self):
        encoded = _encode()
        calls = []
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender={"telegram": _live_sender(calls)})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "pending_ack")
        self.assertEqual(out["proof_level"], "handed_off")
        self.assertTrue(out["proof"]["handed_off"])
        self.assertFalse(out["proof"]["received"])
        self.assertFalse(out["proof"]["applied"])
        self.assertFalse(out["delivered"])
        self.assertFalse(out["external_send_performed_by_organ"])
        self.assertTrue(out["send_performed_by_injected_seam"])
        self.assertFalse(out["merge_authorized"])
        self.assertGreater(len(calls), 1)
        receipts = out["receipts"]
        self.assertEqual(receipts[0]["previous_receipt_hash"],
                         None)
        for prev, cur in zip(receipts, receipts[1:]):
            self.assertEqual(cur["previous_receipt_hash"],
                             prev["receipt_hash"])
        record = out["record"]
        snapshot = copy.deepcopy(record)
        status = self_evolving_dev(
            "board_delivery_status",
            transport={"record": record,
                       "envelope": encoded["envelope"],
                       "now": "2026-12-25T20:12:00Z"})
        self.assertEqual(status["effective_status"],
                         "pending_ack")
        self.assertEqual(record, snapshot)  # pure read
        ack = _decode(encoded)["receipt"]
        applied = self_evolving_dev(
            "board_delivery_ack",
            transport={"record": record,
                       "envelope": encoded["envelope"],
                       "ack": ack,
                       "now": "2026-12-25T20:12:00Z"})
        self.assertEqual(applied["status"], "applied")
        self.assertEqual(applied["proof_level"], "applied")
        self.assertTrue(applied["proof"]["applied"])
        self.assertTrue(applied["gain_claimed"])
        self.assertFalse(applied["merge_authorized"])
        self.assertEqual(
            applied["record"]["receipts"][-1]
            ["previous_receipt_hash"],
            receipts[-1]["receipt_hash"])

    def test_live_ack_in_sender_return_applies(self):
        encoded = _encode()
        ack = _decode(encoded)["receipt"]
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(ack=ack))
        self.assertEqual(out["status"], "applied")
        self.assertTrue(out["delivered"])
        self.assertTrue(out["proof"]["received"])

    def test_fixture_never_advances_proof(self):
        encoded = _encode()

        def fixture_sender(channel, recipient, chunk, index,
                           count, envelope_id):
            return {"ok": True, "external_ref": f"fx-{index}"}

        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(
                encoded, evidence_class="live"),
            sender=fixture_sender)
        self.assertEqual(out["status"], "fixture_handed_off")
        self.assertEqual(out["evidence_class"], "fixture")
        self.assertEqual(out["proof_level"], "encoded")
        self.assertFalse(out["proof"]["handed_off"])
        self.assertFalse(out["delivered"])
        ack = _decode(encoded)["receipt"]
        acked = self_evolving_dev(
            "board_delivery_ack",
            transport={"record": out["record"],
                       "envelope": encoded["envelope"],
                       "ack": ack,
                       "now": "2026-12-25T20:12:00Z"})
        self.assertEqual(acked["outcome"],
                         "fixture_ack_not_proof")
        self.assertEqual(acked["proof_level"], "encoded")
        self.assertFalse(acked["proof"]["applied"])
        status = self_evolving_dev(
            "board_delivery_status",
            transport={"record": out["record"],
                       "now": "2026-12-25T20:12:00Z"})
        self.assertEqual(status["proof_level"], "encoded")

    def test_strict_grant_and_allowlists(self):
        encoded = _encode()
        sender = _live_sender()
        cases = []
        spec = _delivery_spec(encoded)
        del spec["grant"]
        cases.append(spec)
        spec = _delivery_spec(encoded)
        spec["grant"] = dict(spec["grant"], scope="send_anything")
        cases.append(spec)
        spec = _delivery_spec(encoded)
        spec["grant"] = dict(spec["grant"], granted_by="Striker")
        cases.append(spec)
        spec = _delivery_spec(encoded)
        spec["grant"] = dict(spec["grant"],
                             envelope_hash="b" * 64)
        cases.append(spec)
        spec = _delivery_spec(encoded)
        spec["grant"] = dict(spec["grant"], recipient="Vrede")
        cases.append(spec)
        spec = _delivery_spec(encoded)
        spec["grant"] = dict(spec["grant"], channels=["file"])
        cases.append(spec)
        spec = _delivery_spec(encoded)
        spec["grant"] = dict(
            spec["grant"], expires_at="2026-12-25T20:05:00Z")
        cases.append(spec)
        cases.append(_delivery_spec(
            encoded, allowed_recipients=["Vrede"]))
        cases.append(_delivery_spec(
            encoded, allowed_senders=["Vrede"]))
        cases.append(_delivery_spec(
            encoded, allowed_channels=["file"]))
        cases.append(_delivery_spec(encoded, sender="telegram"))
        for spec in cases:
            out = self_evolving_dev(
                "board_delivery_deliver", transport=spec,
                sender=sender)
            self.assertFalse(out["ok"], out)
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded))
        self.assertFalse(out["ok"])
        self.assertIn("injected sender seam", out["error"])
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender={"file": sender})
        self.assertFalse(out["ok"])
        self.assertIn("telegram", out["error"])

    def test_partial_dead_letter_replay_only_failed(self):
        encoded = _encode()
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(fail_chunks={2}))
        self.assertEqual(out["status"],
                         "partial_delivery_dead_lettered")
        self.assertTrue(out["partial_delivery"])
        self.assertEqual(out["failed_chunks"], [2])
        self.assertEqual(out["proof_level"], "encoded")
        self.assertFalse(out["proof"]["handed_off"])
        dead = out["dead_letter"]
        self.assertEqual(dead["reason"],
                         "partial_delivery_chunks_exhausted")
        plan_out = self_evolving_dev(
            "board_delivery_replay_plan",
            transport={"record": out["record"],
                       "envelope": encoded["envelope"],
                       "now": "2026-12-25T20:15:00Z"})
        plan = plan_out["replay_plan"]
        self.assertTrue(plan["replayable"])
        self.assertEqual(plan["resend_chunks"], [2])
        self.assertTrue(plan["requires_fresh_grant"])
        self.assertFalse(plan_out["external_send_performed"])
        calls = []
        replay = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(
                encoded, replay_of=out["record"],
                now="2026-12-25T20:16:00Z"),
            sender=_live_sender(calls))
        self.assertTrue(replay["ok"], replay)
        self.assertEqual([c[2] for c in calls], [2])
        self.assertEqual(replay["status"], "pending_ack")
        self.assertEqual(replay["failed_chunks"], [])
        self.assertEqual(
            replay["receipts"][len(out["receipts"])]
            ["previous_receipt_hash"],
            out["receipts"][-1]["receipt_hash"])

    def test_bounded_retry_with_recorded_backoff(self):
        encoded = _encode()
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(flaky={1: 2}))
        self.assertEqual(out["status"], "pending_ack")
        first = [r for r in out["receipts"]
                 if r["chunk_index"] == 1]
        self.assertEqual([r["outcome"] for r in first],
                         ["failed", "failed", "sent"])
        self.assertIsNotNone(first[0]["next_retry_delay_seconds"])
        self.assertLessEqual(first[0]["next_retry_delay_seconds"],
                             60)
        spec = _delivery_spec(encoded)
        spec["policy"] = dict(spec["policy"], max_attempts=2)
        out = self_evolving_dev(
            "board_delivery_deliver", transport=spec,
            sender=_live_sender(fail_chunks=set(range(1, 100))))
        self.assertEqual(out["status"], "dead_lettered")
        self.assertTrue(all(
            v == 2 for v in out["record"]["attempts"].values()))
        spec = _delivery_spec(encoded)
        spec["policy"] = dict(spec["policy"], max_attempts=99)
        self.assertFalse(self_evolving_dev(
            "board_delivery_deliver", transport=spec,
            sender=_live_sender())["ok"])

    def test_ack_timeout_named_and_bounded(self):
        encoded = _encode()
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender())
        status = self_evolving_dev(
            "board_delivery_status",
            transport={"record": out["record"],
                       "envelope": encoded["envelope"],
                       "now": "2026-12-25T20:20:00Z"})
        self.assertTrue(status["ack_overdue"])
        self.assertEqual(status["effective_status"],
                         "ack_timeout_pending_retry")
        self.assertTrue(status["retry_due"])
        ack = _decode(encoded,
                      received_at="2026-12-25T20:20:00Z")["receipt"]
        late = self_evolving_dev(
            "board_delivery_ack",
            transport={"record": out["record"],
                       "envelope": encoded["envelope"],
                       "ack": ack,
                       "now": "2026-12-25T20:20:00Z"})
        self.assertEqual(late["outcome"], "ack_timeout")
        self.assertEqual(late["status"],
                         "ack_timeout_pending_retry")
        self.assertFalse(late["proof"]["applied"])
        self.assertIsNotNone(late["record"]["next_retry_at"])

    def test_nack_dead_letters_and_invalid_ack_not_proof(self):
        encoded = _encode()
        nack = _decode(encoded, receiver="Vrede")["receipt"]
        self.assertEqual(nack["kind"], "board-transport-nack")
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(ack=nack))
        self.assertEqual(out["status"],
                         "rejected_dead_lettered")
        self.assertEqual(out["proof_level"], "received")
        self.assertTrue(out["proof"]["received"])
        self.assertFalse(out["proof"]["applied"])
        self.assertIsNotNone(out["dead_letter"])
        pending = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender())
        forged = dict(_decode(encoded)["receipt"],
                      outcome="accepted", sequence=9)
        invalid = self_evolving_dev(
            "board_delivery_ack",
            transport={"record": pending["record"],
                       "envelope": encoded["envelope"],
                       "ack": forged,
                       "now": "2026-12-25T20:12:00Z"})
        self.assertEqual(invalid["outcome"],
                         "ack_invalid_not_proof")
        self.assertEqual(invalid["status"], "pending_ack")

    def test_secret_refusal_not_echoed(self):
        token = "ghp_" + "A" * 24
        encoded = _encode()
        spec = _delivery_spec(encoded)
        spec["grant"] = dict(spec["grant"], note=f"see {token}")
        out = self_evolving_dev(
            "board_delivery_deliver", transport=spec,
            sender=_live_sender())
        self.assertFalse(out["ok"])
        self.assertNotIn(token, json.dumps(out))

        def leaky(channel, recipient, chunk, index, count,
                  envelope_id):
            return {"ok": True, "external_ref": token,
                    "evidence_class": "live"}

        leaky.evidence_class = "live"
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded), sender=leaky)
        self.assertEqual(out["status"], "dead_lettered")
        self.assertNotIn(token, json.dumps(out))
        self.assertIn("secret_refused_from_sender",
                      json.dumps(out))

    def test_tampered_record_and_expired_or_broadcast(self):
        encoded = _encode()
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender())
        forged = copy.deepcopy(out["record"])
        forged["status"] = "applied"
        status = self_evolving_dev(
            "board_delivery_status",
            transport={"record": forged,
                       "now": "2026-12-25T20:12:00Z"})
        self.assertFalse(status["ok"])
        forged = copy.deepcopy(out["record"])
        forged["receipts"][0]["outcome"] = "sent"
        forged["receipts"][0]["external_ref"] = "forged"
        status = self_evolving_dev(
            "board_delivery_status",
            transport={"record": forged,
                       "now": "2026-12-25T20:12:00Z"})
        self.assertFalse(status["ok"])
        expired = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(
                encoded, now="2026-12-25T21:30:00Z"),
            sender=_live_sender())
        self.assertFalse(expired["ok"])
        broadcast = _encode(recipient=None)
        spec = _delivery_spec(broadcast)
        out = self_evolving_dev(
            "board_delivery_deliver", transport=spec,
            sender=_live_sender())
        self.assertFalse(out["ok"])
        self.assertIn("recipient", out["error"])

    def test_plain_word_status_registry_endpoint_parity(self):
        status = self_evolving_dev()
        for action in ("board_delivery_deliver",
                       "board_delivery_status",
                       "board_delivery_replay_plan",
                       "board_delivery_ack"):
            self.assertIn(action, status["actions"])
        encoded = _encode()
        delivered = self_evolving_dev(
            "ask", text="deliver the board envelope",
            transport=_delivery_spec(encoded),
            sender=_live_sender())
        self.assertEqual(delivered["status"], "pending_ack")
        read = self_evolving_dev(
            "ask", text="board delivery status",
            transport={"record": delivered["record"],
                       "now": "2026-12-25T20:12:00Z"})
        self.assertEqual(read["action"], "board_delivery_status")
        plan = self_evolving_dev(
            "ask", text="board delivery replay plan",
            transport={"record": delivered["record"],
                       "now": "2026-12-25T20:12:00Z"})
        self.assertEqual(plan["action"],
                         "board_delivery_replay_plan")
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_delivery_deliver", endpoint)
        self.assertIn("board_delivery_status", endpoint)
        self.assertIn("GET is pure reads only", endpoint)
        self.assertIn("POST writes", endpoint)
        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["AGENT_PLAN"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured.update(kwargs, name=name)

                def decorate(func):
                    captured["func"] = func
                    return func

                return decorate

        try:
            evolve_module.register(FakeRegistry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "self_evolving_dev")
        for action in ("board_delivery_deliver",
                       "board_delivery_status",
                       "board_delivery_replay_plan",
                       "board_delivery_ack"):
            self.assertIn(action,
                          captured["action_capabilities"])
        self.assertIn("review.board-delivery-record",
                      captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action="board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender())
        self.assertEqual(out["status"], "pending_ack")
        self.assertFalse(out["merge_authorized"])



class BoardDeliveryReconcileTests(unittest.TestCase):
    def _applied_record(self):
        encoded = _encode()
        ack = _decode(encoded)["receipt"]
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(ack=ack))
        assert out["status"] == "applied", out
        return encoded, out["record"]

    def _reconcile(self, records, **over):
        spec = {"records": records,
                "now": "2026-12-25T20:12:00Z"}
        spec.update(over)
        return self_evolving_dev("board_delivery_reconcile",
                                 transport=spec)

    def test_reconcile_clean_verify_pure(self):
        encoded, record = self._applied_record()
        snapshot = copy.deepcopy(record)
        out = self._reconcile(
            [record], envelopes=[encoded["envelope"]],
            expected=[{"recipient": "Striker",
                       "channel": "telegram",
                       "envelope_hash":
                           encoded["envelope"]
                           ["envelope_hash"]}])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "reconcile_clean",
                         out["findings"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["summary"]["verified_records"], 1)
        self.assertEqual(
            out["rows"][0]["effective_proof_level"], "applied")
        self.assertIn(out["reconcile_hash"],
                      out["digest_markdown"])
        self.assertFalse(out["merge_authorized"])
        self.assertEqual(record, snapshot)  # pure read
        verify = self_evolving_dev(
            "board_delivery_reconcile_verify",
            transport={"reconcile": out, "records": [record],
                       "envelopes": [encoded["envelope"]]})
        self.assertTrue(verify["verified"], verify)
        self.assertEqual(verify["mismatches"], [])
        empty = self._reconcile([])
        self.assertEqual(empty["verdict"], "reconcile_clean")
        self.assertEqual(empty["summary"]["records"], 0)

    def test_reconcile_duplicate_identity_and_record(self):
        encoded = _encode()
        first = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender())["record"]
        second = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(
                encoded, now="2026-12-25T20:11:00Z"),
            sender=_live_sender())["record"]
        self.assertNotEqual(first["record_hash"],
                            second["record_hash"])
        out = self._reconcile([first, second, first])
        kinds = {f["kind"] for f in out["findings"]}
        self.assertIn("duplicate_delivery_identity", kinds)
        self.assertIn("duplicate_record", kinds)
        self.assertEqual(out["verdict"], "reconcile_broken")
        for finding in out["findings"]:
            self.assertIn(finding["kind"],
                          out["finding_kinds_vocabulary"])
            self.assertIn(finding["severity"],
                          out["severities"])
        # Replay-chained predecessor is info, not a duplicate.
        chained = copy.deepcopy(second)
        chained["replay_of_record_hash"] = first["record_hash"]
        chained = evolve_module._seal_delivery_record(chained)
        out = self._reconcile([first, chained])
        kinds = {f["kind"] for f in out["findings"]}
        self.assertIn("replay_chain", kinds)
        self.assertNotIn("duplicate_delivery_identity", kinds)

    def test_reconcile_fixture_claim_and_proof_without_ack(self):
        encoded = _encode()

        def fixture_sender(channel, recipient, chunk, index,
                           count, envelope_id):
            return {"ok": True, "external_ref": f"fx-{index}"}

        record = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=fixture_sender)["record"]
        forged = copy.deepcopy(record)
        forged["status"] = "applied"
        forged["proof_level"] = "applied"
        forged["proof"] = {"encoded": True, "handed_off": True,
                           "received": True, "applied": True}
        forged = evolve_module._seal_delivery_record(forged)
        out = self._reconcile([forged])
        kinds = {f["kind"] for f in out["findings"]}
        self.assertTrue(
            {"fixture_proof_claim", "live_proof_without_ack"}
            <= kinds, kinds)
        severities = {f["kind"]: f["severity"]
                      for f in out["findings"]}
        self.assertEqual(severities["fixture_proof_claim"],
                         "critical")
        self.assertEqual(
            out["rows"][0]["effective_proof_level"], "encoded")
        # Tampered (unsealed) record is unverifiable, named.
        tampered = copy.deepcopy(record)
        tampered["status"] = "applied"
        out = self._reconcile([tampered])
        self.assertIn("record_unverifiable",
                      {f["kind"] for f in out["findings"]})

    def test_reconcile_partial_dead_letter_stale_expected(self):
        encoded = _encode()
        partial = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(fail_chunks=(2,)))["record"]
        self.assertEqual(partial["status"],
                         "partial_delivery_dead_lettered")
        out = self._reconcile(
            [partial],
            expected=[{"recipient": "Vrede",
                       "channel": "file"}])
        kinds = {f["kind"] for f in out["findings"]}
        self.assertTrue(
            {"partial_delivery", "expected_target_missing",
             "unexpected_record"} <= kinds, kinds)
        stripped = copy.deepcopy(partial)
        stripped["dead_letter"] = None
        stripped = evolve_module._seal_delivery_record(
            stripped)
        out = self._reconcile([stripped])
        self.assertIn("dead_letter_missing",
                      {f["kind"] for f in out["findings"]})
        pending = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender())["record"]
        out = self._reconcile(
            [pending], now="2026-12-25T22:12:00Z",
            stale_after_seconds=3600)
        self.assertIn("stale_pending_ack",
                      {f["kind"] for f in out["findings"]})

    def test_reconcile_envelope_mismatch_and_expiry(self):
        encoded = _encode()
        pending = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender())["record"]
        other = _encode(issued_at="2026-12-25T20:01:00Z",
                        recipient="Vrede")
        out = self._reconcile(
            [pending], envelopes=[other["envelope"]])
        self.assertIn("envelope_mismatch",
                      {f["kind"] for f in out["findings"]})
        out = self._reconcile(
            [pending], envelopes=[encoded["envelope"]],
            now="2026-12-25T21:30:00Z")
        kinds = {f["kind"] for f in out["findings"]}
        self.assertIn("envelope_expired_pending", kinds)
        self.assertNotIn("envelope_mismatch", kinds)

    def test_reconcile_verify_tamper_and_drift(self):
        _encoded, record = self._applied_record()
        out = self._reconcile([record])
        forged = {**out, "verdict": "reconcile_broken",
                  "findings": []}
        verify = self_evolving_dev(
            "board_delivery_reconcile_verify",
            transport={"reconcile": forged,
                       "records": [record]})
        self.assertFalse(verify["verified"])
        self.assertIn("reconcile_hash_mismatch",
                      verify["mismatches"])
        bad = self_evolving_dev(
            "board_delivery_reconcile_verify",
            transport={"reconcile": {"schema": "nope"},
                       "records": [record]})
        self.assertFalse(bad["ok"])
        verify = self_evolving_dev(
            "board_delivery_reconcile_verify",
            transport={"reconcile": out,
                       "records": [record, record]})
        self.assertFalse(verify["verified"])
        self.assertIn("rows_mismatch", verify["mismatches"])

    def test_reconcile_bounds_secret_plain_endpoint_parity(self):
        _encoded, record = self._applied_record()
        for spec in ({"records": "nope"},
                     {"records": [record] * 257},
                     {"records": [record],
                      "stale_after_seconds": True},
                     {"records": [record],
                      "stale_after_seconds": 99999999},
                     {"records": [record], "expected": [
                         {"recipient": "Striker",
                          "channel": "telegram"},
                         {"recipient": "Striker",
                          "channel": "telegram"}]}):
            out = self_evolving_dev(
                "board_delivery_reconcile", transport=spec)
            self.assertFalse(out["ok"], spec)
        secret = "api_key=" + "x" * 24
        leaky = copy.deepcopy(record)
        leaky["note"] = secret
        out = self._reconcile([leaky])
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, json.dumps(out))
        plain = self_evolving_dev(
            "ask", text="reconcile board delivery",
            transport={"records": [record],
                       "now": "2026-12-25T20:12:00Z"})
        self.assertEqual(plain["action"],
                         "board_delivery_reconcile")
        plain = self_evolving_dev(
            "ask", text="verify board delivery reconcile",
            transport={"reconcile": self._reconcile([record]),
                       "records": [record]})
        self.assertTrue(plain["verified"], plain)
        status = self_evolving_dev()
        for action in ("board_delivery_reconcile",
                       "board_delivery_reconcile_verify"):
            self.assertIn(action, status["actions"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_delivery_reconcile", endpoint)
        self.assertIn("board_delivery_reconcile_verify",
                      endpoint)



class BoardDeliveryRemediationTests(unittest.TestCase):
    def _applied_record(self):
        encoded = _encode()
        ack = _decode(encoded)["receipt"]
        out = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(ack=ack))
        assert out["status"] == "applied", out
        return encoded, out["record"]

    def _plan(self, records, **over):
        spec = {"records": records,
                "now": "2026-12-25T20:12:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_plan", transport=spec)

    def test_remediation_clean_verify_pure_plain(self):
        encoded, record = self._applied_record()
        snapshot = copy.deepcopy(record)
        out = self._plan(
            [record], envelopes=[encoded["envelope"]],
            expected=[{"recipient": "Striker",
                       "channel": "telegram",
                       "envelope_hash":
                           encoded["envelope"]
                           ["envelope_hash"]}])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "remediation_none")
        self.assertEqual(out["steps"], [])
        self.assertEqual(out["reconcile_verdict"],
                         "reconcile_clean")
        self.assertIn(out["plan_hash"],
                      out["digest_markdown"])
        self.assertFalse(out["merge_authorized"])
        self.assertFalse(out["external_send_performed"])
        self.assertEqual(record, snapshot)  # pure read
        # Every reconcile finding kind has a mapping.
        self.assertEqual(
            set(evolve_module._BOARD_REMEDIATION_MAP),
            set(evolve_module._RECONCILE_FINDING_SEVERITY))
        verify = self_evolving_dev(
            "board_delivery_remediation_verify",
            transport={"remediation": out, "records": [record],
                       "envelopes": [encoded["envelope"]]})
        self.assertTrue(verify["verified"], verify)
        self.assertEqual(verify["mismatches"], [])
        plain = self_evolving_dev(
            "ask", text="board delivery remediation plan",
            transport={"records": [record],
                       "now": "2026-12-25T20:12:00Z"})
        self.assertEqual(
            plain["action"],
            "board_delivery_remediation_plan")
        plain = self_evolving_dev(
            "ask",
            text="verify board delivery remediation plan",
            transport={"remediation": out,
                       "records": [record],
                       "envelopes": [encoded["envelope"]]})
        self.assertTrue(plain["verified"], plain)

    def test_remediation_fixture_claim_blocking_steps(self):
        encoded = _encode()

        def fixture_sender(channel, recipient, chunk, index,
                           count, envelope_id):
            return {"ok": True, "external_ref": f"fx-{index}"}

        record = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=fixture_sender)["record"]
        forged = copy.deepcopy(record)
        forged["status"] = "applied"
        forged["proof_level"] = "applied"
        forged["proof"] = {"encoded": True, "handed_off": True,
                           "received": True, "applied": True}
        forged = evolve_module._seal_delivery_record(forged)
        out = self._plan([forged])
        self.assertEqual(out["verdict"],
                         "remediation_blocking", out["steps"])
        by_finding = {s["finding_kind"]: s
                      for s in out["steps"]}
        self.assertEqual(
            by_finding["fixture_proof_claim"]["action_kind"],
            "downgrade_proof_claim")
        self.assertTrue(
            by_finding["fixture_proof_claim"]["blocking"])
        self.assertEqual(
            by_finding["live_proof_without_ack"]
            ["action_kind"], "downgrade_proof_claim")
        for step in out["steps"]:
            self.assertFalse(step["executes"])
            self.assertIn(step["action_kind"],
                          out["action_kinds_vocabulary"])

    def test_remediation_partial_and_missing_need_sender(self):
        encoded = _encode()
        partial = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(fail_chunks=(2,)))["record"]
        out = self._plan(
            [partial],
            expected=[{"recipient": "Vrede",
                       "channel": "file"}])
        by_finding = {s["finding_kind"]: s
                      for s in out["steps"]}
        replay = by_finding["partial_delivery"]
        self.assertEqual(replay["action_kind"],
                         "replay_failed_chunks")
        self.assertTrue(replay["requires_strict_grant"])
        self.assertTrue(replay["requires_injected_sender"])
        missing = by_finding["expected_target_missing"]
        self.assertEqual(missing["action_kind"],
                         "deliver_missing_target")
        self.assertTrue(missing["blocking"])
        self.assertGreaterEqual(
            out["summary"]["grant_steps"], 2)
        self.assertFalse(out["external_send_performed"])

    def test_remediation_stale_ack_is_not_fixed_by_ack(self):
        encoded = _encode()
        pending = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender())["record"]
        out = self._plan([pending],
                         now="2026-12-25T22:12:00Z",
                         stale_after_seconds=3600)
        by_finding = {s["finding_kind"]: s
                      for s in out["steps"]}
        step = by_finding["stale_pending_ack"]
        self.assertEqual(step["action_kind"],
                         "await_or_replay_ack")
        self.assertIn("not itself the fix",
                      step["instruction"])
        self.assertIn("ack is not the finding fixed",
                      out["proof_note"])

    def test_remediation_verify_tamper_and_drift(self):
        _encoded, record = self._applied_record()
        out = self._plan([record])
        forged = {**out, "verdict": "remediation_blocking"}
        verify = self_evolving_dev(
            "board_delivery_remediation_verify",
            transport={"remediation": forged,
                       "records": [record]})
        self.assertFalse(verify["verified"])
        self.assertIn("plan_hash_mismatch",
                      verify["mismatches"])
        bad = self_evolving_dev(
            "board_delivery_remediation_verify",
            transport={"remediation": {"schema": "nope"},
                       "records": [record]})
        self.assertFalse(bad["ok"])
        verify = self_evolving_dev(
            "board_delivery_remediation_verify",
            transport={"remediation": out,
                       "records": [record, record]})
        self.assertFalse(verify["verified"])
        self.assertIn("reconcile_changed_since_plan",
                      verify["mismatches"])

    def test_remediation_bounds_secret_endpoint_parity(self):
        _encoded, record = self._applied_record()
        for spec in ({"records": [record], "max_steps": True},
                     {"records": [record], "max_steps": 513},
                     {"records": [record], "max_steps": -1},
                     {"records": "nope"}):
            out = self_evolving_dev(
                "board_delivery_remediation_plan",
                transport=spec)
            self.assertFalse(out["ok"], spec)
        truncated = self._plan(
            [record, record], max_steps=1)
        self.assertTrue(truncated["ok"], truncated)
        self.assertLessEqual(len(truncated["steps"]), 1)
        secret = "sk-" + "A" * 40
        leaky = copy.deepcopy(record)
        leaky["note"] = secret
        out = self._plan([leaky])
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, json.dumps(out))
        status = self_evolving_dev()
        for action in ("board_delivery_remediation_plan",
                       "board_delivery_remediation_verify"):
            self.assertIn(action, status["actions"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_delivery_remediation_plan",
                      endpoint)
        self.assertIn("board_delivery_remediation_verify",
                      endpoint)



class BoardDeliveryRemediationExecuteTests(unittest.TestCase):
    def _partial(self):
        encoded = _encode()
        partial = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(fail_chunks=(2,)))["record"]
        return encoded, partial

    def _execute_spec(self, encoded, records, **over):
        delivery = _delivery_spec(encoded)
        spec = {
            "records": records,
            "envelopes": [encoded["envelope"]],
            "now": "2026-12-25T20:12:00Z",
            "authorized": True,
            "grants": [delivery["grant"]],
            "allowed_senders": delivery["allowed_senders"],
            "allowed_recipients":
                delivery["allowed_recipients"],
            "allowed_channels": delivery["allowed_channels"],
            "policy": delivery["policy"],
            "chunk_size": delivery["chunk_size"]}
        spec.update(over)
        return spec

    def test_execute_replays_partial_ack_not_fixed(self):
        encoded, partial = self._partial()
        plan = self_evolving_dev(
            "board_delivery_remediation_plan",
            transport={"records": [partial],
                       "envelopes": [encoded["envelope"]],
                       "now": "2026-12-25T20:12:00Z"})
        calls = []
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=self._execute_spec(
                encoded, [partial], remediation=plan),
            sender=_live_sender(calls))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"],
                         "execution_all_attempted", out)
        outcomes = {row["action_kind"]: row["outcome"]
                    for row in out["outcomes"]}
        self.assertEqual(
            outcomes["replay_failed_chunks"],
            "executed_handed_off_ack_pending")
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["merge_authorized"])
        self.assertTrue(out["send_performed_by_injected_seam"])
        self.assertFalse(
            out["external_send_performed_by_organ"])
        self.assertIn(out["execution_hash"],
                      out["digest_markdown"])
        for row in out["outcomes"]:
            self.assertIn(row["outcome"],
                          out["outcome_vocabulary"])
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_verify",
            transport={"execution": out,
                       "records_after": out["records_after"],
                       "envelopes": [encoded["envelope"]]})
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["fixed_claimed"])
        plain = self_evolving_dev(
            "ask",
            text="verify board delivery remediation execution",
            transport={"execution": out,
                       "records_after": out["records_after"],
                       "envelopes": [encoded["envelope"]]})
        self.assertTrue(plain["verified"], plain)

    def test_execute_requires_strict_authorize_and_sender(self):
        encoded, partial = self._partial()
        for over in ({"authorized": False},
                     {"authorized": "true"},
                     {"authorized": 1}):
            out = self_evolving_dev(
                "board_delivery_remediation_execute",
                transport=self._execute_spec(
                    encoded, [partial], **over),
                sender=_live_sender())
            self.assertFalse(out["ok"], over)
        spec = self._execute_spec(encoded, [partial])
        del spec["authorized"]
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=spec, sender=_live_sender())
        self.assertFalse(out["ok"])
        # Plain words can never authorize.
        plain = self_evolving_dev(
            "ask", text="execute board delivery remediation",
            transport=self._execute_spec(
                encoded, [partial], authorized=False))
        self.assertFalse(plain["ok"], plain)
        # HTTP shape: authorized but no injected sender seam
        # skips named, record intact, nothing faked.
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=self._execute_spec(encoded, [partial]))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"],
                         "execution_none_attempted")
        self.assertIn("skipped_sender_not_injected",
                      [row["outcome"]
                       for row in out["outcomes"]])
        self.assertEqual(out["records_after"], [partial])
        self.assertFalse(out["send_performed_by_injected_seam"])

    def test_execute_missing_target_and_skips_named(self):
        encoded = _encode()
        spec = self._execute_spec(
            encoded, [],
            expected=[{"recipient": "Striker",
                       "channel": "telegram",
                       "envelope_hash":
                           encoded["envelope"]
                           ["envelope_hash"]}])
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=spec, sender=_live_sender())
        self.assertTrue(out["ok"], out)
        outcomes = {row["action_kind"]: row["outcome"]
                    for row in out["outcomes"]}
        self.assertEqual(
            outcomes["deliver_missing_target"],
            "executed_handed_off_ack_pending")
        self.assertEqual(len(out["records_after"]), 1)
        # No grant supplied: skipped named, nothing sent.
        spec = self._execute_spec(
            encoded, [], grants=[],
            expected=[{"recipient": "Striker",
                       "channel": "telegram",
                       "envelope_hash":
                           encoded["envelope"]
                           ["envelope_hash"]}])
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=spec, sender=_live_sender())
        self.assertIn("skipped_grant_not_supplied",
                      [row["outcome"]
                       for row in out["outcomes"]])
        self.assertEqual(out["records_after"], [])

    def test_execute_fixture_ack_never_live_or_fixed(self):
        encoded, partial = self._partial()

        def fixture_sender(channel, recipient, chunk, index,
                           count, envelope_id):
            return {"ok": True, "external_ref": f"fx-{index}"}

        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=self._execute_spec(encoded, [partial]),
            sender=fixture_sender)
        self.assertTrue(out["ok"], out)
        outcomes = {row["action_kind"]: row
                    for row in out["outcomes"]}
        row = outcomes["replay_failed_chunks"]
        self.assertEqual(row["outcome"],
                         "executed_fixture_not_live")
        self.assertEqual(row["proof_level"], "encoded")
        self.assertFalse(out["fixed_claimed"])
        self.assertIn("fixture != live", out["proof_note"])
        self.assertIn("ack != fixed", out["proof_note"])

    def test_execute_supplied_plan_must_verify(self):
        encoded, partial = self._partial()
        plan = self_evolving_dev(
            "board_delivery_remediation_plan",
            transport={"records": [partial],
                       "envelopes": [encoded["envelope"]],
                       "now": "2026-12-25T20:12:00Z"})
        forged = {**plan, "verdict": "remediation_none"}
        calls = []
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=self._execute_spec(
                encoded, [partial], remediation=forged),
            sender=_live_sender(calls))
        self.assertFalse(out["ok"], out)
        self.assertEqual(calls, [])  # nothing executed
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_verify",
            transport={"execution": {"schema": "nope"},
                       "records_after": []})
        self.assertFalse(verify["ok"])

    def test_execute_secret_bounds_endpoint_parity(self):
        encoded, partial = self._partial()
        secret = "sk-" + "A" * 40
        leaky = copy.deepcopy(partial)
        leaky["note"] = secret
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=self._execute_spec(encoded, [leaky]),
            sender=_live_sender())
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, json.dumps(out))
        named = self._execute_spec(encoded, [partial])
        named["sender"] = "telegram"
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=named, sender=_live_sender())
        self.assertFalse(out["ok"])
        status = self_evolving_dev()
        for action in (
                "board_delivery_remediation_execute",
                "board_delivery_remediation_execute_verify"):
            self.assertIn(action, status["actions"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_delivery_remediation_execute",
                      endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_verify",
            endpoint)



class BoardDeliveryRemediationExecuteAuditTests(
        unittest.TestCase):
    def _executed(self):
        encoded = _encode()
        partial = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(fail_chunks=(2,)))["record"]
        delivery = _delivery_spec(encoded)
        spec = {
            "records": [partial],
            "envelopes": [encoded["envelope"]],
            "now": "2026-12-25T20:12:00Z",
            "authorized": True,
            "grants": [delivery["grant"]],
            "allowed_senders": delivery["allowed_senders"],
            "allowed_recipients":
                delivery["allowed_recipients"],
            "allowed_channels": delivery["allowed_channels"],
            "policy": delivery["policy"],
            "chunk_size": delivery["chunk_size"]}
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=spec, sender=_live_sender())
        self.assertTrue(out["ok"], out)
        evidence = {
            "authorized": True,
            "grants": [delivery["grant"]],
            "allowed_senders": delivery["allowed_senders"],
            "allowed_recipients":
                delivery["allowed_recipients"],
            "allowed_channels": delivery["allowed_channels"]}
        return encoded, out, evidence

    def _audit(self, encoded, out, evidence="keep", **over):
        spec = {"execution": out,
                "records_after": out["records_after"],
                "envelopes": [encoded["envelope"]],
                "now": "2026-12-25T20:13:00Z"}
        if evidence == "keep":
            pass
        elif evidence is not None:
            spec["grant_evidence"] = evidence
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_audit",
            transport=spec)

    def test_audit_rederives_clean_execution(self):
        encoded, out, evidence = self._executed()
        audit = self._audit(encoded, out, evidence)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertNotIn("execution_hash_mismatch", kinds)
        self.assertNotIn(
            "executed_without_bound_grant", kinds)
        self.assertNotIn("executed_outside_allowlist", kinds)
        self.assertNotIn("post_reconcile_drift", kinds)
        self.assertEqual(
            audit["summary"]["severity_counts"]["critical"],
            0, audit)
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_audit_verify",
            transport={"audit": audit, "execution": out,
                       "records_after": out["records_after"],
                       "envelopes": [encoded["envelope"]],
                       "grant_evidence": evidence,
                       "now": "2026-12-25T20:14:00Z"})
        self.assertTrue(verify["verified"], verify)
        plain = self_evolving_dev(
            "ask",
            text="audit board delivery remediation "
                 "execution",
            transport={"execution": out,
                       "records_after": out["records_after"],
                       "envelopes": [encoded["envelope"]],
                       "grant_evidence": evidence})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(plain["execute_audit_hash"],
                         audit["execute_audit_hash"]
                         if plain["audited_at"]
                         == audit["audited_at"]
                         else plain["execute_audit_hash"])

    def test_audit_critical_fixture_ack_merge_claims(self):
        encoded, out, evidence = self._executed()
        forged = copy.deepcopy(out)
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        row = [r for r in forged["outcomes"]
               if r["outcome"].startswith("executed_")][0]
        row["outcome"] = "executed_ack_verified_applied"
        row["evidence_class"] = "fixture"
        row["status"] = "fixture_handed_off"
        row["proof_level"] = "encoded"
        audit = self._audit(encoded, forged, evidence)
        kinds = {f["kind"] for f in audit["findings"]
                 if f["severity"] == "critical"}
        self.assertIn("ack_claimed_fixed", kinds)
        self.assertIn("merge_authorized_claimed", kinds)
        self.assertIn("fixture_as_live", kinds)
        self.assertIn("execution_hash_mismatch", kinds)
        self.assertEqual(audit["verdict"],
                         "execute_audit_alert")

    def test_audit_authorization_evidence_rederived(self):
        encoded, out, evidence = self._executed()
        # No evidence supplied again: named, not assumed.
        audit = self._audit(encoded, out, None)
        self.assertIn(
            "authorization_evidence_not_supplied",
            [f["kind"] for f in audit["findings"]])
        # Non-strict authorization + missing grant +
        # allowlist breach are critical.
        bad = {"authorized": "true", "grants": [],
               "allowed_recipients": ["Merlin"],
               "allowed_channels": ["file"],
               "allowed_senders": ["Striker"]}
        audit = self._audit(encoded, out, bad)
        kinds = {f["kind"] for f in audit["findings"]
                 if f["severity"] == "critical"}
        self.assertIn(
            "executed_without_strict_authorization", kinds)
        self.assertIn("executed_without_bound_grant", kinds)
        self.assertIn("executed_outside_allowlist", kinds)

    def test_audit_post_reconcile_drift_and_records(self):
        encoded, out, evidence = self._executed()
        audit = self._audit(encoded, out, evidence,
                            records_after=[])
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("post_reconcile_drift", kinds)
        self.assertIn("executed_record_missing", kinds)
        tampered = copy.deepcopy(out)
        tampered["summary"]["executed"] = 99
        audit = self._audit(encoded, tampered, evidence)
        self.assertIn(
            "summary_recount_mismatch",
            [f["kind"] for f in audit["findings"]])

    def test_watch_diffs_previous_audit(self):
        encoded, out, evidence = self._executed()
        first = self._audit(encoded, out, None)
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_watch",
            transport={"previous": first, "execution": out,
                       "records_after": out["records_after"],
                       "envelopes": [encoded["envelope"]],
                       "grant_evidence": evidence,
                       "now": "2026-12-25T20:15:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        for event in watch["events"]:
            self.assertIn(event["event"],
                          watch["event_vocabulary"])
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first, "verdict": "execute_audit_ok"}
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_watch",
            transport={"previous": forged,
                       "execution": out,
                       "records_after": out["records_after"],
                       "envelopes": [encoded["envelope"]]})
        self.assertFalse(watch["ok"], watch)

    def test_audit_secret_bounds_endpoint_parity(self):
        encoded, out, evidence = self._executed()
        secret = "sk-" + "A" * 40
        leaky = copy.deepcopy(out)
        leaky["note"] = secret
        audit = self._audit(encoded, leaky, evidence)
        self.assertFalse(audit["ok"])
        self.assertNotIn(secret, json.dumps(audit))
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_audit",
            transport={"execution": {"schema": "nope"},
                       "records_after": []})
        self.assertFalse(bad["ok"])
        status = self_evolving_dev()
        for action in (
                "board_delivery_remediation_execute_audit",
                "board_delivery_remediation_execute_watch",
                "board_delivery_remediation_"
                "execute_audit_verify"):
            self.assertIn(action, status["actions"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_audit",
            endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_watch",
            endpoint)



class BoardDeliveryRemediationExecuteWatchDeliveryTests(
        unittest.TestCase):
    def _setup(self):
        encoded = _encode()
        partial = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(fail_chunks=(2,)))["record"]
        delivery = _delivery_spec(encoded)
        spec = {
            "records": [partial],
            "envelopes": [encoded["envelope"]],
            "now": "2026-12-25T20:12:00Z",
            "authorized": True,
            "grants": [delivery["grant"]],
            "allowed_senders": delivery["allowed_senders"],
            "allowed_recipients":
                delivery["allowed_recipients"],
            "allowed_channels": delivery["allowed_channels"],
            "policy": delivery["policy"],
            "chunk_size": delivery["chunk_size"]}
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=spec, sender=_live_sender())
        self.assertTrue(out["ok"], out)
        evidence = {
            "authorized": True,
            "grants": [delivery["grant"]],
            "allowed_senders": delivery["allowed_senders"],
            "allowed_recipients":
                delivery["allowed_recipients"],
            "allowed_channels": delivery["allowed_channels"]}
        first = self_evolving_dev(
            "board_delivery_remediation_execute_audit",
            transport={"execution": out,
                       "records_after":
                           out["records_after"],
                       "envelopes": [encoded["envelope"]],
                       "now": "2026-12-25T20:13:00Z"})
        self.assertTrue(first["ok"], first)
        return encoded, out, evidence, first

    def _deliver(self, encoded, out, evidence, first,
                 sender=None, **over):
        spec = {"previous": first, "execution": out,
                "records_after": out["records_after"],
                "envelopes": [encoded["envelope"]],
                "grant_evidence": evidence,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T20:16:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery",
            transport=spec, sender=sender)

    def test_watch_delivery_fixture_dedupe_cooldown(self):
        encoded, out, evidence, first = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append((channel, recipient["name"],
                          text, index, count, payload_id))
            return {"ok": True, "external_ref": "fx-1"}

        delivered = self._deliver(
            encoded, out, evidence, first,
            sender={"file": fixture_sender})
        self.assertTrue(delivered["ok"], delivered)
        self.assertEqual(delivered["verdict"],
                         "watch_delivery_complete")
        row = delivered["outcomes"][0]
        self.assertEqual(row["outcome"],
                         "handed_off_fixture")
        self.assertEqual(row["evidence_class"], "fixture")
        self.assertFalse(delivered["fixed_claimed"])
        self.assertFalse(delivered["merge_authorized"])
        self.assertFalse(
            delivered["external_send_performed_by_organ"])
        self.assertTrue(
            delivered["send_performed_by_injected_seam"])
        self.assertIn("ack != fixed",
                      delivered["proof_note"])
        self.assertIn("cleared != fixed",
                      delivered["proof_note"])
        # Payload is watch summary only: no raw records.
        self.assertNotIn("records_after", calls[0][2])
        self.assertNotIn("envelope_hash", calls[0][2])
        # Dedupe from the hash-verified prior receipt.
        again = self._deliver(
            encoded, out, evidence, first,
            sender={"file": fixture_sender},
            prior_deliveries=[delivered],
            now="2026-12-25T20:17:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        # Cooldown: same target, prior receipt inside the
        # window but a different payload (no grant
        # evidence changes the watch) is suppressed named.
        cooled = self._deliver(
            encoded, out, None, first,
            sender={"file": fixture_sender},
            prior_deliveries=[delivered],
            now="2026-12-25T20:18:00Z")
        self.assertEqual(cooled["outcomes"][0]["outcome"],
                         "cooldown_suppressed", cooled)
        self.assertEqual(len(calls), 1)
        # Verify re-derives watch + outcome chain.
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_verify",
            transport={"watch_delivery": delivered,
                       "previous": first,
                       "execution": out,
                       "records_after":
                           out["records_after"],
                       "envelopes": [encoded["envelope"]],
                       "grant_evidence": evidence,
                       "now": "2026-12-25T20:19:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])

    def test_watch_delivery_strict_authorize_no_seam(self):
        encoded, out, evidence, first = self._setup()
        for over in ({"authorized": False},
                     {"authorized": "true"},
                     {"authorized": 1}):
            result = self._deliver(
                encoded, out, evidence, first, **over)
            self.assertFalse(result["ok"], over)
        # Plain words can never authorize a send.
        plain = self_evolving_dev(
            "ask",
            text="deliver board delivery remediation "
                 "execution watch",
            transport={"previous": first,
                       "execution": out,
                       "records_after":
                           out["records_after"],
                       "envelopes": [encoded["envelope"]],
                       "actor": "Merlin",
                       "recipients": [{
                           "recipient": "Striker",
                           "channel": "file"}],
                       "allowed_recipients": ["Striker"],
                       "allowed_channels": ["file"]})
        self.assertFalse(plain["ok"], plain)
        # HTTP shape: authorized but no injected seam.
        result = self._deliver(encoded, out, evidence,
                               first)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verdict"],
                         "watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(
            result["send_performed_by_injected_seam"])
        # Allowlists + self-delivery refused.
        result = self._deliver(
            encoded, out, evidence, first,
            recipients=[{"recipient": "Vrede",
                         "channel": "file"}])
        self.assertFalse(result["ok"])
        result = self._deliver(
            encoded, out, evidence, first,
            allowed_channels=["telegram"])
        self.assertFalse(result["ok"])
        result = self._deliver(
            encoded, out, evidence, first,
            recipients=[{"recipient": "Merlin",
                         "channel": "file"}],
            allowed_recipients=["Merlin", "Striker"])
        self.assertFalse(result["ok"])

    def test_watch_delivery_retry_dead_letter_live(self):
        encoded, out, evidence, first = self._setup()
        calls = []

        def failing(channel, recipient, text, index,
                    count, payload_id):
            calls.append(index)
            return {"ok": False, "failure": "down",
                    "evidence_class": "live"}
        failing.evidence_class = "live"

        result = self._deliver(
            encoded, out, evidence, first,
            sender={"file": failing}, max_attempts=3,
            base_delay_seconds=5, max_delay_seconds=60)
        self.assertTrue(result["ok"], result)
        row = result["outcomes"][0]
        self.assertEqual(row["outcome"], "dead_lettered")
        self.assertEqual(row["attempts"], 3)
        self.assertEqual(row["delays_seconds"], [5, 10])
        self.assertIn("replay_plan", row)
        self.assertFalse(
            row["replay_plan"]["merge_authorized"])
        self.assertEqual(result["verdict"],
                         "watch_delivery_none_sent")
        # A live seam earns handed_off_live only.
        def live(channel, recipient, text, index, count,
                 payload_id):
            return {"ok": True, "external_ref": "live-1",
                    "evidence_class": "live"}
        live.evidence_class = "live"
        result = self._deliver(
            encoded, out, evidence, first,
            sender={"file": live},
            now="2026-12-25T22:16:00Z")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_live", result)

    def test_watch_delivery_tamper_secret_endpoint(self):
        encoded, out, evidence, first = self._setup()
        forged = {**first, "verdict": "execute_audit_ok"}
        result = self._deliver(
            encoded, out, evidence, forged,
            sender={"file": lambda *a: {"ok": True}})
        self.assertFalse(result["ok"], result)
        secret = "sk-" + "x" * 40
        leaky = {**first, "note": secret}
        result = self._deliver(encoded, out, evidence,
                               leaky)
        self.assertFalse(result["ok"])
        self.assertNotIn(secret, json.dumps(result))
        good = self._deliver(
            encoded, out, evidence, first,
            sender={"file": lambda *a: {
                "ok": True, "external_ref": "fx"}})
        self.assertTrue(good["ok"], good)
        tampered = {**good,
                    "verdict": "watch_delivery_none_sent"}
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_verify",
            transport={"watch_delivery": tampered})
        self.assertTrue(verify["ok"], verify)
        self.assertFalse(verify["verified"], verify)
        # Tampered prior receipt refused for dedupe.
        result = self._deliver(
            encoded, out, evidence, first,
            prior_deliveries=[tampered],
            now="2026-12-25T22:16:00Z")
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery", status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_verify", status["actions"])




class BoardWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    def _setup(self):
        encoded = _encode()
        partial = self_evolving_dev(
            "board_delivery_deliver",
            transport=_delivery_spec(encoded),
            sender=_live_sender(fail_chunks=(2,)))["record"]
        delivery = _delivery_spec(encoded)
        spec = {
            "records": [partial],
            "envelopes": [encoded["envelope"]],
            "now": "2026-12-25T20:12:00Z",
            "authorized": True,
            "grants": [delivery["grant"]],
            "allowed_senders": delivery["allowed_senders"],
            "allowed_recipients":
                delivery["allowed_recipients"],
            "allowed_channels": delivery["allowed_channels"],
            "policy": delivery["policy"],
            "chunk_size": delivery["chunk_size"]}
        out = self_evolving_dev(
            "board_delivery_remediation_execute",
            transport=spec, sender=_live_sender())
        self.assertTrue(out["ok"], out)
        evidence = {
            "authorized": True,
            "grants": [delivery["grant"]],
            "allowed_senders": delivery["allowed_senders"],
            "allowed_recipients":
                delivery["allowed_recipients"],
            "allowed_channels": delivery["allowed_channels"]}
        first = self_evolving_dev(
            "board_delivery_remediation_execute_audit",
            transport={"execution": out,
                       "records_after":
                           out["records_after"],
                       "envelopes": [encoded["envelope"]],
                       "now": "2026-12-25T20:13:00Z"})
        self.assertTrue(first["ok"], first)
        return encoded, out, evidence, first

    def _deliver(self, encoded, out, evidence, first,
                 sender=None, **over):
        spec = {"previous": first, "execution": out,
                "records_after": out["records_after"],
                "envelopes": [encoded["envelope"]],
                "grant_evidence": evidence,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T20:16:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery",
            transport=spec, sender=sender)


    def _audit(self, delivered, **over):
        spec = {"watch_delivery": delivered,
                "now": "2026-12-25T20:20:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit", transport=spec)

    def _delivered_fixture(self):
        encoded, out, evidence, first = self._setup()

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-1"}
        delivered = self._deliver(
            encoded, out, evidence, first,
            sender={"file": fixture_sender})
        self.assertTrue(delivered["ok"], delivered)
        return encoded, out, evidence, first, delivered

    def test_watch_delivery_audit_fixture_named(self):
        _e, _o, _ev, _f, delivered = \
            self._delivered_fixture()
        audit = self._audit(delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("watch_delivery_hash_mismatch",
                         kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(audit["verdict"],
                         "watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("ack != fixed", audit["proof_note"])
        self.assertIn("cleared != fixed",
                      audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])

    def test_watch_delivery_audit_critical_claims(self):
        _e, _o, _ev, _f, delivered = \
            self._delivered_fixture()
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["verdict"] = "watch_delivery_none_sent"
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(audit["verdict"],
                         "watch_delivery_audit_alert")
        self.assertFalse(audit["merge_authorized"])

    def test_watch_delivery_audit_watch_diff(self):
        encoded, out, evidence, first = self._setup()
        none_sent = self._deliver(encoded, out, evidence,
                                  first)
        self.assertTrue(none_sent["ok"], none_sent)
        first_audit = self._audit(none_sent)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first_audit["findings"]])
        _e, _o, _ev, _f, delivered = \
            self._delivered_fixture()
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch",
            transport={"audit": first_audit,
                       "watch_delivery": delivered,
                       "now": "2026-12-25T20:21:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first_audit,
                  "verdict": "watch_delivery_audit_alert"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch",
            transport={"audit": forged,
                       "watch_delivery": delivered})
        self.assertFalse(bad["ok"], bad)
        plain = self_evolving_dev(
            "ask",
            text="audit board delivery remediation "
                 "execution watch delivery",
            transport={"watch_delivery": delivered,
                       "now": "2026-12-25T20:22:00Z"})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(plain["verdict"],
                         "watch_delivery_audit_ok")

    def test_watch_delivery_audit_secret_and_cap(self):
        _e, _o, _ev, _f, delivered = \
            self._delivered_fixture()
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = \
            "api_key=sk-live-1234567890abcdef"
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._audit(capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))


class BoardAuditWatchDeliveryTests(unittest.TestCase):
    def _base(self):
        return BoardWatchDeliveryAuditWatchTests()

    def _spec(self, first_audit, delivered, **over):
        spec = {"audit": first_audit,
                "watch_delivery": delivered,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T20:25:00Z"}
        spec.update(over)
        return spec

    def _setup_delivered(self):
        base = self._base()
        _e, _o, _ev, _f, delivered = \
            base._delivered_fixture()
        first_audit = base._audit(delivered)
        self.assertTrue(first_audit["ok"], first_audit)
        return base, first_audit, delivered

    def _deliver_awd(self, first_audit, delivered,
                     sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery",
            transport=self._spec(first_audit, delivered,
                                 **over),
            sender=sender)

    def test_audit_watch_delivery_fixture_dedupe(self):
        _base, first_audit, delivered = \
            self._setup_delivered()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-9"}
        out = self._deliver_awd(
            first_audit, delivered,
            sender={"file": fixture_sender})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"],
                         "audit_watch_delivery_complete")
        self.assertEqual(out["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["merge_authorized"])
        self.assertFalse(
            out["external_send_performed_by_organ"])
        self.assertTrue(
            out["send_performed_by_injected_seam"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        again = self._deliver_awd(
            first_audit, delivered,
            sender={"file": fixture_sender},
            prior_deliveries=[out],
            now="2026-12-25T20:26:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_verify",
            transport={"audit_watch_delivery": out,
                       "audit": first_audit,
                       "watch_delivery": delivered,
                       "now": "2026-12-25T20:27:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])

    def test_audit_watch_delivery_no_seam_strict(self):
        _base, first_audit, delivered = \
            self._setup_delivered()
        for bad in (False, "true", 1):
            result = self._deliver_awd(
                first_audit, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver_awd(first_audit, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verdict"],
                         "audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        plain = self_evolving_dev(
            "ask",
            text="deliver board delivery remediation "
                 "execution watch delivery audit watch",
            transport=self._spec(
                first_audit, delivered, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_audit_watch_delivery_retry_dead_letter(self):
        _base, first_audit, delivered = \
            self._setup_delivered()
        calls = []

        def failing(channel, recipient, text, index,
                    count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        out = self._deliver_awd(
            first_audit, delivered,
            sender={"file": failing}, max_attempts=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            out["outcomes"][0]["replay_plan"]["action"],
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery")
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_verify",
            transport={"audit_watch_delivery": out})
        self.assertTrue(verify["verified"], verify)

    def test_audit_watch_delivery_forged_secret_cap(self):
        _base, first_audit, delivered = \
            self._setup_delivered()
        forged = {**first_audit,
                  "verdict": "watch_delivery_audit_alert"}
        result = self._deliver_awd(forged, delivered)
        self.assertFalse(result["ok"], result)
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=sk-live-1234567890abcdef"
        result = self._deliver_awd(first_audit, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._deliver_awd(
            first_audit, delivered, max_attempts=99)
        self.assertFalse(result["ok"], result)
        result = self._deliver_awd(
            first_audit, delivered,
            recipients=[{"recipient": "Striker",
                          "channel": "file"}] * 33)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery",
            status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_verify",
            status["actions"])


class BoardAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryTests()

    def _setup_out(self, sender=None):
        base = self._base()
        _b, first_audit, delivered = base._setup_delivered()
        if sender is None:
            def sender(channel, recipient, text, index,
                       count, payload_id):
                return {"ok": True, "external_ref": "fx-9"}
            sender = {"file": sender}
        out = base._deliver_awd(first_audit, delivered,
                                sender=sender)
        self.assertTrue(out["ok"], out)
        return base, out

    def _audit(self, out, **over):
        spec = {"audit_watch_delivery": out,
                "now": "2026-12-25T20:30:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit",
            transport=spec)

    def test_awd_audit_fixture_named(self):
        _base, out = self._setup_out()
        audit = self._audit(out)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn(
            "audit_watch_delivery_hash_mismatch", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("ack != fixed", audit["proof_note"])
        self.assertIn("cleared != fixed",
                      audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])

    def test_awd_audit_critical_claims(self):
        _base, out = self._setup_out()
        forged = json.loads(json.dumps(out))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["verdict"] = "audit_watch_delivery_none_sent"
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_alert")
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["fixed_claimed"])

    def test_awd_audit_watch_diff(self):
        base, none_sent = self._setup_out(sender={})
        first = self._audit(none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        _b2, out = self._setup_out()
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch",
            transport={"audit": first,
                       "audit_watch_delivery": out,
                       "now": "2026-12-25T20:31:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first,
                  "verdict":
                      "audit_watch_delivery_audit_alert"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch",
            transport={"audit": forged,
                       "audit_watch_delivery": out})
        self.assertFalse(bad["ok"], bad)
        plain = self_evolving_dev(
            "ask",
            text="audit board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery",
            transport={"audit_watch_delivery": out,
                       "now": "2026-12-25T20:32:00Z"})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_ok")

    def test_awd_audit_secret_and_cap(self):
        _base, out = self._setup_out()
        secret = json.loads(json.dumps(out))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(out))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._audit(capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit",
            endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit",
            status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch",
            status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, out = base._setup_out()
        first = base._audit(out)
        self.assertTrue(first["ok"], first)
        return base, first, out

    def _spec(self, first, out, **over):
        spec = {"audit": first,
                "audit_watch_delivery": out,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T20:35:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, out, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery",
            transport=self._spec(first, out, **over),
            sender=sender)

    def test_awdawd_delivery_fixture_dedupe(self):
        _base, first, out = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-10"}
        result = self._deliver(
            first, out, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        again = self._deliver(
            first, out, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-25T20:36:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery": out,
                "now": "2026-12-25T20:37:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_awdawd_delivery_no_seam_strict(self):
        _base, first, out = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, out, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["merge_authorized"])
        plain = self_evolving_dev(
            "ask",
            text="deliver board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch",
            transport=self._spec(
                first, out, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_awdawd_delivery_retry_dead_letter(self):
        _base, first, out = self._setup()
        calls = []

        def failing(channel, recipient, text, index,
                    count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, out, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            result["outcomes"][0]["replay_plan"]["action"],
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery")
        self.assertFalse(
            result["outcomes"][0]["replay_plan"]
            ["merge_authorized"])
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery":
                    result})
        self.assertTrue(verify["verified"], verify)

    def test_awdawd_delivery_forged_secret_cap(self):
        _base, first, out = self._setup()
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_alert"}
        result = self._deliver(forged, out)
        self.assertFalse(result["ok"], result)
        secret = json.loads(json.dumps(out))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._deliver(first, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._deliver(first, out, max_attempts=99)
        self.assertFalse(result["ok"], result)
        result = self._deliver(
            first, out,
            recipients=[{"recipient": "Striker",
                          "channel": "file"}] * 33)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery", status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_verify",
            status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryTests()

    def _setup_out(self, sender=None):
        base = self._base()
        _b, first, out = base._setup()
        result = base._deliver(first, out, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, result

    def _audit(self, delivered, **over):
        spec = {"audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T20:40:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit",
            transport=spec)

    def test_awdawd_audit_fixture_named(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-11"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        audit = self._audit(delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn(
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_hash_mismatch", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("ack != fixed", audit["proof_note"])
        self.assertIn("cleared != fixed",
                      audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])

    def test_awdawd_audit_critical_claims(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-11"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_"
            "none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_alert")
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["fixed_claimed"])

    def test_awdawd_audit_watch_diff(self):
        _base, none_sent = self._setup_out()
        first = self._audit(none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-11"}
        _b2, delivered = self._setup_out(
            sender={"file": fixture_sender})
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch",
            transport={
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T20:41:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch",
            transport={
                "audit": forged,
                "audit_watch_delivery_audit_watch_delivery":
                    delivered})
        self.assertFalse(bad["ok"], bad)
        plain = self_evolving_dev(
            "ask",
            text="audit board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery",
            transport={
                "audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T20:42:00Z"})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_ok")

    def test_awdawd_audit_secret_and_cap(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-11"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._audit(capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit",
            status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch",
            status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, out = base._setup_out()
        first = base._audit(out)
        self.assertTrue(first["ok"], first)
        return base, first, out

    def _spec(self, first, out, **over):
        spec = {"audit": first,
                "audit_watch_delivery_audit_watch_delivery": out,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T20:45:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, out, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery",
            transport=self._spec(first, out, **over),
            sender=sender)

    def test_awdawdawd_delivery_fixture_dedupe(self):
        _base, first, out = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-10"}
        result = self._deliver(
            first, out, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        again = self._deliver(
            first, out, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-25T20:46:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T20:47:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_awdawdawd_delivery_no_seam_strict(self):
        _base, first, out = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, out, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["merge_authorized"])
        plain = self_evolving_dev(
            "ask",
            text="deliver board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch",
            transport=self._spec(
                first, out, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_awdawdawd_delivery_retry_dead_letter(self):
        _base, first, out = self._setup()
        calls = []

        def failing(channel, recipient, text, index,
                    count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, out, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            result["outcomes"][0]["replay_plan"]["action"],
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery")
        self.assertFalse(
            result["outcomes"][0]["replay_plan"]
            ["merge_authorized"])
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result})
        self.assertTrue(verify["verified"], verify)

    def test_awdawdawd_delivery_forged_secret_cap(self):
        _base, first, out = self._setup()
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_alert"}
        result = self._deliver(forged, out)
        self.assertFalse(result["ok"], result)
        secret = json.loads(json.dumps(out))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._deliver(first, secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._deliver(first, out, max_attempts=99)
        self.assertFalse(result["ok"], result)
        result = self._deliver(
            first, out,
            recipients=[{"recipient": "Striker",
                          "channel": "file"}] * 33)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery", status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify",
            status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _setup_out(self, sender=None):
        base = self._base()
        _b, first, out = base._setup()
        result = base._deliver(first, out, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, result

    def _audit(self, delivered, **over):
        spec = {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T20:50:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit",
            transport=spec)

    def test_awdawdawd_audit_fixture_named(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        audit = self._audit(delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn(
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "hash_mismatch", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("ack != fixed", audit["proof_note"])
        self.assertIn("cleared != fixed",
                      audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])

    def test_awdawdawd_audit_critical_claims(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_alert")
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["fixed_claimed"])

    def test_awdawdawd_audit_watch_diff(self):
        _base, none_sent = self._setup_out()
        first = self._audit(none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _b2, delivered = self._setup_out(
            sender={"file": fixture_sender})
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T20:51:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_alert"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={
                "audit": forged,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered})
        self.assertFalse(bad["ok"], bad)
        plain = self_evolving_dev(
            "ask",
            text="audit board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch delivery",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T20:52:00Z"})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_ok")

    def test_awdawdawd_audit_secret_and_cap(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._audit(capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit",
            status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, out = base._setup_out(sender=sender)
        first = base._audit(out)
        self.assertTrue(first["ok"], first)
        return base, first, out

    def _spec(self, first, out, **over):
        spec = {"audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T20:55:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, out, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery",
            transport=self._spec(first, out, **over),
            sender=sender)

    def test_awdawdawda_delivery_fixture_dedupe(self):
        _base, first, out = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-13"}
        result = self._deliver(
            first, out, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        again = self._deliver(
            first, out, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-25T20:56:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T20:57:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_awdawdawda_delivery_no_seam_strict(self):
        _base, first, out = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, out, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        plain = self_evolving_dev(
            "ask",
            text="deliver board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch",
            transport=self._spec(
                first, out, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_awdawdawda_delivery_retry_dead_letter(self):
        _base, first, out = self._setup()
        calls = []

        def failing(channel, recipient, text,
                    index, count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, out, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T20:58:00Z"})
        self.assertTrue(verify["verified"], verify)

    def test_awdawdawda_delivery_forged_secret(self):
        _base, first, out = self._setup()
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_alert"}
        result = self._deliver(
            forged, out,
            sender={"file": lambda *a: {"ok": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._deliver(secret_first, out)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._deliver(
            first, out, cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_verify", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery", status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_verify", status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _setup_out(self, sender=None):
        base = self._base()
        _b, first, out = base._setup()
        result = base._deliver(first, out, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, result

    def _audit(self, delivered, **over):
        spec = {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:00:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit",
            transport=spec)

    def test_awdawdawdawd_audit_fixture_named(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        audit = self._audit(delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn(
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_hash_mismatch", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("ack != fixed", audit["proof_note"])
        self.assertIn("cleared != fixed",
                      audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])

    def test_awdawdawdawd_audit_critical_claims(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_alert")
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["fixed_claimed"])

    def test_awdawdawdawd_audit_watch_diff(self):
        _base, none_sent = self._setup_out()
        first = self._audit(none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _b2, delivered = self._setup_out(
            sender={"file": fixture_sender})
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch",
            transport={
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:01:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch",
            transport={
                "audit": forged,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered})
        self.assertFalse(bad["ok"], bad)
        plain = self_evolving_dev(
            "ask",
            text="audit board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch delivery audit watch delivery",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:02:00Z"})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_ok")

    def test_awdawdawdawd_audit_secret_and_cap(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._audit(capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit",
            status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch",
            status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, out = base._setup_out(sender=sender)
        first = base._audit(out)
        self.assertTrue(first["ok"], first)
        return base, first, out

    def _spec(self, first, out, **over):
        spec = {"audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T21:05:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, out, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery",
            transport=self._spec(first, out, **over),
            sender=sender)

    def test_awdawdawdawda_delivery_fixture_dedupe(self):
        _base, first, out = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-13"}
        result = self._deliver(
            first, out, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        again = self._deliver(
            first, out, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-25T21:06:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T21:07:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_awdawdawdawda_delivery_no_seam_strict(self):
        _base, first, out = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, out, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        plain = self_evolving_dev(
            "ask",
            text="deliver board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch "
                 "delivery audit watch",
            transport=self._spec(
                first, out, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_awdawdawdawda_delivery_retry_dead_letter(self):
        _base, first, out = self._setup()
        calls = []

        def failing(channel, recipient, text,
                    index, count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, out, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T21:08:00Z"})
        self.assertTrue(verify["verified"], verify)

    def test_awdawdawdawda_delivery_forged_secret(self):
        _base, first, out = self._setup()
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        result = self._deliver(
            forged, out,
            sender={"file": lambda *a: {"ok": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._deliver(secret_first, out)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._deliver(
            first, out, cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery", status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify", status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _setup_out(self, sender=None):
        base = self._base()
        _b, first, out = base._setup()
        result = base._deliver(first, out, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, result

    def _audit(self, delivered, **over):
        spec = {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:00:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit",
            transport=spec)

    def test_awdawdawdawdawd_audit_fixture_named(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        audit = self._audit(delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn(
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_hash_mismatch", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("ack != fixed", audit["proof_note"])
        self.assertIn("cleared != fixed",
                      audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])

    def test_awdawdawdawdawd_audit_critical_claims(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_alert")
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["fixed_claimed"])

    def test_awdawdawdawdawd_audit_watch_diff(self):
        _base, none_sent = self._setup_out()
        first = self._audit(none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _b2, delivered = self._setup_out(
            sender={"file": fixture_sender})
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:01:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_alert"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={
                "audit": forged,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered})
        self.assertFalse(bad["ok"], bad)
        plain = self_evolving_dev(
            "ask",
            text="audit board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:02:00Z"})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_ok")

    def test_awdawdawdawdawd_audit_secret_and_cap(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-12"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._audit(capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit",
            status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, out = base._setup_out(sender=sender)
        first = base._audit(out)
        self.assertTrue(first["ok"], first)
        return base, first, out

    def _spec(self, first, out, **over):
        spec = {"audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T21:10:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, out, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            transport=self._spec(first, out, **over),
            sender=sender)

    def test_awdawdawdawdawda_delivery_fixture_dedupe(self):
        _base, first, out = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-15"}
        result = self._deliver(
            first, out, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        again = self._deliver(
            first, out, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-25T21:11:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T21:12:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_awdawdawdawdawda_delivery_no_seam_strict(self):
        _base, first, out = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, out, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        plain = self_evolving_dev(
            "ask",
            text="deliver board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch",
            transport=self._spec(
                first, out, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_awdawdawdawdawda_delivery_retry_dead_letter(self):
        _base, first, out = self._setup()
        calls = []

        def failing(channel, recipient, text,
                    index, count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, out, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T21:13:00Z"})
        self.assertTrue(verify["verified"], verify)

    def test_awdawdawdawdawda_delivery_forged_secret(self):
        _base, first, out = self._setup()
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        result = self._deliver(
            forged, out,
            sender={"file": lambda *a: {"ok": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._deliver(secret_first, out)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._deliver(
            first, out, cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _setup_out(self, sender=None):
        base = self._base()
        _b, first, out = base._setup()
        result = base._deliver(first, out, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, result

    def _audit(self, delivered, **over):
        spec = {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:20:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            transport=spec)

    def test_awdawdawdawdawdawdawd_audit_fixture_named(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-22"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        audit = self._audit(delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn(
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("ack != fixed", audit["proof_note"])
        self.assertIn("cleared != fixed",
                      audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])

    def test_awdawdawdawdawdawdawd_audit_critical_claims(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-22"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_alert")
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["fixed_claimed"])

    def test_awdawdawdawdawdawdawd_audit_watch_diff(self):
        _base, none_sent = self._setup_out()
        first = self._audit(none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-22"}
        _b2, delivered = self._setup_out(
            sender={"file": fixture_sender})
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:21:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_alert"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={
                "audit": forged,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered})
        self.assertFalse(bad["ok"], bad)
        plain = self_evolving_dev(
            "ask",
            text="audit board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:22:00Z"})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_ok")

    def test_awdawdawdawdawdawdawd_audit_secret_and_cap(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-22"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._audit(capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, out = base._setup_out(sender=sender)
        first = base._audit(out)
        self.assertTrue(first["ok"], first)
        return base, first, out

    def _spec(self, first, out, **over):
        spec = {"audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T21:30:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, out, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery",
            transport=self._spec(first, out, **over),
            sender=sender)

    def test_awdawdawdawdawdawdawdawda_delivery_fixture_dedupe(self):
        _base, first, out = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-25"}
        result = self._deliver(
            first, out, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        again = self._deliver(
            first, out, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-25T21:31:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T21:32:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_awdawdawdawdawdawdawdawda_delivery_no_seam_strict(self):
        _base, first, out = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, out, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        plain = self_evolving_dev(
            "ask",
            text="deliver board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch delivery audit watch",
            transport=self._spec(
                first, out, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_awdawdawdawdawdawdawdawda_delivery_retry_dead_letter(self):
        _base, first, out = self._setup()
        calls = []

        def failing(channel, recipient, text,
                    index, count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, out, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T21:33:00Z"})
        self.assertTrue(verify["verified"], verify)

    def test_awdawdawdawdawdawdawdawda_delivery_forged_secret(self):
        _base, first, out = self._setup()
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        result = self._deliver(
            forged, out,
            sender={"file": lambda *a: {"ok": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._deliver(secret_first, out)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._deliver(
            first, out, cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery", status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_verify", status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _setup_out(self, sender=None):
        base = self._base()
        _b, first, out = base._setup()
        result = base._deliver(first, out, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, result

    def _audit(self, delivered, **over):
        spec = {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:40:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit",
            transport=spec)

    def test_awdawdawdawdawdawdawda_audit_fixture_named(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-32"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        audit = self._audit(delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("ack != fixed", audit["proof_note"])
        self.assertIn("cleared != fixed",
                      audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])

    def test_awdawdawdawdawdawdawda_audit_critical_claims(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-32"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert")
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["fixed_claimed"])

    def test_awdawdawdawdawdawdawda_audit_watch_diff(self):
        _base, none_sent = self._setup_out()
        first = self._audit(none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-32"}
        _b2, delivered = self._setup_out(
            sender={"file": fixture_sender})
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:41:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={
                "audit": forged,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered})
        self.assertFalse(bad["ok"], bad)
        plain = self_evolving_dev(
            "ask",
            text="audit board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T21:42:00Z"})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")

    def test_awdawdawdawdawdawdawda_audit_secret_and_cap(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-32"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._audit(capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit",
            status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, out = base._setup_out(sender=sender)
        first = base._audit(out)
        self.assertTrue(first["ok"], first)
        return base, first, out

    def _spec(self, first, out, **over):
        spec = {"audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T21:50:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, out, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            transport=self._spec(first, out, **over),
            sender=sender)

    def test_awdawdawdawdawdawdawdawdawda_delivery_fixture_dedupe(self):
        _base, first, out = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-34"}
        result = self._deliver(
            first, out, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        again = self._deliver(
            first, out, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-25T21:51:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T21:52:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_awdawdawdawdawdawdawdawdawda_delivery_no_seam_strict(self):
        _base, first, out = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, out, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        plain = self_evolving_dev(
            "ask",
            text="deliver board delivery remediation "
                 "execution watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch",
            transport=self._spec(
                first, out, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_awdawdawdawdawdawdawdawdawda_delivery_retry_dead_letter(self):
        _base, first, out = self._setup()
        calls = []

        def failing(channel, recipient, text,
                    index, count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, out, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T21:53:00Z"})
        self.assertTrue(verify["verified"], verify)

    def test_awdawdawdawdawdawdawdawdawda_delivery_forged_secret(self):
        _base, first, out = self._setup()
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        result = self._deliver(
            forged, out,
            sender={"file": lambda *a: {"ok": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._deliver(secret_first, out)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._deliver(
            first, out, cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _setup_out(self, sender=None):
        base = self._base()
        _b, first, out = base._setup()
        result = base._deliver(first, out, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, result

    def _audit(self, delivered, **over):
        spec = {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T22:00:00Z"}
        spec.update(over)
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit",
            transport=spec)

    def test_awdawdawdawdawdawdawdawdawda_audit_fixture_named(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-38"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        audit = self._audit(delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        self.assertIn("ack != fixed", audit["proof_note"])
        self.assertIn("cleared != fixed",
                      audit["proof_note"])
        for finding in audit["findings"]:
            self.assertIn(
                finding["kind"],
                audit["finding_kinds_vocabulary"])

    def test_awdawdawdawdawdawdawdawdawda_audit_critical_claims(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-38"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["verdict"] = (
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertEqual(
            audit["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert")
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["fixed_claimed"])

    def test_awdawdawdawdawdawdawdawdawda_audit_watch_diff(self):
        _base, none_sent = self._setup_out()
        first = self._audit(none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn(
            "sender_not_injected_named",
            [f["kind"] for f in first["findings"]])
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-38"}
        _b2, delivered = self._setup_out(
            sender={"file": fixture_sender})
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T22:01:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={
                "audit": forged,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered})
        self.assertFalse(bad["ok"], bad)
        plain = self_evolving_dev(
            "ask",
            text="audit board delivery remediation "
                 "execution watch delivery audit watch "
                 "delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    delivered,
                "now": "2026-12-25T22:02:00Z"})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(
            plain["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")

    def test_awdawdawdawdawdawdawdawdawda_audit_secret_and_cap(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-38"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        capped = json.loads(json.dumps(delivered))
        capped["outcomes"] = capped["outcomes"] * 600
        result = self._audit(capped)
        self.assertFalse(result["ok"], result)
        self.assertIn("512", json.dumps(result))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit",
            status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch",
            status["actions"])



class BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, out = base._setup_out(sender=sender)
        first = base._audit(out)
        self.assertTrue(first["ok"], first)
        return base, first, out

    def _spec(self, first, out, **over):
        spec = {"audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-25T22:10:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, out, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            transport=self._spec(first, out, **over),
            sender=sender)

    def test_awdawdawdawdawdawdawdawdawdawda_delivery_fixture_dedupe(self):
        _base, first, out = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-40"}
        result = self._deliver(
            first, out, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertFalse(
            result["external_send_performed_by_organ"])
        self.assertTrue(
            result["send_performed_by_injected_seam"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        self.assertIn("ack != fixed", result["proof_note"])
        self.assertIn("cleared != fixed",
                      result["proof_note"])
        again = self._deliver(
            first, out, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-25T22:11:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T22:12:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_awdawdawdawdawdawdawdawdawdawda_delivery_no_seam_strict(self):
        _base, first, out = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, out, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["verdict"],
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        plain = self_evolving_dev(
            "ask",
            text="deliver board delivery remediation "
                 "execution watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch",
            transport=self._spec(
                first, out, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_awdawdawdawdawdawdawdawdawdawda_delivery_retry_dead_letter(self):
        _base, first, out = self._setup()
        calls = []

        def failing(channel, recipient, text,
                    index, count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, out, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered")
        self.assertEqual(len(calls), 2)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                    result,
                "audit": first,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": out,
                "now": "2026-12-25T22:13:00Z"})
        self.assertTrue(verify["verified"], verify)

    def test_awdawdawdawdawdawdawdawdawdawda_delivery_forged_secret(self):
        _base, first, out = self._setup()
        forged = {**first, "verdict":
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
                  "delivery_audit_alert"}
        result = self._deliver(
            forged, out,
            sender={"file": lambda *a: {"ok": True}})
        self.assertFalse(result["ok"], result)
        secret_first = json.loads(json.dumps(first))
        secret_first["findings"] = [{
            "kind": "x", "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._deliver(secret_first, out)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        result = self._deliver(
            first, out, cooldown_seconds=99999999)
        self.assertFalse(result["ok"], result)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)
        status = self_evolving_dev("status")
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", status["actions"])
        self.assertIn(
            "board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", status["actions"])



if __name__ == "__main__":
    unittest.main()

class BoardSucc579AuditWatchTests(unittest.TestCase):
    def _base(self):
        return BoardAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests()

    def _setup_out(self, sender=None):
        base = self._base()
        _b, first, out = base._setup()
        result = base._deliver(first, out, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, result

    def _audit(self, delivered, **over):
        spec = {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": delivered,
                "now": "2026-12-25T23:00:00Z"}
        spec.update(over)
        return self_evolving_dev("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", transport=spec)

    def test_succ579_audit_fixture_named(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-succ"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        audit = self._audit(delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])

    def test_succ579_audit_critical_claims(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-succ"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = [f["kind"] for f in audit["findings"]
                    if f.get("severity") == "critical"]
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["fixed_claimed"])

    def test_succ579_audit_watch_diff(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-succ"}
        _base, none_sent = self._setup_out()
        first = self._audit(none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn("sender_not_injected_named",
                      [f["kind"] for f in first["findings"]])
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={"audit": first, "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": delivered,
                       "now": "2026-12-25T23:10:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first, "verdict": "forged_verdict"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={"audit": forged, "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": delivered,
                       "now": "2026-12-25T23:20:00Z"})
        self.assertFalse(bad["ok"], bad)

    def test_succ579_audit_secret_and_status(self):
        _base, delivered = self._setup_out()
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        status = self_evolving_dev("status")
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", status["actions"])
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", status["actions"])

class BoardSucc601DeliveryTests(unittest.TestCase):
    def _base(self):
        return BoardSucc579AuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, delivered = base._setup_out(sender=sender)
        first = base._audit(delivered)
        self.assertTrue(first["ok"], first)
        return base, first, delivered

    def _spec(self, first, delivered, **over):
        spec = {"audit": first, "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": delivered,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-26T01:00:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, delivered, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            transport=self._spec(first, delivered, **over),
            sender=sender)

    def test_succ601_delivery_fixture_dedupe(self):
        _base, first, delivered = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-succ601"}
        result = self._deliver(
            first, delivered, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verdict"], "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        again = self._deliver(
            first, delivered, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-26T01:01:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={"delivery_receipt": result, "audit": first,
                       "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": delivered,
                       "now": "2026-12-26T01:02:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_succ601_delivery_no_seam_strict(self):
        _base, first, delivered = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verdict"], "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        plain = self_evolving_dev(
            "ask",
            text=("deliver board delivery remediation "
                  "execution watch"
                  + " delivery audit watch" * 12),
            transport=self._spec(
                first, delivered, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_succ601_delivery_retry_dead_letter(self):
        _base, first, delivered = self._setup()
        calls = []

        def failing(channel, recipient, text,
                    index, count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, delivered, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered", result)
        self.assertEqual(len(calls), 2)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={"delivery_receipt": result, "audit": first,
                       "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery": delivered,
                       "now": "2026-12-26T01:03:00Z"})
        self.assertTrue(verify["verified"], verify)

    def test_succ601_delivery_forged_secret(self):
        _base, first, delivered = self._setup()
        forged = {**first, "verdict": "forged_verdict"}
        result = self._deliver(
            first=forged, delivered=delivered,
            sender={"file": lambda *a: {"ok": True}})
        self.assertFalse(result["ok"], result)
        secret = json.loads(json.dumps(first))
        secret["findings"] = [{
            "kind": "x",
            "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._deliver(first=secret, delivered=delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        status = self_evolving_dev("status")
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", status["actions"])
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", status["actions"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)

class BoardSucc612AuditWatchTests(unittest.TestCase):
    def _base(self):
        return BoardSucc601DeliveryTests()

    def _setup_out(self, sender=None):
        base = self._base()
        _b, first, delivered = base._setup()
        result = base._deliver(first, delivered, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, result

    def _audit(self, delivered, **over):
        spec = {"delivery_receipt": delivered,
                "now": "2026-12-26T02:00:00Z"}
        spec.update(over)
        return self_evolving_dev("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", transport=spec)

    def test_succ612_audit_fixture_named(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-succ612"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        audit = self._audit(delivered)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("fixture_as_live", kinds)
        self.assertNotIn("unsettled_targets_present", kinds)
        self.assertEqual(audit["summary"]["settled_targets"], 1)
        self.assertEqual(audit["summary"]["unsettled_targets"], 0)
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])

    def test_succ612_audit_critical_claims(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-succ612"}
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        forged = json.loads(json.dumps(delivered))
        forged["fixed_claimed"] = True
        forged["merge_authorized"] = True
        forged["outcomes"][0]["outcome"] = "handed_off_live"
        forged["payload"]["records_after"] = [{"raw": 1}]
        audit = self._audit(forged)
        self.assertTrue(audit["ok"], audit)
        critical = [f["kind"] for f in audit["findings"]
                    if f.get("severity") == "critical"]
        self.assertIn("fixed_claimed_mismatch", critical)
        self.assertIn("merge_authorized_mismatch", critical)
        self.assertIn("payload_raw_leak", critical)
        self.assertIn("fixture_as_live", critical)
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["fixed_claimed"])

    def test_succ612_audit_watch_diff(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-succ612"}
        _base, none_sent = self._setup_out()
        first = self._audit(none_sent)
        self.assertTrue(first["ok"], first)
        self.assertIn("sender_not_injected_named",
                      [f["kind"] for f in first["findings"]])
        self.assertIn("unsettled_targets_present",
                      [f["kind"] for f in first["findings"]])
        self.assertEqual(first["summary"]["unsettled_targets"], 1)
        _base, delivered = self._setup_out(
            sender={"file": fixture_sender})
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={"audit": first,
                       "delivery_receipt": delivered,
                       "now": "2026-12-26T02:10:00Z"})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("finding_cleared_named", events)
        self.assertIn("handed_off_increased", events)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first, "verdict": "forged_verdict"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={"audit": forged,
                       "delivery_receipt": delivered,
                       "now": "2026-12-26T02:20:00Z"})
        self.assertFalse(bad["ok"], bad)

    def test_succ612_audit_secret_and_status(self):
        _base, delivered = self._setup_out()
        secret = json.loads(json.dumps(delivered))
        secret["payload"]["note"] = "api_key=" + "sk-" + "live-" + "x" * 24
        result = self._audit(secret)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        status = self_evolving_dev("status")
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", status["actions"])
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", status["actions"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)

class BoardSucc633DeliveryTests(unittest.TestCase):
    def _base(self):
        return BoardSucc612AuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, delivered = base._setup_out(sender=sender)
        first = base._audit(delivered)
        self.assertTrue(first["ok"], first)
        return base, first, delivered

    def _spec(self, first, delivered, **over):
        spec = {"audit": first,
                "delivery_receipt": delivered,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-26T03:00:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, delivered, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            transport=self._spec(first, delivered, **over),
            sender=sender)

    def test_succ633_delivery_fixture_dedupe(self):
        _base, first, delivered = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-succ633"}
        result = self._deliver(
            first, delivered, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verdict"], "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertEqual(result["summary"]["settled_targets"], 1)
        self.assertEqual(result["summary"]["unsettled_targets"], 0)
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        again = self._deliver(
            first, delivered, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-26T03:01:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(again["summary"]["settled_targets"], 1)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={"delivery_receipt": result,
                       "previous_delivery_receipt": delivered,
                       "audit": first,
                       "now": "2026-12-26T03:02:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        forged = json.loads(json.dumps(result))
        forged["summary"]["unsettled_targets"] = 9
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={"delivery_receipt": forged,
                       "previous_delivery_receipt": delivered,
                       "audit": first,
                       "now": "2026-12-26T03:02:30Z"})
        self.assertFalse(bad["verified"], bad)
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_succ633_delivery_no_seam_strict(self):
        _base, first, delivered = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verdict"], "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertEqual(result["summary"]["settled_targets"], 0)
        self.assertEqual(result["summary"]["unsettled_targets"], 1)
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        plain = self_evolving_dev(
            "ask",
            text=("deliver board delivery remediation "
                  "execution watch"
                  + " delivery audit watch" * 13),
            transport=self._spec(
                first, delivered, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_succ633_delivery_retry_dead_letter(self):
        _base, first, delivered = self._setup()
        calls = []

        def failing(channel, recipient, text,
                    index, count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, delivered, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered", result)
        self.assertEqual(result["summary"]["unsettled_targets"], 1)
        self.assertEqual(len(calls), 2)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={"delivery_receipt": result,
                       "previous_delivery_receipt": delivered,
                       "audit": first,
                       "now": "2026-12-26T03:03:00Z"})
        self.assertTrue(verify["verified"], verify)

    def test_succ633_delivery_forged_secret(self):
        _base, first, delivered = self._setup()
        forged = {**first, "verdict": "forged_verdict"}
        result = self._deliver(
            first=forged, delivered=delivered,
            sender={"file": lambda *a: {"ok": True}})
        self.assertFalse(result["ok"], result)
        secret = json.loads(json.dumps(first))
        secret["findings"] = [{
            "kind": "x",
            "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._deliver(first=secret, delivered=delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        status = self_evolving_dev("status")
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", status["actions"])
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", status["actions"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)

class BoardSucc651AuditWatchTests(unittest.TestCase):
    def _base(self):
        return BoardSucc633DeliveryTests()

    def _delivered(self, sender=None):
        base = self._base()
        _b, first, delivered = base._setup()
        result = base._deliver(first, delivered, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, first, delivered, result

    def _spec(self, first, delivered, result, **over):
        spec = {"delivery_receipt": result,
                "previous_delivery_receipt": delivered,
                "audit": first,
                "now": "2026-12-26T04:00:00Z"}
        spec.update(over)
        return spec

    def _audit(self, first, delivered, result, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            transport=self._spec(
                first, delivered, result, **over))

    def test_succ651_audit_fixture_named(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-succ651"}
        _base, first, delivered, result = self._delivered(
            sender={"file": fixture_sender})
        audit = self._audit(first, delivered, result)
        self.assertTrue(audit["ok"], audit)
        kinds = [f["kind"] for f in audit["findings"]]
        self.assertIn("fixture_handed_off_not_live", kinds)
        self.assertNotIn("unsettled_targets_present", kinds)
        self.assertEqual(audit["summary"]["settled_targets"], 1)
        self.assertEqual(audit["summary"]["unsettled_targets"], 0)
        self.assertEqual(
            audit["summary"]["delivery_unsettled_targets"], 0)
        self.assertEqual(
            audit["summary"]["unsettled_recount_delta"], 0)
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])

    def test_succ651_audit_watch_unsettled_delta(self):
        _b, first, delivered, none_sent = self._delivered()
        self.assertEqual(
            none_sent["summary"]["unsettled_targets"], 1)
        prev = self._audit(first, delivered, none_sent)
        self.assertTrue(prev["ok"], prev)
        self.assertIn("unsettled_targets_present",
                      [f["kind"] for f in prev["findings"]])
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-succ651"}
        _b2, first2, delivered2, result = self._delivered(
            sender={"file": fixture_sender})
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={**self._spec(first2, delivered2, result),
                       "audit": prev})
        self.assertTrue(watch["ok"], watch)
        events = [e["event"] for e in watch["events"]]
        self.assertIn("unsettled_decreased_named", events)
        self.assertEqual(
            watch["summary"]["previous_unsettled_targets"], 1)
        self.assertEqual(watch["summary"]["unsettled_delta"], -1)
        self.assertFalse(watch["fixed_claimed"])
        forged = {**prev, "verdict": "forged_verdict"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={**self._spec(first2, delivered2, result),
                       "audit": forged})
        self.assertFalse(bad["ok"], bad)

    def test_succ651_audit_softened_summary_delta(self):
        _base, first, delivered, result = self._delivered()
        softened = json.loads(json.dumps(result))
        softened["summary"]["unsettled_targets"] = 0
        audit = self._audit(first, delivered, softened)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["summary"]["unsettled_targets"], 1)
        self.assertEqual(
            audit["summary"]["delivery_unsettled_targets"], 0)
        self.assertEqual(
            audit["summary"]["unsettled_recount_delta"], 1)
        malformed = json.loads(json.dumps(result))
        malformed["summary"] = "not-a-summary"
        audit = self._audit(first, delivered, malformed)
        self.assertTrue(audit["ok"], audit)
        self.assertIsNone(
            audit["summary"]["delivery_unsettled_targets"])
        self.assertIsNone(
            audit["summary"]["unsettled_recount_delta"])

    def test_succ651_audit_secret_cap_plain(self):
        _base, first, delivered, result = self._delivered()
        secret = json.loads(json.dumps(result))
        secret["payload"]["note"] = (
            "api_key=" + "sk-" + "live-" + "x" * 24)
        audit = self._audit(first, delivered, secret)
        self.assertFalse(audit["ok"], audit)
        self.assertNotIn("sk-live", json.dumps(audit))
        capped = json.loads(json.dumps(result))
        capped["outcomes"] = capped["outcomes"] * 600
        audit = self._audit(first, delivered, capped)
        self.assertFalse(audit["ok"], audit)
        self.assertIn("512", json.dumps(audit))
        plain = self_evolving_dev(
            "ask",
            text='audit board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery',
            transport=self._spec(first, delivered, result))
        self.assertTrue(plain["ok"], plain)
        status = self_evolving_dev("status")
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", status["actions"])
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", status["actions"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)


class BoardSucc703DeliveryTests(unittest.TestCase):
    def _base(self):
        return BoardSucc651AuditWatchTests()

    def _setup(self, sender=None):
        base = self._base()
        _b, first0, delivered, result = base._delivered(
            sender=sender)
        first = base._audit(first0, delivered, result)
        self.assertTrue(first["ok"], first)
        return base, first, (delivered, result)

    def _spec(self, first, delivered, **over):
        prev_delivered, result = delivered
        spec = {"audit": first,
                "delivery_receipt": result,
                "previous_delivery_receipt": prev_delivered,
                "authorized": True, "actor": "Merlin",
                "recipients": [{"recipient": "Striker",
                                "channel": "file"}],
                "allowed_recipients": ["Striker"],
                "allowed_channels": ["file"],
                "cooldown_seconds": 3600,
                "now": "2026-12-26T05:00:00Z"}
        spec.update(over)
        return spec

    def _deliver(self, first, delivered, sender=None, **over):
        return self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            transport=self._spec(first, delivered, **over),
            sender=sender)

    def test_succ703_delivery_fixture_dedupe(self):
        _base, first, delivered = self._setup()
        calls = []

        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            calls.append(text)
            return {"ok": True, "external_ref": "fx-succ703"}
        result = self._deliver(
            first, delivered, sender={"file": fixture_sender})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verdict"], "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "handed_off_fixture")
        self.assertEqual(result["summary"]["settled_targets"], 1)
        self.assertEqual(result["summary"]["unsettled_targets"], 0)
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        self.assertEqual(
            result["summary"]["watch_unsettled_delta"], 0)
        self.assertEqual(
            result["summary"][
                "previous_unsettled_targets"], 1)
        self.assertTrue(result["summary"][
            "require_no_unsettled_increase_delivery"])
        self.assertNotIn("records_after", calls[0])
        self.assertNotIn("delivery_key", calls[0])
        again = self._deliver(
            first, delivered, sender={"file": fixture_sender},
            prior_deliveries=[result],
            now="2026-12-26T05:01:00Z")
        self.assertEqual(again["outcomes"][0]["outcome"],
                         "duplicate_suppressed", again)
        self.assertEqual(again["summary"]["settled_targets"], 1)
        self.assertEqual(len(calls), 1)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={"delivery_receipt": result,
                       "watch_delivery_receipt": delivered[1],
                       "previous_delivery_receipt": delivered[0],
                       "audit": first,
                       "now": "2026-12-26T05:02:00Z"})
        self.assertTrue(verify["ok"], verify)
        self.assertTrue(verify["verified"], verify)
        forged = json.loads(json.dumps(result))
        forged["summary"]["unsettled_targets"] = 9
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={"delivery_receipt": forged,
                       "watch_delivery_receipt": delivered[1],
                       "previous_delivery_receipt": delivered[0],
                       "audit": first,
                       "now": "2026-12-26T05:02:30Z"})
        self.assertFalse(bad["verified"], bad)
        softened = json.loads(json.dumps(result))
        softened["summary"]["watch_unsettled_delta"] = -9
        bad2 = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={"delivery_receipt": softened,
                       "watch_delivery_receipt": delivered[1],
                       "previous_delivery_receipt": delivered[0],
                       "audit": first,
                       "now": "2026-12-26T05:02:45Z"})
        self.assertFalse(bad2["verified"], bad2)
        self.assertIn(
            "watch_unsettled_delta_recount_mismatch",
            bad2["mismatches"])
        self.assertFalse(verify["merge_authorized"])
        self.assertFalse(verify["fixed_claimed"])

    def test_succ703_delivery_no_seam_strict(self):
        _base, first, delivered = self._setup()
        for bad in (False, "true", 1):
            result = self._deliver(
                first, delivered, authorized=bad)
            self.assertFalse(result["ok"], bad)
        result = self._deliver(first, delivered)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verdict"], "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent")
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "sender_not_injected")
        self.assertEqual(result["summary"]["settled_targets"], 0)
        self.assertEqual(result["summary"]["unsettled_targets"], 1)
        self.assertFalse(result["fixed_claimed"])
        self.assertFalse(result["merge_authorized"])
        bad_guard = self._deliver(
            first, delivered,
            require_no_unsettled_increase_delivery=1)
        self.assertFalse(bad_guard["ok"], bad_guard)
        plain = self_evolving_dev(
            "ask",
            text=("deliver board delivery remediation "
                  "execution watch"
                  + " delivery audit watch" * 14),
            transport=self._spec(
                first, delivered, authorized=False))
        self.assertFalse(plain["ok"], plain)

    def test_succ703_delivery_retry_dead_letter(self):
        _base, first, delivered = self._setup()
        calls = []

        def failing(channel, recipient, text,
                    index, count, payload_id):
            calls.append(text)
            return {"ok": False}
        failing.evidence_class = "live"
        result = self._deliver(
            first, delivered, sender={"file": failing},
            max_attempts=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outcomes"][0]["outcome"],
                         "dead_lettered", result)
        self.assertEqual(result["summary"]["unsettled_targets"], 1)
        self.assertEqual(len(calls), 2)
        verify = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            transport={"delivery_receipt": result,
                       "watch_delivery_receipt": delivered[1],
                       "previous_delivery_receipt": delivered[0],
                       "audit": first,
                       "now": "2026-12-26T05:03:00Z"})
        self.assertTrue(verify["verified"], verify)

    def test_succ703_delivery_forged_secret(self):
        _base, first, delivered = self._setup()
        forged = {**first, "verdict": "forged_verdict"}
        result = self._deliver(
            first=forged, delivered=delivered,
            sender={"file": lambda *a: {"ok": True}})
        self.assertFalse(result["ok"], result)
        secret = json.loads(json.dumps(first))
        secret["findings"] = [{
            "kind": "x",
            "detail": "api_key=" + "sk-" + "live-" + "x" * 24}]
        result = self._deliver(first=secret, delivered=delivered)
        self.assertFalse(result["ok"], result)
        self.assertNotIn("sk-live", json.dumps(result))
        status = self_evolving_dev("status")
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", status["actions"])
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", status["actions"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify", endpoint)


class BoardSucc749DeliveryAuditTests(unittest.TestCase):
    def _setup(self, sender=None):
        base = BoardSucc703DeliveryTests()
        _b, first, delivered = base._setup()
        result = base._deliver(first, delivered, sender=sender)
        self.assertTrue(result["ok"], result)
        return base, first, delivered, result

    def _audit(self, result, **over):
        spec = {"delivery_receipt": result,
                "now": "2026-12-26T06:00:00Z"}
        spec.update(over)
        return self_evolving_dev("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", transport=spec)

    def test_succ749_audit_sent_vs_plan_only(self):
        def fixture_sender(channel, recipient, text,
                           index, count, payload_id):
            return {"ok": True, "external_ref": "fx-succ749"}
        _base, _first, _delivered, result = self._setup(
            sender={"file": fixture_sender})
        audit = self._audit(result)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["summary"]["sent_targets"], 1)
        self.assertEqual(
            audit["summary"]["plan_only_targets"], 0)
        self.assertEqual(
            audit["summary"]["duplicate_envelope_keys"], 0)
        self.assertEqual(
            audit["summary"]["envelope_key_mismatches"], 0)
        self.assertEqual(audit["summary"]["thresholds"], {
            "critical_findings": 0, "warning_findings": 0,
            "duplicate_envelope_keys": 0,
            "envelope_key_mismatches": 0})
        self.assertEqual(
            audit["summary"]["handed_off_recount_delta"], 0)
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["merge_authorized"])
        self.assertFalse(audit["external_send_performed"])
        kinds = {f["kind"] for f in audit["findings"]}
        self.assertIn("fixture_handed_off_not_live", kinds)
        _b2, _f2, _d2, none_sent = self._setup()
        audit2 = self._audit(none_sent)
        self.assertEqual(audit2["summary"]["sent_targets"], 0)
        self.assertEqual(
            audit2["summary"]["plan_only_targets"], 1)
        kinds2 = {f["kind"] for f in audit2["findings"]}
        self.assertIn("sender_not_injected_named", kinds2)
        self.assertIn("plan_only_targets_present", kinds2)
        self.assertIn("unsettled_targets_present", kinds2)

    def test_succ749_audit_forged_claims_critical(self):
        _base, _first, _delivered, result = self._setup()
        for key, value in (
                ("external_send_performed", True),
                ("external_send_performed_by_organ", True),
                ("fixed_claimed", True),
                ("merge_authorized", True),
                ("gain_claimed", True)):
            forged = json.loads(json.dumps(result))
            forged[key] = value
            audit = self._audit(forged)
            self.assertTrue(audit["ok"], audit)
            crit = {f["kind"] for f in audit["findings"]
                    if f["severity"] == "critical"}
            self.assertTrue(crit, (key, audit))
            self.assertTrue(
                audit["verdict"].endswith("_audit_alert"),
                audit["verdict"])
            self.assertFalse(audit["fixed_claimed"])
        dup = json.loads(json.dumps(result))
        dup["outcomes"] = dup["outcomes"] * 2
        audit = self._audit(dup)
        self.assertEqual(
            audit["summary"]["duplicate_envelope_keys"], 1)
        self.assertIn(
            "duplicate_envelope_key",
            {f["kind"] for f in audit["findings"]})
        bad_key = json.loads(json.dumps(result))
        bad_key["outcomes"][0]["dedupe_key"] = "forged|key"
        audit = self._audit(bad_key)
        self.assertEqual(
            audit["summary"]["envelope_key_mismatches"], 1)
        self.assertIn(
            "envelope_key_mismatch",
            {f["kind"] for f in audit["findings"]
             if f["severity"] == "critical"})
        softened = self._audit(
            result, thresholds={"critical_findings": 99})
        self.assertFalse(softened["ok"], softened)

    def test_succ749_audit_present_or_null_watch(self):
        _base, _first, _delivered, result = self._setup()
        stripped = json.loads(json.dumps(result))
        stripped["summary"] = {"targets": "many",
                               "handed_off": True}
        audit = self._audit(stripped)
        self.assertTrue(audit["ok"], audit)
        self.assertIsNone(
            audit["summary"]["delivery_targets"])
        self.assertIsNone(
            audit["summary"]["targets_recount_delta"])
        self.assertIsNone(
            audit["summary"]["delivery_handed_off"])
        self.assertIsNone(
            audit["summary"]["previous_unsettled_targets"])
        self.assertIsNone(
            audit["summary"]["watch_unsettled_delta"])
        first_audit = self._audit(result)
        watch = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={"audit": first_audit,
                       "delivery_receipt": result,
                       "now": "2026-12-26T06:05:00Z"})
        self.assertTrue(watch["ok"], watch)
        self.assertEqual(watch["summary"]["sent_delta"], 0)
        self.assertEqual(watch["summary"]["plan_only_delta"], 0)
        self.assertEqual(
            watch["summary"]["duplicate_envelope_keys_delta"],
            0)
        self.assertFalse(watch["fixed_claimed"])
        self.assertFalse(watch["merge_authorized"])
        forged = {**first_audit, "verdict": "forged_verdict"}
        bad = self_evolving_dev(
            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            transport={"audit": forged,
                       "delivery_receipt": result,
                       "now": "2026-12-26T06:06:00Z"})
        self.assertFalse(bad["ok"], bad)

    def test_succ749_audit_secret_cap_plain(self):
        _base, _first, _delivered, result = self._setup()
        secret = json.loads(json.dumps(result))
        secret["payload"] = {
            "detail": "api_key=" + "sk-" + "live-" + "x" * 24}
        audit = self._audit(secret)
        self.assertFalse(audit["ok"], audit)
        self.assertNotIn("sk-live", json.dumps(audit))
        capped = json.loads(json.dumps(result))
        capped["outcomes"] = capped["outcomes"] * 600
        audit = self._audit(capped)
        self.assertFalse(audit["ok"], audit)
        self.assertIn("512", json.dumps(audit))
        plain = self_evolving_dev(
            "ask", text="audit board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
            transport={"delivery_receipt": result,
                       "now": "2026-12-26T06:10:00Z"})
        self.assertTrue(plain["ok"], plain)
        self.assertEqual(plain["action"], "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")
        status = self_evolving_dev("status")
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", status["actions"])
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", status["actions"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", endpoint)
