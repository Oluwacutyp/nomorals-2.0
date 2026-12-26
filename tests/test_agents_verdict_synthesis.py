import unittest
from nomorals.agents.verdict_synthesis import synthesize_verdicts as synth
from nomorals.agents.merge_packet import evaluate_merge_packet

def b(seat, choice, **kw):
    d = {"seat": seat, "choice": choice, "evidence": ["head abc123"]}
    d.update(kw); return d

class TestSynth(unittest.TestCase):
    def test_decided_with_dissent_named(self):
        r = synth([b("seam", "clear"), b("surface", "clear"),
                   b("breaker", "broken")], subject="PR1", author_seat="author")
        self.assertEqual(r["verdict"], "decided"); self.assertEqual(r["winner"], "clear")
        self.assertEqual([d["seat"] for d in r["dissent"]], ["breaker"])
        self.assertFalse(r["unanimous"]); self.assertGreater(r["what_would_flip"], 0)
    def test_unanimous(self):
        r = synth([b("seam", "clear"), b("breaker", "clear")], subject="PR1")
        self.assertTrue(r["unanimous"]); self.assertEqual(r["dissent"], [])
    def test_author_excluded_named(self):
        r = synth([b("author", "clear"), b("seam", "broken"),
                   b("breaker", "broken")], subject="PR1", author_seat="author")
        self.assertEqual(r["winner"], "broken")
        self.assertEqual(r["excluded"][0]["excluded_reason"], "author_seat")
        self.assertEqual(r["denominator"], {"ballots": 3, "decisive": 2, "excluded": 1})
    def test_abstain_never_counts_quorum(self):
        r = synth([b("seam", "clear"), b("breaker", None),
                   b("surface", "unknown")], subject="PR1")
        self.assertEqual(r["verdict"], "insufficient_evidence"); self.assertTrue(r["escalate"])
    def test_empty_is_insufficient_not_success(self):
        r = synth([], subject="PR1")
        self.assertEqual(r["verdict"], "insufficient_evidence"); self.assertIsNone(r["winner"])
    def test_tie_no_decision_never_first(self):
        r = synth([b("seam", "clear"), b("breaker", "broken")], subject="PR1")
        self.assertEqual(r["verdict"], "no_decision"); self.assertIsNone(r["winner"])
        self.assertEqual(len(r["dissent"]), 2)
    def test_duplicate_seat_refused(self):
        r = synth([b("seam", "clear"), b("seam", "clear")], subject="PR1")
        self.assertEqual(r["verdict"], "bad_input"); self.assertIn("duplicate", r["reason"])
    def test_garbage_named(self):
        for ballots, kw in [("x", {}), ([{"seat": 1, "choice": "c"}], {}),
                            ([b("s", "c", confidence=2)], {}),
                            ([b("s", "c", trials=3)], {}),
                            ([b("s", "c", trials=2, successes=5)], {}),
                            ([b("s", "c")], {"quorum": 0}),
                            ([b("s", "c")], {"tie_margin": float("nan")})]:
            r = synth(ballots, subject="PR1", **kw)
            self.assertEqual(r["verdict"], "bad_input", (ballots, kw))
        self.assertEqual(synth([b("s", "c")], subject="")["verdict"], "bad_input")
    def test_confidence_cannot_dominate_reliability(self):
        # loud unobserved seat vs proven seat: proven wins despite conf 1.0
        r = synth([b("loud", "clear", confidence=1.0),
                   b("proven", "broken", confidence=0.0, trials=96, successes=95),
                   b("third", "broken", confidence=0.0)], subject="PR1")
        self.assertEqual(r["winner"], "broken")
    def test_reliability_shrunk_one_of_one(self):
        r = synth([b("new", "clear", trials=1, successes=1),
                   b("old", "broken", trials=100, successes=95),
                   b("third", "broken")], subject="PR1")
        self.assertEqual(r["winner"], "broken")
        self.assertLess(r["shares"]["clear"], r["shares"]["broken"])
    def test_unevidenced_half_and_named(self):
        r = synth([{"seat": "seam", "choice": "clear"},
                   b("breaker", "broken"), b("surface", "broken")], subject="PR1")
        self.assertEqual(r["unevidenced_seats"], ["seam"]); self.assertEqual(r["winner"], "broken")
    def test_quorum_configurable(self):
        r = synth([b("seam", "clear")], subject="PR1", quorum=1)
        self.assertEqual(r["verdict"], "decided")

class TestWiringMergePacket(unittest.TestCase):
    HEAD = "a" * 40
    def packet(self, verdicts):
        return {"repo": "Oluwacutyp/nomorals-2.0", "pr": 536,
                "author": "striker", "base_sha": "b" * 40,
                "head_sha": self.HEAD, "current_head_sha": self.HEAD,
                "files": ["nomorals/agents/verdict_synthesis.py"],
                "test_command": "python3 -m unittest tests.test_agents_verdict_synthesis",
                "tests_passed": 16, "tests_total": 16, "gate": True,
                "seed_fault_red": True, "ci_state": "queued",
                "claimed_level": "sandboxed",
                "live_proof_script": "seed split verdicts, expect no_decision",
                "residuals": [], "verdicts": verdicts}
    def v(self, seat, reviewer, grade, head=None):
        return {"seat": seat, "reviewer": reviewer, "grade": grade,
                "head_sha": head or self.HEAD}
    def test_packet_door_synthesizes_clear_seats(self):
        r = evaluate_merge_packet(self.packet([
            self.v("seam", "Merlin", "clear"),
            self.v("surface", "Vrede", "clear")]))
        self.assertTrue(r["eligible"], r)
        self.assertEqual(r["synthesis"]["verdict"], "decided")
        self.assertEqual(r["synthesis"]["winner"], "clear")
        self.assertTrue(r["synthesis"]["unanimous"])
    def test_packet_door_split_is_no_decision_and_blocked(self):
        r = evaluate_merge_packet(self.packet([
            self.v("seam", "Merlin", "clear"),
            self.v("surface", "Vrede", "request_changes")]))
        self.assertFalse(r["eligible"])
        self.assertEqual(r["synthesis"]["verdict"], "no_decision")
        self.assertIsNone(r["synthesis"]["winner"])
    def test_packet_door_self_and_stale_never_enter_ballot_box(self):
        r = evaluate_merge_packet(self.packet([
            self.v("seam", "striker", "clear"),
            self.v("surface", "Vrede", "clear", head="d" * 40)]))
        self.assertIn("self_verdict:seam", r["blockers"])
        self.assertIn("stale_verdict:surface", r["blockers"])
        self.assertEqual(r["synthesis"]["verdict"], "insufficient_evidence")
        self.assertEqual(r["synthesis"]["denominator"]["decisive"], 0)
    def test_breaker_caps_and_secret_no_echo(self):
        secret = "ghp_" + "A" * 30
        r = synth([b("seam", "clear", evidence=[secret]),
                   b("breaker", "clear")], subject="PR1")
        self.assertEqual(r["verdict"], "bad_input")
        self.assertNotIn(secret, repr(r))
        many = [b(f"s{i}", "clear") for i in range(65)]
        self.assertEqual(synth(many, subject="PR1")["verdict"], "bad_input")
        r = synth([b("seam", "clear", evidence=["x" * 501]),
                   b("breaker", "clear")], subject="PR1")
        self.assertEqual(r["verdict"], "bad_input")

if __name__ == "__main__":
    unittest.main()
