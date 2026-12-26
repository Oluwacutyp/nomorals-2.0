import copy
import unittest

from nomorals.agents.merge_packet import (
    derive_verified_facts, evaluate_merge_packet, summarize_packets)

HEAD = "a" * 40
BASE = "b" * 40
MERGE = "c" * 40
OTHER = "d" * 40


def packet(**over):
    p = {
        "repo": "Oluwacutyp/nomorals-2.0",
        "pr": 900,
        "author": "striker",
        "base_sha": BASE,
        "head_sha": HEAD,
        "current_head_sha": HEAD,
        "files": ["nomorals/agents/merge_packet.py", "tests/test_merge_packet.py"],
        "test_command": "python3 -m unittest tests.test_merge_packet",
        "tests_passed": 40,
        "tests_total": 40,
        "gate": True,
        "seed_fault_red": True,
        "ci_state": "queued",
        "claimed_level": "sandboxed",
        "live_proof_script": "seed stale verdict, expect blocked named",
        "residuals": ["repo door wiring owed"],
        "verdicts": [
            {"seat": "seam", "reviewer": "Merlin", "grade": "clear", "head_sha": HEAD},
            {"seat": "surface", "reviewer": "Vrede", "grade": "clear_with_followups",
             "head_sha": HEAD, "followups": ["wire board door"]},
        ],
    }
    p.update(over)
    return p


class EligibleTests(unittest.TestCase):
    def test_advisory_queued_ci_eligible_with_warning(self):
        r = evaluate_merge_packet(packet())
        self.assertTrue(r["eligible"], r)
        self.assertIn("ci_advisory_non_green", r["warnings"])
        self.assertEqual(r["max_level"], "sandboxed")
        self.assertEqual(r["counts"], {"files": 2, "verdicts_judged": 2, "seats_required": 2, "verified_fields": 0})

    def test_strict_queued_ci_blocked(self):
        r = evaluate_merge_packet(packet(), policy="strict")
        self.assertIn("ci_not_green", r["blockers"])

    def test_strict_green_exact_head_eligible_ci_green(self):
        pkt = packet(ci_state="green", ci_head_sha=HEAD, claimed_level="ci_green")
        r = evaluate_merge_packet(pkt, policy="strict")
        self.assertEqual(r["max_level"], "sandboxed")  # asserted green caps
        self.assertIn("claimed_level_exceeds_evidence", r["blockers"])
        r = evaluate_merge_packet(pkt, policy="strict",
                                  verified={"ci_state": "green", "ci_head_sha": HEAD})
        self.assertTrue(r["eligible"], r)
        self.assertEqual(r["max_level"], "ci_green")

    def test_deterministic(self):
        self.assertEqual(evaluate_merge_packet(packet()), evaluate_merge_packet(packet()))

    def test_residuals_named_not_blocking(self):
        r = evaluate_merge_packet(packet())
        self.assertIn("residuals_present", r["warnings"])
        self.assertTrue(r["eligible"])


class BlockerTests(unittest.TestCase):
    def blockers(self, p, **kw):
        return evaluate_merge_packet(p, **kw)["blockers"]

    def test_head_moved(self):
        self.assertIn("head_moved", self.blockers(packet(current_head_sha=OTHER)))

    def test_missing_current_head(self):
        p = packet(); del p["current_head_sha"]
        self.assertIn("missing_current_head", self.blockers(p))

    def test_stale_verdict_seed(self):
        p = packet(); p["verdicts"][0]["head_sha"] = OTHER
        self.assertIn("stale_verdict:seam", self.blockers(p))

    def test_no_verdicts_never_eligible(self):
        r = evaluate_merge_packet(packet(verdicts=[]))
        self.assertFalse(r["eligible"])
        self.assertIn("no_verdicts", r["blockers"])
        self.assertIn("missing_verdict:seam", r["blockers"])
        self.assertIn("missing_verdict:surface", r["blockers"])

    def test_missing_one_seat(self):
        p = packet(); p["verdicts"] = p["verdicts"][:1]
        self.assertIn("missing_verdict:surface", self.blockers(p))

    def test_self_verdict(self):
        p = packet(); p["verdicts"][0]["reviewer"] = "striker"
        self.assertIn("self_verdict:seam", self.blockers(p))

    def test_seats_not_distinct(self):
        p = packet(); p["verdicts"][1]["reviewer"] = "Merlin"
        self.assertIn("seats_not_distinct", self.blockers(p))

    def test_duplicate_seat_ambiguous(self):
        p = packet(); p["verdicts"].append(dict(p["verdicts"][0]))
        self.assertIn("duplicate_seat_verdict:seam", self.blockers(p))

    def test_request_changes_blocks(self):
        p = packet(); p["verdicts"][1]["grade"] = "request_changes"
        self.assertIn("changes_requested:surface", self.blockers(p))

    def test_followups_unnamed(self):
        p = packet(); p["verdicts"][1]["followups"] = []
        self.assertIn("followups_unnamed:surface", self.blockers(p))

    def test_no_local_proof(self):
        self.assertIn("no_local_proof", self.blockers(packet(tests_passed=0, tests_total=0)))

    def test_local_proof_red(self):
        self.assertIn("local_proof_red", self.blockers(packet(tests_passed=39)))

    def test_seed_fault_unproven_for_gate(self):
        self.assertIn("seed_fault_unproven", self.blockers(packet(seed_fault_red=False)))

    def test_non_gate_seed_optional(self):
        r = evaluate_merge_packet(packet(gate=False, seed_fault_red=False))
        self.assertTrue(r["eligible"], r)

    def test_ci_unknown_blocks_both_policies(self):
        for policy in ("advisory", "strict"):
            self.assertIn("ci_unknown", self.blockers(packet(ci_state="unknown"), policy=policy))

    def test_ci_green_unbound(self):
        self.assertIn("ci_head_unbound", self.blockers(packet(ci_state="green")))

    def test_stale_ci_green_other_head(self):
        self.assertIn("stale_ci", self.blockers(packet(ci_state="green", ci_head_sha=OTHER)))

    def test_advisory_without_local_proof(self):
        b = self.blockers(packet(tests_passed=0, tests_total=0))
        self.assertIn("ci_advisory_without_local_proof", b)

    def test_claimed_ci_green_under_queued_advisory(self):
        self.assertIn("claimed_level_exceeds_evidence",
                      self.blockers(packet(claimed_level="ci_green")))

    def test_claimed_merged_without_merge_sha(self):
        self.assertIn("claimed_level_exceeds_evidence",
                      self.blockers(packet(claimed_level="merged")))

    def test_claimed_live_without_evidence(self):
        self.assertIn("claimed_level_exceeds_evidence",
                      self.blockers(packet(claimed_level="live_proven", merge_sha=MERGE)))

    def test_live_proven_with_merge_and_evidence(self):
        # Asserted merge+evidence alone caps at sandboxed (regression:
        # self-reported honesty); caller-verified facts raise the pin.
        pkt = packet(claimed_level="live_proven", merge_sha=MERGE,
                     live_evidence="Stephanie seeded stale verdict, blocked named")
        r = evaluate_merge_packet(pkt)
        self.assertEqual(r["max_level"], "sandboxed")
        self.assertIn("claimed_level_exceeds_evidence", r["blockers"])
        r = evaluate_merge_packet(pkt, verified={"merge_sha": MERGE, "live_proven": True})
        self.assertEqual(r["max_level"], "live_proven")
        self.assertTrue(r["eligible"], r)


class BadInputTests(unittest.TestCase):
    def bad(self, p, **kw):
        r = evaluate_merge_packet(p, **kw)
        self.assertEqual(r["verdict"], "bad_input", r)
        self.assertFalse(r["eligible"])
        return r

    def test_garbage_packet(self):
        self.bad(None); self.bad("x"); self.bad({}); self.bad([])

    def test_bad_policy(self):
        self.assertEqual(self.bad(packet(), policy="yolo")["field"], "policy")

    def test_missing_fields_named(self):
        for field in ("repo", "author", "test_command", "live_proof_script"):
            p = packet(); del p[field]
            self.assertEqual(self.bad(p)["field"], field)

    def test_bad_pr(self):
        self.bad(packet(pr=0)); self.bad(packet(pr="900")); self.bad(packet(pr=True))

    def test_bad_shas(self):
        self.bad(packet(base_sha="zz")); self.bad(packet(head_sha=""))
        self.bad(packet(current_head_sha="nope"))

    def test_bad_files(self):
        self.bad(packet(files=[])); self.bad(packet(files=["/etc/passwd"]))
        self.bad(packet(files=["../escape.py"])); self.bad(packet(files=["a.py", "a.py"]))

    def test_bad_tests(self):
        self.bad(packet(tests_passed=41)); self.bad(packet(tests_passed=-1))
        self.bad(packet(tests_total="40"))

    def test_bad_ci_and_level(self):
        self.bad(packet(ci_state="probably")); self.bad(packet(claimed_level="shipped"))

    def test_bad_verdict_shape(self):
        p = packet(); p["verdicts"][0]["seat"] = "author"; self.bad(p)
        p = packet(); p["verdicts"][0]["grade"] = "lgtm"; self.bad(p)
        p = packet(); p["verdicts"][0]["head_sha"] = "x"; self.bad(p)
        self.bad(packet(verdicts="clear"))

    def test_secret_field_refused_value_never_echoed(self):
        p = packet(); p["api_token"] = "should-not-appear"
        r = self.bad(p)
        self.assertNotIn("should-not-appear", str(r))
        p = packet(); p["verdicts"][0]["password"] = "should-not-appear"
        self.assertNotIn("should-not-appear", str(self.bad(p)))


class SummaryTests(unittest.TestCase):
    def test_empty_never_clean(self):
        r = summarize_packets([])
        self.assertEqual(r["verdict"], "no_packets")
        self.assertFalse(r["eligible"])

    def test_counts_denominator(self):
        r = summarize_packets([packet(), packet(verdicts=[]), None])
        self.assertEqual(r["counts"], {"total": 3, "eligible": 1, "blocked": 1, "bad_input": 1})
        self.assertFalse(r["eligible"])

    def test_all_eligible(self):
        self.assertTrue(summarize_packets([packet(), packet(pr=901)])["eligible"])




class BreakerRegressionTests(unittest.TestCase):
    """PR895 REQUEST_CHANGES 8099496307: every probe that was eligible."""
    def blockers(self, p, **kw):
        return evaluate_merge_packet(p, **kw)["blockers"]

    def test_case_variant_self_verdict_blocked(self):
        for reviewer in ("Striker", " STRIKER ", "@striker"):
            p = packet(); p["verdicts"][0]["reviewer"] = reviewer
            self.assertIn("self_verdict:seam", self.blockers(p), reviewer)

    def test_case_variant_seats_not_distinct(self):
        p = packet(); p["verdicts"][1]["reviewer"] = "merlin"
        self.assertIn("seats_not_distinct", self.blockers(p))

    def test_seven_char_shas_refused_everywhere(self):
        self.assertEqual(evaluate_merge_packet(packet(head_sha="abc1234"))["field"], "head_sha")
        self.assertEqual(evaluate_merge_packet(packet(base_sha="def5678"))["field"], "base_sha")
        self.assertEqual(evaluate_merge_packet(
            packet(current_head_sha="abc1234"))["field"], "current_head_sha")
        p = packet(); p["verdicts"][0]["head_sha"] = "abc1234"
        self.assertEqual(evaluate_merge_packet(p)["field"], "verdicts.head_sha")
        self.assertEqual(evaluate_merge_packet(
            packet(ci_state="green", ci_head_sha="abc1234"))["field"], "ci_head_sha")
        self.assertEqual(evaluate_merge_packet(
            packet(merge_sha="2222222"))["field"], "merge_sha")

    def test_self_reported_live_proven_trust_me_blocked(self):
        r = evaluate_merge_packet(packet(claimed_level="live_proven", merge_sha=MERGE,
                                         live_evidence="trust me"))
        self.assertFalse(r["eligible"])
        self.assertEqual(r["max_level"], "sandboxed")
        self.assertIn("asserted_evidence_unverified", r["warnings"])

    def test_verified_mismatches_block(self):
        self.assertIn("verified_base_mismatch",
                      self.blockers(packet(), verified={"base_sha": OTHER}))
        self.assertIn("verified_head_mismatch",
                      self.blockers(packet(), verified={"current_head_sha": OTHER}))
        self.assertIn("verified_author_mismatch",
                      self.blockers(packet(), verified={"author": "Mallory"}))
        self.assertIn("verified_ci_mismatch",
                      self.blockers(packet(), verified={"ci_state": "green"}))
        self.assertIn("verified_tests_mismatch",
                      self.blockers(packet(), verified={"tests_passed": 1, "tests_total": 1}))
        self.assertIn("verified_merge_mismatch",
                      self.blockers(packet(merge_sha=MERGE), verified={"merge_sha": OTHER}))

    def test_gate_omitted_and_trivial_command_blocked(self):
        p = packet(seed_fault_red=False); del p["gate"]
        self.assertIn("gate_undeclared", self.blockers(p))
        self.assertIn("trivial_test_command",
                      self.blockers(packet(test_command="true", tests_passed=1, tests_total=1)))

    def test_secret_shaped_value_refused_never_echoed(self):
        fake = "ghp_" + "A" * 36
        r = evaluate_merge_packet(packet(residuals=[fake]))
        self.assertEqual(r["verdict"], "bad_input")
        self.assertNotIn(fake, str(r))
        r = evaluate_merge_packet(packet(live_evidence="token=supersecretvalue"))
        self.assertEqual(r["verdict"], "bad_input")
        self.assertNotIn("supersecretvalue", str(r))

    def test_bad_verified_shape(self):
        self.assertEqual(evaluate_merge_packet(packet(), verified="x")["field"], "verified")
        self.assertEqual(evaluate_merge_packet(
            packet(), verified={"nope": 1})["field"], "verified.nope")
        self.assertEqual(evaluate_merge_packet(
            packet(), verified={"merge_sha": "abc1234"})["field"], "verified.merge_sha")


class DeriveVerifiedFactsTests(unittest.TestCase):
    def pr(self, **over):
        d = {"head": {"sha": HEAD}, "base": {"sha": BASE},
             "user": {"login": "striker"}, "merged": False}
        d.update(over); return d

    def test_green_only_all_completed_success_exact_head(self):
        runs = [{"head_sha": HEAD, "status": "completed", "conclusion": "success"}]
        facts = derive_verified_facts(self.pr(), runs)
        self.assertEqual(facts["ci_state"], "green")
        self.assertEqual(facts["current_head_sha"], HEAD)
        r = evaluate_merge_packet(
            packet(ci_state="green", ci_head_sha=HEAD, claimed_level="ci_green"),
            policy="strict", verified=facts)
        self.assertTrue(r["eligible"], r)
        self.assertEqual(r["max_level"], "ci_green")

    def test_queued_failing_none_and_wrong_head_runs(self):
        self.assertEqual(derive_verified_facts(self.pr(), [])["ci_state"], "none")
        self.assertEqual(derive_verified_facts(self.pr(), [
            {"head_sha": HEAD, "status": "queued", "conclusion": None}])["ci_state"], "queued")
        self.assertEqual(derive_verified_facts(self.pr(), [
            {"head_sha": HEAD, "status": "completed", "conclusion": "failure"}])["ci_state"],
            "failing")
        self.assertEqual(derive_verified_facts(self.pr(), [
            {"head_sha": OTHER, "status": "completed", "conclusion": "success"}])["field"],
            "check_runs.head_sha")

    def test_merged_and_garbage(self):
        facts = derive_verified_facts(self.pr(merged=True, merge_commit_sha=MERGE))
        self.assertEqual(facts["merge_sha"], MERGE)
        self.assertEqual(derive_verified_facts(None)["field"], "pr")
        self.assertEqual(derive_verified_facts(self.pr(head={"sha": "abc1234"}))["field"],
                         "pr.head.sha")


if __name__ == "__main__":
    unittest.main()
