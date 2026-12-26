import unittest

from nomorals.tools.agent_society import agent_society

M = [{"name": "anu", "roles": ["builder"], "heartbeat_age_s": 10},
     {"name": "vrede", "roles": ["builder", "breaker"],
      "heartbeat_age_s": 5000},
     {"name": "merlin", "roles": ["builder"], "heartbeat_age_s": 20}]


class AgentSocietyTests(unittest.TestCase):
    def test_status_distinct_from_team_os(self):
        out = agent_society()
        self.assertTrue(out["ok"])
        self.assertIn("team_os", out["distinct_from"])
        self.assertFalse(out["ack_is_fix"])

    def test_plain_word_roster(self):
        out = agent_society(query="who is on the team roster",
                            members=M)
        self.assertEqual(out["action"], "roster")
        self.assertEqual(out["count"], 3)

    def test_roster_stale_and_cage(self):
        out = agent_society(action="roster", members=M)
        self.assertEqual(out["stale"], ["vrede"])
        self.assertEqual(out["successor_needed_for"], ["vrede"])
        self.assertIn("anu", out["single_function_cages"])

    def test_roster_duplicate_refused(self):
        out = agent_society(action="roster",
                            members=[{"name": "a"}, {"name": "a"}])
        self.assertFalse(out["ok"])

    def test_claim_granted_not_completion(self):
        out = agent_society(action="claim", lane="society",
                            claimant="anu", files=["a.py"],
                            existing_claims=[])
        self.assertTrue(out["granted"])
        self.assertFalse(out["claim_is_completion"])

    def test_claim_file_overlap_conflict(self):
        out = agent_society(
            action="claim", lane="other", claimant="anu",
            files=["a.py"],
            existing_claims=[{"lane": "x", "claimant": "vrede",
                              "files": ["a.py"]}])
        self.assertFalse(out["granted"])
        self.assertEqual(out["conflicts"][0]["file_overlap"],
                         ["a.py"])

    def test_heartbeat_alive_and_stale(self):
        self.assertTrue(agent_society(
            action="heartbeat", member="anu",
            heartbeat_age_s=5)["alive"])
        stale = agent_society(action="heartbeat", member="anu",
                              heartbeat_age_s=9999)
        self.assertTrue(stale["successor_needed"])
        self.assertFalse(stale["presence_claimed"])

    def test_handover_ack_not_fix(self):
        out = agent_society(action="handover", from_member="anu",
                            to_member="merlin", lane="society",
                            state="built, tests green",
                            open_items=["packet"],
                            acknowledged=True)
        self.assertTrue(out["transferred"])
        self.assertFalse(out["ack_is_fix"])
        self.assertFalse(out["lane_fixed"])

    def test_handover_empty_state_refused(self):
        out = agent_society(action="handover", from_member="a",
                            to_member="b", lane="x", state="")
        self.assertFalse(out["ok"])

    def test_debate_dissent_preserved(self):
        out = agent_society(action="debate", topic="merge?",
                            positions=[
                                {"member": "anu", "stance": "yes",
                                 "argument": "green", "score": 3},
                                {"member": "vrede", "stance": "yes",
                                 "score": 2},
                                {"member": "merlin", "stance": "no",
                                 "argument": "seam owed",
                                 "score": 1}])
        self.assertEqual(out["leading_stance"], "yes")
        self.assertEqual(len(out["dissent_preserved"]), 1)
        self.assertFalse(out["decided"])
        self.assertEqual(out["silent_drops"], 0)

    def test_roles_rotate_breaker_no_cage(self):
        out = agent_society(action="roles", members=M,
                            current_breaker="vrede")
        self.assertEqual(out["breaker"], "merlin")
        self.assertTrue(out["breaker_rotated"])
        self.assertTrue(out["nobody_only_breaker"])
        self.assertFalse(any(a["single_function_cage"]
                             for a in out["assignments"]))

    def test_vote_quorum_and_dissenters(self):
        out = agent_society(action="vote", proposal="ship",
                            members=M, quorum=2,
                            votes=[{"member": "anu",
                                    "choice": "yes"},
                                   {"member": "vrede",
                                    "choice": "yes"},
                                   {"member": "merlin",
                                    "choice": "no"}])
        self.assertEqual(out["outcome"], "passed")
        self.assertEqual(out["dissenters"], ["merlin"])

    def test_vote_no_quorum_and_duplicate(self):
        out = agent_society(action="vote", proposal="ship",
                            quorum=3,
                            votes=[{"member": "anu",
                                    "choice": "yes"}])
        self.assertEqual(out["outcome"], "no_quorum")
        dup = agent_society(action="vote", proposal="s",
                            votes=[{"member": "a", "choice": "yes"},
                                   {"member": "a", "choice": "no"}])
        self.assertFalse(dup["ok"])

    def test_decision_log_chain_and_tamper(self):
        first = agent_society(action="decision_log", decisions=[],
                              entry={"decision": "ship",
                                     "dissent": ["merlin"]})
        self.assertTrue(first["chain_valid"])
        entry = first["entry"]
        second = agent_society(action="decision_log",
                               decisions=[entry],
                               entry={"decision": "next"})
        self.assertTrue(second["chain_valid"])
        bad = dict(entry, decision="rewritten")
        broken = agent_society(action="decision_log",
                               decisions=[bad], entry={})
        self.assertFalse(broken["chain_valid"])

    def test_escalate_ack_never_fix_fixture_not_live(self):
        out = agent_society(action="escalate", issue="red CI",
                            severity="high", owner="anu",
                            acknowledged=True,
                            proof={"kind": "fixture",
                                   "evidence_hash": "abc"})
        self.assertTrue(out["acknowledged"])
        self.assertFalse(out["fixed"])
        self.assertFalse(out["live"])
        self.assertFalse(out["fixture_counts_as_live"])

    def test_escalate_live_proof_fixes(self):
        out = agent_society(action="escalate", issue="red CI",
                            owner="anu", acknowledged=True,
                            proof={"kind": "live",
                                   "evidence_hash": "abc"})
        self.assertTrue(out["fixed"])
        self.assertTrue(out["live"])

    def test_verify_receipt_and_tamper(self):
        r = agent_society(action="roster", members=M)
        self.assertTrue(agent_society(
            action="verify", receipt=r)["verified"])
        tampered = dict(r, count=99)
        out = agent_society(action="verify", receipt=tampered)
        self.assertFalse(out["verified"])

    def test_caps_refuse_named(self):
        out = agent_society(action="roster",
                            members=[{"name": f"m{i}"}
                                     for i in range(201)])
        self.assertFalse(out["ok"])
        self.assertIn("cap exceeded", out["error"])
        self.assertIn("not clamped", out["error"])

    def test_secret_refused_no_echo(self):
        secret = "ghp_" + "A" * 30
        out = agent_society(action="debate", topic=secret,
                            positions=[{"member": "a",
                                        "stance": "yes"}])
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, str(out))

    def test_unknown_action_and_idempotent(self):
        self.assertFalse(agent_society(action="nope")["ok"])
        a = agent_society(action="roster", members=M)
        b = agent_society(action="roster", members=M)
        self.assertEqual(a["receipt_hash"], b["receipt_hash"])


if __name__ == "__main__":
    unittest.main()
