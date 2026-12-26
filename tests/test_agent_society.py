import hashlib
import json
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


    # --- successor layer: dispatch / watch / seal ---

    def test_status_lists_successor_actions(self):
        out = agent_society()
        for act in ("dispatch", "watch", "seal"):
            self.assertIn(act, out["actions"])

    def test_dispatch_receipt_only_without_sender(self):
        out = agent_society(action="dispatch", lane="society",
                            recipient="anu@example.com",
                            message="lane landed, packet next",
                            dry_run=False)
        self.assertTrue(out["ok"])
        self.assertFalse(out["sent"])
        self.assertFalse(out["sender_injected"])
        self.assertTrue(out["receipt_only"])
        self.assertTrue(out["sealed"])
        self.assertFalse(out["authenticity"])
        self.assertEqual(out["masked_recipient"], "a***@example.com")
        self.assertNotIn("anu@example.com", str(out))
        self.assertNotIn("lane landed", str(out))
        self.assertTrue(agent_society(
            action="verify", receipt=out)["verified"])

    def test_dispatch_injected_sender_sends_once(self):
        calls = []

        def sender(payload):
            calls.append(payload)
            return {"sent": True}

        out = agent_society(action="dispatch", lane="society",
                            recipient="anu@example.com",
                            message="ping", dry_run=False,
                            sender=sender)
        self.assertTrue(out["sent"])
        self.assertTrue(out["sender_injected"])
        self.assertFalse(out["receipt_only"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["recipient"], "anu@example.com")
        self.assertNotIn("anu@example.com", str(out))

    def test_dispatch_named_sender_refused(self):
        out = agent_society(action="dispatch", lane="x",
                            recipient="a@b.c", message="m",
                            dry_run=False, sender="smtp")
        self.assertFalse(out["ok"])
        self.assertIn("injected callable", out["error"])

    def test_dispatch_strict_bools(self):
        for bad in ({"dry_run": "true"}, {"dry_run": 1},
                    {"acknowledged": "yes"}, {"acknowledged": 1}):
            out = agent_society(action="dispatch", lane="x",
                                recipient="a@b.c", message="m",
                                **bad)
            self.assertFalse(out["ok"], bad)
            self.assertIn("strict bool", out["error"])

    def test_dispatch_dedupe_cooldown_suppresses(self):
        calls = []
        first = agent_society(action="dispatch", lane="x",
                              recipient="a@b.c", message="m",
                              dry_run=False,
                              sender=lambda p: calls.append(p)
                              or {"sent": True})
        self.assertTrue(first["sent"])
        second = agent_society(
            action="dispatch", lane="x", recipient="a@b.c",
            message="m", dry_run=False, cooldown_s=900,
            prior_dispatches=[{"dedupe_key": first["dedupe_key"],
                               "age_s": 10}],
            sender=lambda p: calls.append(p) or {"sent": True})
        self.assertTrue(second["duplicate_suppressed"])
        self.assertFalse(second["sent"])
        self.assertEqual(len(calls), 1)
        third = agent_society(
            action="dispatch", lane="x", recipient="a@b.c",
            message="m", dry_run=False, cooldown_s=900,
            prior_dispatches=[{"dedupe_key": first["dedupe_key"],
                               "age_s": 5000}],
            sender=lambda p: calls.append(p) or {"sent": True})
        self.assertTrue(third["sent"])
        self.assertEqual(len(calls), 2)

    def test_dispatch_sender_failure_no_echo(self):
        def sender(payload):
            raise RuntimeError("boom-secret-detail")

        out = agent_society(action="dispatch", lane="x",
                            recipient="a@b.c", message="m",
                            dry_run=False, sender=sender)
        self.assertFalse(out["sent"])
        self.assertTrue(out["send_failed"])
        self.assertNotIn("boom-secret-detail", str(out))

    def test_dispatch_secret_refused_sender_not_called(self):
        calls = []
        secret = "ghp_" + "A" * 20
        out = agent_society(action="dispatch", lane="x",
                            recipient="a@b.c", message=secret,
                            dry_run=False,
                            sender=lambda p: calls.append(p))
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, str(out))
        self.assertEqual(calls, [])

    def test_watch_ack_and_watch_never_fix_fixture_not_live(self):
        out = agent_society(action="watch", lane="society",
                            member="anu", contact="anu@example.com",
                            heartbeat_age_s=9999, acknowledged=True,
                            proof={"kind": "fixture",
                                   "evidence_hash": "abc"})
        self.assertTrue(out["alert_due"])
        self.assertTrue(out["stale"])
        self.assertFalse(out["fixed"])
        self.assertFalse(out["live"])
        self.assertFalse(out["watch_is_fix"])
        self.assertFalse(out["ack_is_fix"])
        self.assertFalse(out["live_polling"])
        self.assertEqual(out["masked_contact"], "a***@example.com")
        self.assertTrue(agent_society(
            action="verify", receipt=out)["verified"])

    def test_watch_live_proof_fixes_and_cooldown_suppresses(self):
        fixed = agent_society(action="watch", lane="x",
                              member="anu", heartbeat_age_s=9999,
                              proof={"kind": "live",
                                     "evidence_hash": "abc"})
        self.assertTrue(fixed["fixed"])
        self.assertTrue(fixed["live"])
        again = agent_society(
            action="watch", lane="x", member="anu",
            heartbeat_age_s=9999, cooldown_s=900,
            prior_watches=[{"dedupe_key": fixed["dedupe_key"],
                            "age_s": 5}])
        self.assertTrue(again["duplicate_suppressed"])
        self.assertFalse(again["alert_due"])

    def test_watch_strict_bool_and_caps(self):
        bad = agent_society(action="watch", lane="x", member="a",
                            acknowledged="true")
        self.assertFalse(bad["ok"])
        capped = agent_society(
            action="watch", lane="x", member="a",
            prior_watches=[{"dedupe_key": "k", "age_s": 1}] * 501)
        self.assertFalse(capped["ok"])
        self.assertIn("not clamped", capped["error"])

    def test_seal_valid_receipt_then_verify(self):
        r = agent_society(action="roster", members=M)
        out = agent_society(action="seal", receipt=r)
        self.assertTrue(out["verified"])
        sealed = out["sealed_receipt"]
        self.assertTrue(sealed["sealed"])
        self.assertFalse(sealed["authenticity"])
        self.assertEqual(sealed["sealed_from_hash"],
                         r["receipt_hash"])
        checked = agent_society(action="verify", receipt=sealed)
        self.assertTrue(checked["verified"])
        self.assertTrue(checked["consistency_only"])
        self.assertFalse(checked["authenticity"])

    def test_seal_tampered_or_ack_fix_claim_refused(self):
        r = agent_society(action="roster", members=M)
        tampered = dict(r, count=99)
        out = agent_society(action="seal", receipt=tampered)
        self.assertFalse(out["sealed"])
        self.assertIsNone(out["sealed_receipt"])
        claim = dict(r, ack_is_fix=True)
        claim["receipt_hash"] = hashlib.sha256(json.dumps(
            {k: v for k, v in claim.items()
             if k not in ("ok", "action", "receipt_hash")},
            sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        out2 = agent_society(action="seal", receipt=claim)
        self.assertFalse(out2["sealed"])
        self.assertTrue(any("ack claimed as fix" in p
                            for p in out2["problems"]))

    def test_verify_flags_authenticity_and_uninjected_sent(self):
        r = agent_society(action="dispatch", lane="x",
                          recipient="a@b.c", message="m")
        for mutate in ({"authenticity": True}, {"sent": True}):
            forged = dict(r, **mutate)
            forged["receipt_hash"] = hashlib.sha256(json.dumps(
                {k: v for k, v in forged.items()
                 if k not in ("ok", "action", "receipt_hash")},
                sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            out = agent_society(action="verify", receipt=forged)
            self.assertFalse(out["verified"], mutate)
            self.assertTrue(any("critical" in p
                                for p in out["problems"]))

    def test_plain_word_dispatch_watch_seal(self):
        out = agent_society(query="watch this lane", lane="x",
                            member="anu")
        self.assertEqual(out["action"], "watch")
        out = agent_society(query="dispatch an alert", lane="x",
                            recipient="a@b.c", message="m")
        self.assertEqual(out["action"], "dispatch")
        r = agent_society(action="roster", members=M)
        out = agent_society(query="seal this receipt", receipt=r)
        self.assertEqual(out["action"], "seal")


if __name__ == "__main__":
    unittest.main()
