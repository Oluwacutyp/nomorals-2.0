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


def _rehash(r):
    r = dict(r)
    r["receipt_hash"] = hashlib.sha256(json.dumps(
        {k: v for k, v in r.items()
         if k not in ("ok", "action", "receipt_hash")},
        sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return r


def _dispatch(**kw):
    base = {"action": "dispatch", "lane": "society",
            "recipient": "anu@example.com", "message": "ping"}
    base.update(kw)
    return agent_society(**base)


class DispatchAuditWatchTests(unittest.TestCase):
    def test_audit_clean_present_or_null(self):
        r = _dispatch(acknowledged=True)
        out = agent_society(action="dispatch_audit",
                            receipts=[r])
        self.assertTrue(out["ok"])
        self.assertEqual(out["status"], "clean")
        self.assertFalse(out["dirty"])
        self.assertEqual(out["totals"]["receipts"], 1)
        self.assertEqual(out["totals"]["receipt_only"], 1)
        self.assertEqual(out["totals"]["acknowledged"], 1)
        self.assertIsNone(out["totals"]["sent"])
        self.assertIsNone(out["totals"]["send_failed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["ack_is_fix"])

    def test_audit_sent_and_suppressed_recount(self):
        sent = _dispatch(dry_run=False,
                         sender=lambda p: {"sent": True})
        supp = _dispatch(
            dry_run=False, cooldown_s=900,
            prior_dispatches=[{
                "dedupe_key": sent["dedupe_key"],
                "age_s": 5}],
            sender=lambda p: {"sent": True})
        out = agent_society(action="dispatch_audit",
                            receipts=[sent, supp])
        self.assertEqual(out["totals"]["sent"], 1)
        self.assertEqual(
            out["totals"]["duplicate_suppressed"], 1)
        self.assertIn("suppression_present",
                      out["finding_counts"])
        self.assertTrue(out["dirty"])
        self.assertTrue(out["advisory_only"])

    def test_audit_zero_filled_and_mismatch_claims(self):
        r = _dispatch()
        out = agent_society(
            action="dispatch_audit", receipts=[r],
            claimed_totals={"sent": 0, "receipts": 9})
        self.assertIn("zero_filled_total",
                      out["finding_counts"])
        self.assertIn("totals_recount_mismatch",
                      out["finding_counts"])
        ok = agent_society(
            action="dispatch_audit", receipts=[r],
            claimed_totals={"sent": None, "receipts": 1,
                            "receipt_only": 1})
        self.assertEqual(ok["status"], "clean")

    def test_audit_tampered_and_kind_mismatch(self):
        r = _dispatch()
        out = agent_society(action="dispatch_audit",
                            receipts=[dict(r, lane="evil")])
        self.assertIn("receipt_hash_mismatch",
                      out["finding_counts"])
        watch = agent_society(action="watch", lane="x",
                              member="anu")
        out2 = agent_society(action="dispatch_audit",
                             receipts=[watch])
        self.assertIn("receipt_kind_mismatch",
                      out2["finding_counts"])

    def test_audit_forged_sent_rehashed_critical(self):
        r = _rehash(dict(_dispatch(), sent=True))
        out = agent_society(action="dispatch_audit",
                            receipts=[r])
        self.assertIn("sent_without_injected_sender",
                      out["finding_counts"])
        self.assertIn("dry_run_claimed_sent",
                      out["finding_counts"])
        self.assertEqual(out["status"], "dirty")

    def test_audit_ack_fixed_fixture_live_forged(self):
        r = _rehash(dict(_dispatch(acknowledged=True),
                         ack_is_fix=True, fixed=True,
                         live=True, fixture=True,
                         authenticity=True,
                         gating_authorized=True,
                         external_send_claimed=True))
        out = agent_society(action="dispatch_audit",
                            receipts=[r])
        for code in ("ack_counted_as_fixed",
                     "fixed_on_dispatch_receipt",
                     "live_on_dispatch_receipt",
                     "fixture_as_live",
                     "authenticity_claimed",
                     "forged_gating_claim",
                     "forged_external_claim"):
            self.assertIn(code, out["finding_counts"], code)
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["fixture_counts_as_live"])

    def test_audit_duplicate_outcome_and_inline(self):
        r = _dispatch()
        out = agent_society(action="dispatch_audit",
                            receipts=[r, dict(r)])
        self.assertEqual(
            out["totals"]["duplicate_outcome_keys"], 1)
        self.assertIn("duplicate_outcome_key",
                      out["finding_counts"])
        inline = _rehash(dict(r, recipient="anu@example.com",
                              message="ping"))
        out2 = agent_society(action="dispatch_audit",
                             receipts=[inline])
        self.assertIn("inline_payload_present",
                      out2["finding_counts"])

    def test_audit_empty_and_caps_and_secret(self):
        out = agent_society(action="dispatch_audit",
                            receipts=[])
        self.assertIn("empty_receipt_set",
                      out["finding_counts"])
        self.assertIsNone(out["totals"]["receipts"])
        capped = agent_society(
            action="dispatch_audit",
            receipts=[_dispatch()] * 501)
        self.assertFalse(capped["ok"])
        self.assertIn("not clamped", capped["error"])
        secret = "api_key='abcdefgh12345678'"
        bad = agent_society(action="dispatch_audit",
                            receipts=[{"kind": "dispatch",
                                       "x": secret}])
        self.assertFalse(bad["ok"])
        self.assertNotIn(secret, str(bad))

    def test_audit_verify_rederives(self):
        rows = [_dispatch(acknowledged=True)]
        audit = agent_society(action="dispatch_audit",
                              receipts=rows)
        out = agent_society(action="dispatch_audit_verify",
                            receipts=rows, receipt=audit)
        self.assertTrue(out["verified"])
        self.assertFalse(out["authenticity"])
        self.assertTrue(out["consistency_only"])
        forged = _rehash(dict(
            audit, dirty=False,
            totals=dict(audit["totals"], sent=1)))
        out2 = agent_society(
            action="dispatch_audit_verify",
            receipts=rows, receipt=forged)
        self.assertFalse(out2["verified"])
        self.assertTrue(any("re-derive" in p
                            for p in out2["problems"]))

    def test_watch_baseline_no_change_and_recovered(self):
        clean = agent_society(action="dispatch_audit",
                              receipts=[_dispatch()])
        base = agent_society(action="dispatch_watch",
                             current_audit=clean)
        self.assertEqual([e["code"] for e in base["events"]],
                         ["baseline"])
        self.assertFalse(base["live_polling"])
        same = agent_society(action="dispatch_watch",
                             prior_audit=clean,
                             current_audit=clean)
        self.assertIn("no_change",
                      [e["code"] for e in same["events"]])
        dirty = agent_society(action="dispatch_audit",
                              receipts=[])
        rec = agent_society(action="dispatch_watch",
                            prior_audit=dirty,
                            current_audit=clean)
        codes = [e["code"] for e in rec["events"]]
        self.assertIn("recovered", codes)
        self.assertIn("finding_resolved", codes)

    def test_watch_new_critical_ack_fixture_events(self):
        clean = agent_society(action="dispatch_audit",
                              receipts=[_dispatch()])
        forged = _rehash(dict(
            _dispatch(acknowledged=True), ack_is_fix=True,
            fixed=True, live=True, fixture=True))
        dirty = agent_society(action="dispatch_audit",
                              receipts=[forged])
        out = agent_society(action="dispatch_watch",
                            prior_audit=clean,
                            current_audit=dirty)
        codes = [e["code"] for e in out["events"]]
        for code in ("new_finding", "critical_present",
                     "ack_counted_as_fixed",
                     "fixture_as_live"):
            self.assertIn(code, codes, code)
        self.assertTrue(out["dirty"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["ack_is_fix"])
        self.assertFalse(out["watch_is_fix"])

    def test_watch_rung_down_and_bad_prior(self):
        out = agent_society(action="dispatch_watch")
        self.assertEqual([e["code"] for e in out["events"]],
                         ["rung_down"])
        bad = agent_society(action="dispatch_watch",
                            prior_audit={"kind": "x"},
                            current_audit=None)
        self.assertFalse(bad["ok"])

    def test_watch_verify_forged_no_change_rehashed(self):
        clean = agent_society(action="dispatch_audit",
                              receipts=[_dispatch()])
        dirty = agent_society(action="dispatch_audit",
                              receipts=[])
        watch = agent_society(action="dispatch_watch",
                              prior_audit=clean,
                              current_audit=dirty)
        ok = agent_society(action="dispatch_watch_verify",
                           receipt=watch)
        self.assertTrue(ok["verified"])
        forged = _rehash(dict(watch, events=[{
            "code": "no_change", "severity": "low"}],
            dirty=False))
        out = agent_society(action="dispatch_watch_verify",
                            receipt=forged)
        self.assertFalse(out["verified"])
        self.assertTrue(any("re-derive" in p
                            for p in out["problems"]))

    def test_plain_words_and_status_actions(self):
        out = agent_society(query="audit dispatch receipts",
                            receipts=[_dispatch()])
        self.assertEqual(out["action"], "dispatch_audit")
        clean = agent_society(action="dispatch_audit",
                              receipts=[_dispatch()])
        out2 = agent_society(query="watch dispatch audit",
                             current_audit=clean)
        self.assertEqual(out2["action"], "dispatch_watch")
        status = agent_society()
        for act in ("dispatch_audit",
                    "dispatch_audit_verify",
                    "dispatch_watch",
                    "dispatch_watch_verify"):
            self.assertIn(act, status["actions"])



def _watch_dirty():
    clean = agent_society(action="dispatch_audit",
                          receipts=[_dispatch()])
    dirty = agent_society(action="dispatch_audit",
                          receipts=[])
    return agent_society(action="dispatch_watch",
                         prior_audit=clean,
                         current_audit=dirty)


def _watch_clean():
    clean = agent_society(action="dispatch_audit",
                          receipts=[_dispatch()])
    return agent_society(action="dispatch_watch",
                         prior_audit=clean,
                         current_audit=clean)


def _deliver(watch, **kw):
    base = {"action": "dispatch_audit_watch_delivery",
            "watch_receipt": watch, "lane": "society",
            "recipient": "anu@example.com"}
    base.update(kw)
    return agent_society(**base)


class DispatchAuditWatchDeliveryTests(unittest.TestCase):
    def test_delivery_due_receipt_only_by_default(self):
        out = _deliver(_watch_dirty(), acknowledged=True)
        self.assertTrue(out["ok"])
        self.assertTrue(out["delivery_due"])
        self.assertTrue(out["receipt_only"])
        self.assertFalse(out["sent"])
        self.assertFalse(out["send_attempted"])
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["masked_recipient"],
                         "a***@example.com")
        self.assertNotIn("anu@example.com", str(out))
        self.assertFalse(out["ack_is_fix"])
        self.assertFalse(out["delivery_is_fix"])
        self.assertFalse(out["fixed"])
        self.assertFalse(out["live"])
        self.assertFalse(out["fixture_counts_as_live"])
        self.assertFalse(out["gating_authorized"])

    def test_delivery_totals_present_or_null(self):
        out = _deliver(_watch_dirty())
        self.assertEqual(out["totals"]["events"],
                         len(out["events"]))
        present = [v for k, v in out["totals"].items()
                   if k != "events" and v is not None]
        self.assertEqual(sum(present), len(out["events"]))
        self.assertTrue(any(v is None for k, v in
                            out["totals"].items()
                            if k != "events"))

    def test_clean_watch_never_sent(self):
        calls = []
        out = _deliver(
            _watch_clean(), dry_run=False,
            sender=lambda p: calls.append(p) or True)
        self.assertFalse(out["delivery_due"])
        self.assertFalse(out["sent"])
        self.assertFalse(out["send_attempted"])
        self.assertEqual(calls, [])
        self.assertIn("never", out["next"])

    def test_sent_only_via_injected_sender(self):
        seen = []
        out = _deliver(
            _watch_dirty(), dry_run=False,
            sender=lambda p: seen.append(p) or {"sent": True})
        self.assertTrue(out["sent"])
        self.assertTrue(out["sender_injected"])
        self.assertFalse(out["receipt_only"])
        self.assertEqual(seen[0]["recipient"],
                         "anu@example.com")
        self.assertEqual(seen[0]["watch_receipt_hash"],
                         out["watch_receipt_hash"])
        self.assertNotIn("anu@example.com", str(out))

    def test_dry_run_blocks_sender(self):
        calls = []
        out = _deliver(
            _watch_dirty(), dry_run=True,
            sender=lambda p: calls.append(p) or True)
        self.assertFalse(out["sent"])
        self.assertEqual(calls, [])

    def test_sender_named_in_input_refused(self):
        out = _deliver(_watch_dirty(), dry_run=False,
                       sender="smtp")
        self.assertFalse(out["ok"])
        self.assertIn("injected callable", out["error"])

    def test_sender_failure_and_non_strict_result(self):
        def boom(p):
            raise RuntimeError("secret detail")
        out = _deliver(_watch_dirty(), dry_run=False,
                       sender=boom)
        self.assertTrue(out["send_failed"])
        self.assertEqual(out["failure"], "sender_raised")
        self.assertNotIn("secret detail", str(out))
        out2 = _deliver(_watch_dirty(), dry_run=False,
                        sender=lambda p: "yes")
        self.assertEqual(out2["failure"],
                         "sender_result_not_strict_bool")

    def test_dedupe_cooldown_suppresses_repeat(self):
        first = _deliver(_watch_dirty())
        calls = []
        out = _deliver(
            _watch_dirty(), dry_run=False, cooldown_s=900,
            prior_deliveries=[{
                "dedupe_key": first["dedupe_key"],
                "age_s": 5}],
            sender=lambda p: calls.append(p) or True)
        self.assertTrue(out["duplicate_suppressed"])
        self.assertFalse(out["sent"])
        self.assertEqual(calls, [])

    def test_forged_watch_refused_before_send(self):
        watch = _watch_dirty()
        forged = _rehash(dict(watch, events=[{
            "code": "no_change", "severity": "low"}],
            dirty=False))
        calls = []
        out = _deliver(
            forged, dry_run=False,
            sender=lambda p: calls.append(p) or True)
        self.assertFalse(out["ok"])
        self.assertIn("re-derive", out["error"])
        self.assertEqual(calls, [])
        forged2 = _rehash(dict(watch, ack_is_fix=True,
                               fixed=True, live=True,
                               fixture=True))
        out2 = _deliver(forged2)
        self.assertFalse(out2["ok"])
        self.assertIn("forged", out2["error"])

    def test_tampered_and_wrong_kind_watch_refused(self):
        watch = _watch_dirty()
        out = _deliver(dict(watch, dirty=False))
        self.assertFalse(out["ok"])
        audit = agent_society(action="dispatch_audit",
                              receipts=[_dispatch()])
        out2 = _deliver(audit)
        self.assertFalse(out2["ok"])

    def test_strict_bools_and_caps_refused(self):
        out = _deliver(_watch_dirty(), dry_run="false")
        self.assertFalse(out["ok"])
        self.assertIn("strict bool", out["error"])
        out2 = _deliver(_watch_dirty(), acknowledged=1)
        self.assertFalse(out2["ok"])
        out3 = _deliver(_watch_dirty(), cooldown_s=999999)
        self.assertFalse(out3["ok"])
        self.assertIn("not clamped", out3["error"])

    def test_delivery_verify_rederives(self):
        out = _deliver(_watch_dirty(), dry_run=False,
                       sender=lambda p: True)
        ver = agent_society(
            action="dispatch_audit_watch_delivery_verify",
            receipt=out)
        self.assertTrue(ver["verified"], ver["problems"])
        self.assertTrue(ver["rederived_delivery_due"])
        self.assertFalse(ver["authenticity"])
        self.assertTrue(ver["consistency_only"])

    def test_delivery_verify_forged_rehashed(self):
        clean = _deliver(_watch_clean())
        forged = _rehash(dict(
            clean, sent=True, sender_injected=False,
            dry_run=False, delivery_due=True,
            ack_is_fix=True, fixed=True, live=True,
            fixture=True, gating_authorized=True,
            totals=dict(clean["totals"], critical=0)))
        ver = agent_society(
            action="dispatch_audit_watch_delivery_verify",
            receipt=forged)
        self.assertFalse(ver["verified"])
        joined = " ".join(ver["problems"])
        for needle in ("re-derive", "injected sender",
                       "not delivery-due", "forged"):
            self.assertIn(needle, joined)
        inline = _rehash(dict(
            _deliver(_watch_dirty()),
            recipient="anu@example.com"))
        ver2 = agent_society(
            action="dispatch_audit_watch_delivery_verify",
            receipt=inline)
        self.assertFalse(ver2["verified"])
        self.assertIn("inline", " ".join(ver2["problems"]))

    def test_plain_words_status_and_secret(self):
        out = agent_society(
            query="deliver dispatch audit watch",
            watch_receipt=_watch_dirty(), lane="society",
            recipient="anu@example.com")
        self.assertEqual(
            out["action"], "dispatch_audit_watch_delivery")
        status = agent_society()
        for act in ("dispatch_audit_watch_delivery",
                    "dispatch_audit_watch_delivery_verify"):
            self.assertIn(act, status["actions"])
        secret = "ghp_" + "x" * 20
        bad = _deliver(_watch_dirty(), lane=secret)
        self.assertFalse(bad["ok"])
        self.assertNotIn(secret, str(bad))



def _delivery_sent(**kw):
    base = {"dry_run": False, "sender": lambda p: True}
    base.update(kw)
    return _deliver(_watch_dirty(), **base)


def _delivery_audit(receipts, **kw):
    return agent_society(
        action="dispatch_delivery_audit",
        receipts=receipts, **kw)


class DispatchDeliveryAuditWatchTests(unittest.TestCase):
    def test_audit_clean_sent_present_or_null(self):
        out = _delivery_audit(
            [_delivery_sent(acknowledged=True)])
        self.assertTrue(out["ok"])
        self.assertEqual(out["status"], "clean")
        self.assertFalse(out["dirty"])
        self.assertEqual(out["totals"]["receipts"], 1)
        self.assertEqual(out["totals"]["sent"], 1)
        self.assertEqual(out["totals"]["delivery_due"], 1)
        self.assertEqual(out["totals"]["acknowledged"], 1)
        self.assertIsNone(out["totals"]["receipt_only"])
        self.assertIsNone(out["totals"]["send_failed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["ack_is_fix"])
        self.assertFalse(out["delivery_is_fix"])
        self.assertFalse(out["live_polling"])

    def test_audit_due_not_sent_suppressed_failed(self):
        pending = _deliver(_watch_dirty())
        first = _deliver(_watch_dirty())
        suppressed = _deliver(
            _watch_dirty(), dry_run=False,
            prior_deliveries=[{
                "dedupe_key": first["dedupe_key"],
                "age_s": 5}],
            sender=lambda p: True)
        failed = _deliver(
            _watch_dirty(), dry_run=False,
            sender=lambda p: False,
            recipient="merlin@example.com")
        out = _delivery_audit([pending, suppressed, failed])
        self.assertTrue(out["dirty"])
        self.assertEqual(
            out["finding_counts"]["delivery_due_not_sent"], 1)
        self.assertEqual(
            out["finding_counts"]["suppression_present"], 1)
        self.assertEqual(
            out["finding_counts"]["sender_failure_present"], 1)
        self.assertEqual(
            out["totals"]["duplicate_suppressed"], 1)
        self.assertEqual(out["totals"]["send_failed"], 1)
        self.assertEqual(out["totals"]["delivery_due"], 3)
        self.assertIsNone(out["totals"]["sent"])
        sev = {f["code"]: f["severity"]
               for f in out["findings"]}
        self.assertEqual(sev["delivery_due_not_sent"],
                         "medium")
        self.assertTrue(out["advisory_only"])

    def test_audit_clean_watch_receipt_not_dirty(self):
        out = _delivery_audit([_deliver(_watch_clean())])
        self.assertEqual(out["status"], "clean")
        self.assertIsNone(out["totals"]["delivery_due"])
        self.assertEqual(out["totals"]["receipt_only"], 1)

    def test_audit_zero_filled_and_mismatch_claims(self):
        out = _delivery_audit(
            [_delivery_sent()],
            claimed_totals={"send_failed": 0, "sent": 9})
        codes = out["finding_counts"]
        self.assertEqual(codes["zero_filled_total"], 1)
        self.assertEqual(codes["totals_recount_mismatch"], 1)

    def test_audit_tampered_and_kind_mismatch(self):
        out = _delivery_audit(
            [dict(_delivery_sent(), dirty=False),
             _dispatch()])
        codes = out["finding_counts"]
        self.assertEqual(codes["receipt_hash_mismatch"], 1)
        self.assertEqual(codes["receipt_kind_mismatch"], 1)

    def test_audit_forged_sent_rehashed_critical(self):
        forged = _rehash(dict(
            _deliver(_watch_clean()), sent=True,
            send_attempted=True, sender_injected=False,
            dry_run=True, duplicate_suppressed=True,
            send_failed=True))
        out = _delivery_audit([forged])
        codes = out["finding_counts"]
        for code in ("sent_without_injected_sender",
                     "dry_run_claimed_sent",
                     "suppressed_claimed_sent",
                     "failed_claimed_sent",
                     "clean_watch_claimed_sent"):
            self.assertEqual(codes[code], 1, code)

    def test_audit_ack_delivery_fixed_fixture_forged(self):
        forged = _rehash(dict(
            _delivery_sent(acknowledged=True),
            ack_is_fix=True, watch_is_fix=True,
            audit_is_fix=True, delivery_is_fix=True,
            fixed=True, live=True, fixture=True,
            gating_authorized=True,
            external_send_claimed=True, fixed_claimed=True,
            authenticity=True,
            recipient="anu@example.com"))
        out = _delivery_audit([forged])
        codes = out["finding_counts"]
        for code in ("ack_counted_as_fixed",
                     "watch_counted_as_fixed",
                     "audit_counted_as_fixed",
                     "delivery_counted_as_fixed",
                     "fixed_on_delivery_receipt",
                     "live_on_delivery_receipt",
                     "fixture_as_live", "forged_gating_claim",
                     "forged_external_claim",
                     "forged_fixed_claim",
                     "authenticity_claimed",
                     "inline_payload_present"):
            self.assertEqual(codes[code], 1, code)
        self.assertNotIn("anu@example.com", str(out))

    def test_audit_rederive_mismatches_rehashed(self):
        base = _delivery_sent()
        forged = _rehash(dict(
            base, events=[{"code": "no_change",
                           "severity": "low"}],
            event_codes=["no_change"],
            totals=dict(base["totals"], critical=0),
            delivery_due=False, dedupe_key="forged",
            sent="yes"))
        out = _delivery_audit([forged])
        codes = out["finding_counts"]
        for code in ("events_rederive_mismatch",
                     "event_codes_mismatch",
                     "totals_rederive_mismatch",
                     "delivery_due_mismatch",
                     "dedupe_rederive_mismatch",
                     "non_strict_bool_field"):
            self.assertEqual(codes[code], 1, code)

    def test_audit_duplicate_outcome_key(self):
        r = _delivery_sent()
        out = _delivery_audit([r, dict(r)])
        self.assertEqual(
            out["finding_counts"]["duplicate_outcome_key"], 1)
        self.assertEqual(
            out["totals"]["duplicate_outcome_keys"], 1)
        self.assertEqual(out["totals"]["sent"], 2)

    def test_audit_empty_caps_and_secret(self):
        out = _delivery_audit([])
        self.assertEqual(
            out["finding_counts"]["empty_receipt_set"], 1)
        self.assertIsNone(out["totals"]["receipts"])
        big = _delivery_audit([_delivery_sent()] * 501)
        self.assertFalse(big["ok"])
        self.assertIn("not clamped", big["error"])
        secret = "ghp_" + "x" * 20
        bad = _delivery_audit([dict(_delivery_sent(),
                                    lane=secret)])
        self.assertFalse(bad["ok"])
        self.assertNotIn(secret, str(bad))

    def test_audit_verify_rederives(self):
        rows = [_delivery_sent()]
        audit = _delivery_audit(rows)
        ver = agent_society(
            action="dispatch_delivery_audit_verify",
            receipts=rows, receipt=audit)
        self.assertTrue(ver["verified"], ver["problems"])
        self.assertFalse(ver["authenticity"])
        self.assertTrue(ver["consistency_only"])
        forged = _rehash(dict(
            audit, dirty=True,
            totals=dict(audit["totals"], sent=None),
            gating_authorized=True, fixed=True,
            live=True, fixture=True))
        ver2 = agent_society(
            action="dispatch_delivery_audit_verify",
            receipts=rows, receipt=forged)
        self.assertFalse(ver2["verified"])
        joined = " ".join(ver2["problems"])
        self.assertIn("re-derive", joined)
        self.assertIn("forged", joined)

    def test_watch_baseline_no_change_and_recovered(self):
        clean = _delivery_audit([_delivery_sent()])
        dirty = _delivery_audit([])
        base = agent_society(
            action="dispatch_delivery_watch",
            current_audit=clean)
        self.assertEqual(base["events"][0]["code"],
                         "baseline")
        same = agent_society(
            action="dispatch_delivery_watch",
            prior_audit=clean, current_audit=clean)
        self.assertIn("no_change",
                      [e["code"] for e in same["events"]])
        self.assertFalse(same["dirty"])
        rec = agent_society(
            action="dispatch_delivery_watch",
            prior_audit=dirty, current_audit=clean)
        codes = [e["code"] for e in rec["events"]]
        self.assertIn("recovered", codes)
        self.assertIn("finding_resolved", codes)
        self.assertFalse(rec["delivery_is_fix"])
        self.assertFalse(rec["live_polling"])

    def test_watch_new_critical_and_due_not_sent(self):
        clean = _delivery_audit([_delivery_sent()])
        forged = _rehash(dict(
            _deliver(_watch_clean()), sent=True,
            sender_injected=False, dry_run=False))
        dirty = _delivery_audit(
            [forged, _deliver(_watch_dirty(),
                              recipient="m@example.com")])
        out = agent_society(
            action="dispatch_delivery_watch",
            prior_audit=clean, current_audit=dirty)
        codes = [e["code"] for e in out["events"]]
        for code in ("new_finding", "critical_present",
                     "delivery_due_not_sent"):
            self.assertIn(code, codes)
        self.assertTrue(out["dirty"])
        self.assertTrue(out["advisory_only"])
        self.assertFalse(out["gating_authorized"])

    def test_watch_rung_down_and_bad_prior(self):
        out = agent_society(
            action="dispatch_delivery_watch")
        self.assertEqual(out["events"][0]["code"],
                         "rung_down")
        self.assertTrue(out["dirty"])
        bad = agent_society(
            action="dispatch_delivery_watch",
            prior_audit=_dispatch(),
            current_audit=_delivery_audit(
                [_delivery_sent()]))
        self.assertFalse(bad["ok"])

    def test_watch_verify_forged_no_change_rehashed(self):
        clean = _delivery_audit([_delivery_sent()])
        dirty = _delivery_audit([])
        watch = agent_society(
            action="dispatch_delivery_watch",
            prior_audit=clean, current_audit=dirty)
        ok = agent_society(
            action="dispatch_delivery_watch_verify",
            receipt=watch)
        self.assertTrue(ok["verified"], ok["problems"])
        forged = _rehash(dict(
            watch, events=[{"code": "no_change",
                            "severity": "low"}],
            dirty=False, ack_is_fix=True, fixed=True,
            live=True, fixture=True))
        out = agent_society(
            action="dispatch_delivery_watch_verify",
            receipt=forged)
        self.assertFalse(out["verified"])
        joined = " ".join(out["problems"])
        self.assertIn("re-derive", joined)
        self.assertIn("forged", joined)

    def test_plain_words_status_and_secret(self):
        out = agent_society(
            query="audit delivery receipts",
            receipts=[_delivery_sent()])
        self.assertEqual(out["action"],
                         "dispatch_delivery_audit")
        clean = _delivery_audit([_delivery_sent()])
        out2 = agent_society(
            query="watch delivery audit",
            current_audit=clean)
        self.assertEqual(out2["action"],
                         "dispatch_delivery_watch")
        status = agent_society()
        for act in ("dispatch_delivery_audit",
                    "dispatch_delivery_audit_verify",
                    "dispatch_delivery_watch",
                    "dispatch_delivery_watch_verify"):
            self.assertIn(act, status["actions"])
        secret = "ghp_" + "y" * 20
        bad = agent_society(
            action="dispatch_delivery_audit",
            receipts=[dict(_delivery_sent(), lane=secret)])
        self.assertFalse(bad["ok"])
        self.assertNotIn(secret, str(bad))


def _delivery_watch_dirty():
    clean = _delivery_audit([_delivery_sent()])
    dirty = _delivery_audit([])
    return agent_society(
        action="dispatch_delivery_watch",
        prior_audit=clean, current_audit=dirty)


def _delivery_watch_clean():
    clean = _delivery_audit([_delivery_sent()])
    return agent_society(
        action="dispatch_delivery_watch",
        prior_audit=clean, current_audit=clean)


def _deliver_watch(watch, **kw):
    base = {"action": "dispatch_delivery_watch_delivery",
            "watch_receipt": watch, "lane": "society",
            "recipient": "anu@example.com"}
    base.update(kw)
    return agent_society(**base)


class DispatchDeliveryWatchDeliveryTests(unittest.TestCase):
    def test_due_receipt_only_by_default(self):
        out = _deliver_watch(_delivery_watch_dirty())
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["delivery_due"])
        self.assertFalse(out["sent"])
        self.assertFalse(out["send_attempted"])
        self.assertTrue(out["receipt_only"])
        self.assertTrue(out["dirty"])
        self.assertEqual(out["masked_recipient"],
                         "a***@example.com")
        self.assertNotIn("anu@example.com", str(out))
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["live_polling"])
        self.assertFalse(out["delivery_is_fix"])
        self.assertFalse(out["severity_escalation_claimed"])

    def test_totals_present_or_null(self):
        out = _deliver_watch(_delivery_watch_dirty())
        self.assertIsNone(out["totals"]["critical"])
        self.assertIsNone(out["totals"]["low"])
        self.assertEqual(out["totals"]["high"], 1)
        self.assertEqual(out["totals"]["events"], 1)

    def test_clean_watch_never_sent(self):
        calls = []
        out = _deliver_watch(
            _delivery_watch_clean(), dry_run=False,
            sender=lambda p: calls.append(p) or True)
        self.assertTrue(out["ok"], out)
        self.assertFalse(out["delivery_due"])
        self.assertFalse(out["sent"])
        self.assertFalse(out["send_attempted"])
        self.assertEqual(calls, [])

    def test_sent_only_via_injected_sender(self):
        calls = []
        out = _deliver_watch(
            _delivery_watch_dirty(), dry_run=False,
            acknowledged=True,
            sender=lambda p: calls.append(p) or True)
        self.assertTrue(out["sent"])
        self.assertTrue(out["send_attempted"])
        self.assertTrue(out["sender_injected"])
        self.assertTrue(out["acknowledged"])
        self.assertFalse(out["ack_is_fix"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["event_codes"],
                         out["event_codes"])

    def test_dry_run_blocks_sender(self):
        calls = []
        out = _deliver_watch(
            _delivery_watch_dirty(), dry_run=True,
            sender=lambda p: calls.append(p) or True)
        self.assertFalse(out["sent"])
        self.assertEqual(calls, [])

    def test_sender_named_in_input_refused(self):
        out = _deliver_watch(_delivery_watch_dirty(),
                             dry_run=False, sender="anu")
        self.assertFalse(out["ok"])
        self.assertIn("injected callable", out["error"])

    def test_sender_failure_and_non_strict_result(self):
        failed = _deliver_watch(
            _delivery_watch_dirty(), dry_run=False,
            sender=lambda p: False)
        self.assertTrue(failed["send_failed"])
        self.assertEqual(failed["failure"],
                         "sender_declined")
        weird = _deliver_watch(
            _delivery_watch_dirty(), dry_run=False,
            sender=lambda p: "yes")
        self.assertTrue(weird["send_failed"])
        self.assertEqual(
            weird["failure"],
            "sender_result_not_strict_bool")
        boom = _deliver_watch(
            _delivery_watch_dirty(), dry_run=False,
            sender=lambda p: 1 / 0)
        self.assertEqual(boom["failure"], "sender_raised")

    def test_dedupe_cooldown_suppresses_repeat(self):
        first = _deliver_watch(_delivery_watch_dirty())
        calls = []
        out = _deliver_watch(
            _delivery_watch_dirty(), dry_run=False,
            prior_deliveries=[{
                "dedupe_key": first["dedupe_key"],
                "age_s": 5}],
            sender=lambda p: calls.append(p) or True)
        self.assertTrue(out["duplicate_suppressed"])
        self.assertFalse(out["sent"])
        self.assertEqual(calls, [])

    def test_due_not_sent_named_not_escalated(self):
        pending = _deliver(_watch_dirty())
        audit = _delivery_audit([pending])
        watch = agent_society(
            action="dispatch_delivery_watch",
            current_audit=audit)
        self.assertIn("delivery_due_not_sent",
                      [e["code"] for e in watch["events"]])
        out = _deliver_watch(watch)
        self.assertTrue(out["due_not_sent_present"])
        self.assertTrue(out["delivery_due"])
        self.assertFalse(out["severity_escalation_claimed"])
        sev = {e["code"]: e["severity"]
               for e in out["events"]}
        self.assertEqual(sev["delivery_due_not_sent"],
                         "medium")

    def test_forged_watch_refused_before_send(self):
        watch = _delivery_watch_dirty()
        forged = _rehash(dict(
            watch,
            events=[{"code": "no_change",
                     "severity": "low"}],
            dirty=False, ack_is_fix=True, fixed=True,
            live=True, fixture=True,
            gating_authorized=True,
            recipient="anu@example.com"))
        calls = []
        out = _deliver_watch(
            forged, dry_run=False,
            sender=lambda p: calls.append(p) or True)
        self.assertFalse(out["ok"])
        self.assertEqual(calls, [])
        self.assertNotIn("anu@example.com", str(out))

    def test_tampered_and_wrong_kind_watch_refused(self):
        watch = _delivery_watch_dirty()
        self.assertFalse(_deliver_watch(
            dict(watch, dirty=False))["ok"])
        self.assertFalse(_deliver_watch(_dispatch())["ok"])
        self.assertFalse(_deliver_watch({})["ok"])

    def test_strict_bools_and_caps_refused(self):
        watch = _delivery_watch_dirty()
        self.assertFalse(_deliver_watch(
            watch, dry_run="false")["ok"])
        self.assertFalse(_deliver_watch(
            watch, acknowledged=1)["ok"])
        big = _deliver_watch(
            watch, prior_deliveries=[
                {"dedupe_key": "x", "age_s": 1}] * 501)
        self.assertFalse(big["ok"])
        self.assertIn("not clamped", big["error"])

    def test_verify_rederives(self):
        sent = _deliver_watch(
            _delivery_watch_dirty(), dry_run=False,
            sender=lambda p: True)
        ver = agent_society(
            action="dispatch_delivery_watch_delivery_verify",
            receipt=sent)
        self.assertTrue(ver["verified"], ver["problems"])
        self.assertFalse(ver["authenticity"])
        self.assertTrue(ver["consistency_only"])
        self.assertTrue(ver["rederived_delivery_due"])

    def test_verify_forged_rehashed(self):
        clean = _deliver_watch(_delivery_watch_clean())
        forged = _rehash(dict(
            clean, sent=True, send_attempted=True,
            sender_injected=False, dry_run=True,
            duplicate_suppressed=True, send_failed=True,
            ack_is_fix=True, watch_is_fix=True,
            audit_is_fix=True, delivery_is_fix=True,
            fixed=True, live=True, fixture=True,
            gating_authorized=True,
            external_send_claimed=True, fixed_claimed=True,
            authenticity=True,
            severity_escalation_claimed=True,
            due_not_sent_present=True, dirty=True,
            totals=dict(clean["totals"], critical=0),
            dedupe_key="forged",
            recipient="anu@example.com"))
        ver = agent_society(
            action="dispatch_delivery_watch_delivery_verify",
            receipt=forged)
        self.assertFalse(ver["verified"])
        joined = " ".join(ver["problems"])
        for frag in ("without an injected sender",
                     "dry-run claimed sent",
                     "suppressed duplicate",
                     "failed send claimed sent",
                     "clean delivery watch",
                     "severity escalation",
                     "due_not_sent_present",
                     "dirty does not re-derive",
                     "totals do not re-derive",
                     "dedupe_key does not re-derive",
                     "forged", "fixture claimed as live",
                     "inline payload"):
            self.assertIn(frag, joined, frag)
        self.assertNotIn("anu@example.com", str(ver))

    def test_plain_words_status_and_secret(self):
        out = agent_society(
            query="deliver delivery watch",
            watch_receipt=_delivery_watch_dirty(),
            lane="society", recipient="anu@example.com")
        self.assertEqual(
            out["action"],
            "dispatch_delivery_watch_delivery")
        status = agent_society()
        for act in ("dispatch_delivery_watch_delivery",
                    "dispatch_delivery_watch_delivery_verify"):
            self.assertIn(act, status["actions"])
        secret = "ghp_" + "A" * 24
        bad = _deliver_watch(_delivery_watch_dirty(),
                             lane=secret)
        self.assertFalse(bad["ok"])
        self.assertNotIn(secret, str(bad))



if __name__ == "__main__":
    unittest.main()
