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

    def test_corpus_heldout_fixture_never_live(self):
        out = universal_devon(action="corpus", corpus=[
            {"id": "h1", "split": "heldout", "fixture": True,
             "source": "breaker", "provenance": "seeded",
             "covered_by": "alpha"},
            {"id": "h2", "split": "heldout", "fixture": False,
             "source": "live", "provenance": "task-1",
             "gap": "missing"}])
        self.assertEqual(out["heldout"], 2)
        self.assertEqual(out["fixture_entries"], 1)
        self.assertEqual(out["live_entries"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        self.assertEqual(out["silent_skips"], 0)
        self.assertTrue(out["all_entries_accounted"])

    def test_corpus_invalid_named_not_dropped(self):
        out = universal_devon(action="corpus", corpus=[
            {"id": "a", "split": "heldout", "fixture": "yes"},
            {"id": "a", "split": "bogus", "fixture": True,
             "source": "s", "provenance": "p"}])
        self.assertEqual(out["total"], 2)
        self.assertEqual(out["invalid_entries"], 2)
        probs = [p for e in out["entries"] for p in e["problems"]]
        self.assertIn("duplicate_id", probs)
        self.assertIn("fixture_strict_bool_required", probs)
        self.assertEqual(out["silent_skips"], 0)

    def test_audit_recounts_silent_skips(self):
        cov = universal_devon(action="coverage", scenarios=[
            {"id": "a", "covered_by": "alpha"}, {"id": "b"}])
        forged = dict(cov, total=5)
        out = universal_devon(action="audit", receipts=[cov, forged])
        self.assertGreaterEqual(out["silent_skips_recounted"], 3)
        self.assertGreater(out["critical_count"], 0)

    def test_audit_clean_and_watch_no_change(self):
        cov = universal_devon(action="coverage", scenarios=[
            {"id": "a", "covered_by": "alpha"}])
        out = universal_devon(action="watch", receipts=[cov])
        self.assertEqual(out["events"], ["no_change"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["thresholds_caller_tunable"])

    def test_watch_dirty_events(self):
        out = universal_devon(action="watch", receipts=[
            {"kind": "scenario_coverage", "total": 3, "covered": 1,
             "gaps_named": 1, "silent_skips": 0,
             "fixture": True, "live": True}])
        self.assertIn("silent_skips_recounted_nonzero", out["events"])
        self.assertIn("critical_receipts_present", out["events"])

    def test_corpus_plain_words_and_cap(self):
        out = universal_devon(query="held out corpus please", corpus=[
            {"id": "a", "split": "dev", "fixture": True,
             "source": "s", "provenance": "p", "covered_by": "x"}])
        self.assertEqual(out["action"], "corpus")
        big = universal_devon(action="audit",
                              receipts=[{}] * 201)
        self.assertFalse(big["ok"])

    def test_deliver_plan_only_no_sender(self):
        cov = universal_devon(action="coverage", scenarios=[
            {"id": "a", "covered_by": "alpha"}])
        out = universal_devon(action="deliver", receipts=[cov],
                              authorize=True)
        self.assertTrue(out["plan_only"])
        self.assertEqual(out["reason"], "no_sender_injected_plan_only")
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertEqual(out["envelope"]["inline_receipts"], [])
        self.assertTrue(universal_devon(
            action="deliver_verify", receipt=out)["valid"])

    def test_deliver_injected_sender_strict_bool(self):
        cov = universal_devon(action="coverage", scenarios=[
            {"id": "a", "covered_by": "alpha"}])
        calls = []
        out = universal_devon(action="deliver", receipts=[cov],
                              sender=lambda e: calls.append(e) or "ok",
                              authorize=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["sent_to_injected_sender"])
        self.assertFalse(out["external_send_claimed"])
        loose = universal_devon(action="deliver", receipts=[cov],
                                sender=lambda e: calls.append(e),
                                authorize=1)
        self.assertTrue(loose["plan_only"])
        self.assertEqual(len(calls), 1)

    def test_deliver_dirty_advisory_never_gate(self):
        out = universal_devon(action="deliver", receipts=[
            {"kind": "scenario_coverage", "total": 3, "covered": 1,
             "gaps_named": 1, "silent_skips": 0,
             "fixture": True, "live": True}], authorize=True)
        self.assertIn("critical_receipts_present",
                      out["envelope"]["events"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixed_claimed"])

    def test_deliver_verify_forgery_refused(self):
        cov = universal_devon(action="coverage", scenarios=[
            {"id": "a", "covered_by": "alpha"}])
        out = universal_devon(action="deliver", receipts=[cov])
        forged = dict(out, external_send_claimed=True,
                      fixed_claimed=True)
        bad = universal_devon(action="deliver_verify", receipt=forged)
        self.assertFalse(bad["valid"])
        self.assertIn("external_send_claimed_forged", bad["critical"])

    def test_deliver_plain_words(self):
        cov = universal_devon(action="coverage", scenarios=[
            {"id": "a", "covered_by": "alpha"}])
        out = universal_devon(
            query="deliver the universal devon watch summary",
            receipts=[cov])
        self.assertEqual(out["action"], "deliver")
        self.assertTrue(out["plan_only"])

    def _delivery(self):
        cov = universal_devon(action="coverage", scenarios=[
            {"id": "a", "covered_by": "alpha"}])
        return universal_devon(action="deliver", receipts=[cov])

    def test_delivery_audit_recount_clean(self):
        out = universal_devon(action="delivery_audit",
                              receipts=[self._delivery()])
        self.assertEqual(out["sent_recounted"], 0)
        self.assertEqual(out["plan_only_recounted"], 1)
        self.assertEqual(out["critical_count"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])

    def test_delivery_audit_forgery_and_key_mismatch(self):
        forged = dict(self._delivery(), fixed_claimed=True,
                      gating_authorized=True)
        out = universal_devon(action="delivery_audit",
                              receipts=[forged])
        self.assertIn("delivery_0_fixed_claimed_forged",
                      out["critical"])
        self.assertIn("delivery_0_gating_authorized_forged",
                      out["critical"])

    def test_delivery_audit_duplicates_and_null_totals(self):
        d = self._delivery()
        out = universal_devon(action="delivery_audit",
                              receipts=[d, d])
        self.assertEqual(out["duplicate_delivery_keys"], 1)
        empty = universal_devon(action="delivery_audit", receipts=[])
        self.assertIsNone(empty["events_total"])
        self.assertIsNone(empty["critical_total"])

    def test_delivery_watch_sealed_zero(self):
        out = universal_devon(action="delivery_watch",
                              receipts=[self._delivery()])
        self.assertEqual(out["events"], ["no_change"])
        self.assertFalse(out["thresholds_caller_tunable"])
        self.assertFalse(out["fixed_claimed"])

    def test_delivery_audit_plain_words(self):
        out = universal_devon(
            query="audit the universal devon delivery",
            receipts=[self._delivery()])
        self.assertEqual(out["action"], "delivery_audit")
        out2 = universal_devon(
            query="watch the universal devon delivery",
            receipts=[self._delivery()])
        self.assertEqual(out2["action"], "delivery_watch")

    def test_deliver_delivery_plan_only(self):
        out = universal_devon(action="deliver_delivery",
                              receipts=[self._delivery()])
        self.assertTrue(out["plan_only"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertEqual(out["envelope"]["inline_receipts"], [])

    def test_deliver_delivery_injected_sender_once(self):
        calls = []
        out = universal_devon(
            action="deliver_delivery", receipts=[self._delivery()],
            sender=lambda e: calls.append(e) or "ok", authorize=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["sent_to_injected_sender"])
        self.assertFalse(out["external_send_claimed"])

    def test_deliver_delivery_non_true_authorize_plan_only(self):
        calls = []
        out = universal_devon(
            action="deliver_delivery", receipts=[self._delivery()],
            sender=lambda e: calls.append(e), authorize=1)
        self.assertEqual(calls, [])
        self.assertTrue(out["plan_only"])

    def test_deliver_delivery_verify_and_forgery(self):
        out = universal_devon(action="deliver_delivery",
                              receipts=[self._delivery()])
        v = universal_devon(action="deliver_delivery_verify",
                            receipt=out)
        self.assertTrue(v["valid"])
        forged = dict(out, fixed_claimed=True,
                      external_send_claimed=True)
        v2 = universal_devon(action="deliver_delivery_verify",
                             receipt=forged)
        self.assertFalse(v2["valid"])
        self.assertIn("fixed_claimed_forged", v2["critical"])

    def test_deliver_delivery_plain_words_dirty_advisory(self):
        d = self._delivery()
        out = universal_devon(
            query="deliver the universal devon delivery watch",
            receipts=[d, d])
        self.assertEqual(out["action"], "deliver_delivery")
        self.assertIn("duplicate_delivery_keys_present",
                      out["envelope"]["events"])
        self.assertFalse(out["gating_authorized"])


    def _delivery_delivery(self):
        return universal_devon(action="deliver_delivery",
                               receipts=[self._delivery()])

    def test_delivery_delivery_audit_recount_clean(self):
        out = universal_devon(action="delivery_delivery_audit",
                              receipts=[self._delivery_delivery()])
        self.assertEqual(out["sent_recounted"], 0)
        self.assertEqual(out["plan_only_recounted"], 1)
        self.assertEqual(out["critical_count"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])

    def test_delivery_delivery_audit_forgery(self):
        forged = dict(self._delivery_delivery(), fixed_claimed=True,
                      external_send_claimed=True)
        out = universal_devon(action="delivery_delivery_audit",
                              receipts=[forged])
        self.assertIn("delivery_0_fixed_claimed_forged",
                      out["critical"])
        self.assertIn("delivery_0_external_send_claimed_forged",
                      out["critical"])

    def test_delivery_delivery_audit_duplicates_null_totals(self):
        d = self._delivery_delivery()
        out = universal_devon(action="delivery_delivery_audit",
                              receipts=[d, d])
        self.assertEqual(out["duplicate_delivery_keys"], 1)
        empty = universal_devon(action="delivery_delivery_audit",
                                receipts=[])
        self.assertIsNone(empty["events_total"])
        self.assertIsNone(empty["critical_total"])

    def test_delivery_delivery_watch_sealed_zero(self):
        out = universal_devon(action="delivery_delivery_watch",
                              receipts=[self._delivery_delivery()])
        self.assertEqual(out["events"], ["no_change"])
        self.assertFalse(out["thresholds_caller_tunable"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])

    def test_delivery_delivery_audit_plain_words(self):
        out = universal_devon(
            query="audit the universal devon delivery delivery",
            receipts=[self._delivery_delivery()])
        self.assertEqual(out["action"], "delivery_delivery_audit")
        out2 = universal_devon(
            query="watch the universal devon delivery delivery",
            receipts=[self._delivery_delivery()])
        self.assertEqual(out2["action"], "delivery_delivery_watch")


    def _delivery_delivery_delivery(self):
        return universal_devon(
            action="deliver_delivery_delivery",
            receipts=[self._delivery_delivery()])

    def test_deliver_delivery_delivery_plan_only(self):
        out = self._delivery_delivery_delivery()
        self.assertTrue(out["plan_only"])
        self.assertEqual(out["reason"],
                         "authorize_not_strict_true_plan_only")
        no_sender = universal_devon(
            action="deliver_delivery_delivery",
            receipts=[self._delivery_delivery()], authorize=True)
        self.assertTrue(no_sender["plan_only"])
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected_plan_only")
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertEqual(out["envelope"]["inline_receipts"], [])
        self.assertTrue(out["envelope"]["summary_only"])
        self.assertTrue(out["envelope"]["audit_hash"])
        self.assertTrue(out["envelope"]["watch_hash"])
        bad = universal_devon(
            action="deliver_delivery_delivery",
            receipts=[self._delivery_delivery()],
            sender="not-callable", authorize=True)
        self.assertTrue(bad["plan_only"])
        self.assertEqual(bad["reason"],
                         "sender_not_callable_plan_only")

    def test_deliver_delivery_delivery_injected_sender_once(self):
        calls = []
        out = universal_devon(
            action="deliver_delivery_delivery",
            receipts=[self._delivery_delivery()],
            sender=lambda e: calls.append(e) or "ok",
            authorize=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["sent_to_injected_sender"])
        self.assertFalse(out["plan_only"])
        self.assertTrue(out["sender_result_hash"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertEqual(calls[0]["delivery_key"],
                         out["delivery_key"])

    def test_deliver_delivery_delivery_non_true_authorize(self):
        for authorize in (1, "true", None):
            calls = []
            out = universal_devon(
                action="deliver_delivery_delivery",
                receipts=[self._delivery_delivery()],
                sender=lambda e: calls.append(e),
                authorize=authorize)
            self.assertEqual(calls, [])
            self.assertTrue(out["plan_only"])
            self.assertEqual(
                out["reason"],
                "authorize_not_strict_true_plan_only")

    def test_deliver_delivery_delivery_verify_and_forgery(self):
        out = self._delivery_delivery_delivery()
        v = universal_devon(
            action="deliver_delivery_delivery_verify", receipt=out)
        self.assertTrue(v["valid"], v)
        self.assertFalse(v["fixed_claimed"])
        self.assertFalse(v["gating_authorized"])
        forged = dict(out, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      sender_result_hash="x")
        v2 = universal_devon(
            action="deliver_delivery_delivery_verify",
            receipt=forged)
        self.assertFalse(v2["valid"])
        for name in ("fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "plan_only_with_sender_hash"):
            self.assertIn(name, v2["critical"])
        env = dict(out["envelope"], inline_receipts=[{"x": 1}])
        v3 = universal_devon(
            action="deliver_delivery_delivery_verify",
            receipt=dict(out, envelope=env))
        self.assertIn("inline_receipts_present", v3["critical"])
        self.assertIn("delivery_key_mismatch", v3["critical"])
        sent = universal_devon(
            action="deliver_delivery_delivery",
            receipts=[self._delivery_delivery()],
            sender=lambda e: "ok", authorize=True)
        v4 = universal_devon(
            action="deliver_delivery_delivery_verify",
            receipt=dict(sent, sender_result_hash=None))
        self.assertIn("sent_without_sender_hash", v4["critical"])

    def test_deliver_delivery_delivery_plain_words_dirty(self):
        d = self._delivery_delivery()
        out = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery watch",
            receipts=[d, d])
        self.assertEqual(out["action"],
                         "deliver_delivery_delivery")
        self.assertIn("duplicate_delivery_keys_present",
                      out["envelope"]["events"])
        self.assertTrue(out["plan_only"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixed_claimed"])


    def test_ddd_audit_recount_sent_plan_totals_present(self):
        plan = self._delivery_delivery_delivery()
        dd = self._delivery_delivery()
        sent = universal_devon(
            action="deliver_delivery_delivery",
            receipts=[dd, dd],
            sender=lambda e: "ok", authorize=True)
        out = universal_devon(
            action="delivery_delivery_delivery_audit",
            receipts=[plan, sent])
        self.assertEqual(out["kind"],
                         "universal_devon_delivery_delivery_"
                         "delivery_audit")
        self.assertEqual(out["deliveries"], 2)
        self.assertEqual(out["sent_recounted"], 1)
        self.assertEqual(out["plan_only_recounted"], 1)
        self.assertEqual(out["unknown_recounted"], 0)
        self.assertEqual(out["critical_count"], 0, out)
        self.assertEqual(out["events_total"], 3)
        self.assertEqual(out["critical_total"], 1)
        self.assertTrue(out["receipt_hash"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixture_counts_as_live"])
        self.assertFalse(out["live"])
        self.assertFalse(out["fixture"])

    def test_ddd_audit_forgery_hash_and_sender_hash_flags(self):
        plan = self._delivery_delivery_delivery()
        sent = universal_devon(
            action="deliver_delivery_delivery",
            receipts=[self._delivery_delivery()],
            sender=lambda e: "ok", authorize=True)
        forged = dict(plan, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True,
                      sender_result_hash="x")
        sent_no_hash = dict(sent, sender_result_hash=None)
        out = universal_devon(
            action="delivery_delivery_delivery_audit",
            receipts=[forged, sent_no_hash, {}])
        self.assertEqual(out["unknown_recounted"], 1)
        for name in ("delivery_0_fixed_claimed_forged",
                     "delivery_0_external_send_claimed_forged",
                     "delivery_0_gating_authorized_forged",
                     "delivery_0_fixture_counts_as_live_forged",
                     "delivery_0_fixture_claimed_live",
                     "delivery_0_plan_only_with_sender_hash",
                     "delivery_0_hash_mismatch",
                     "delivery_1_sent_without_sender_hash",
                     "delivery_2_sent_state_unknown",
                     "delivery_2_envelope_missing"):
            self.assertIn(name, out["critical"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["external_send_claimed"])

    def test_ddd_audit_key_mismatch_dupes_null_totals(self):
        d = self._delivery_delivery_delivery()
        env = dict(d["envelope"], critical_count=99)
        out = universal_devon(
            action="delivery_delivery_delivery_audit",
            receipts=[dict(d, envelope=env,
                           delivery_key="tampered")])
        self.assertIn("delivery_0_delivery_key_mismatch",
                      out["critical"])
        self.assertIn("delivery_0_delivery_key_receipt_mismatch",
                      out["critical"])
        dup = universal_devon(
            action="delivery_delivery_delivery_audit",
            receipts=[d, d])
        self.assertEqual(dup["duplicate_delivery_keys"], 1)
        self.assertIn("duplicate_delivery_keys_present",
                      dup["critical"])
        for rows in ([], [{}]):
            empty = universal_devon(
                action="delivery_delivery_delivery_audit",
                receipts=rows)
            self.assertIsNone(empty["events_total"])
            self.assertIsNone(empty["critical_total"])

    def test_ddd_watch_sealed_zero_closed_events(self):
        d = self._delivery_delivery_delivery()
        clean = universal_devon(
            action="delivery_delivery_delivery_watch",
            receipts=[d])
        self.assertEqual(clean["events"], ["no_change"])
        self.assertEqual(clean["thresholds"],
                         {"critical": 0,
                          "duplicate_delivery_keys": 0})
        self.assertFalse(clean["thresholds_caller_tunable"])
        self.assertEqual(clean["unknown_recounted"], 0)
        dirty = universal_devon(
            action="delivery_delivery_delivery_watch",
            receipts=[d, d, {}])
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        self.assertTrue(set(dirty["events"]) <= closed)
        self.assertIn("duplicate_delivery_keys_present",
                      dirty["events"])
        self.assertIn("delivery_sent_state_unknown",
                      dirty["events"])
        self.assertEqual(dirty["unknown_recounted"], 1)
        for out in (clean, dirty):
            self.assertFalse(out["external_send_claimed"])
            self.assertFalse(out["fixed_claimed"])
            self.assertFalse(out["gating_authorized"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertTrue(out["audit_hash"])
            self.assertTrue(out["receipt_hash"])

    def test_ddd_audit_watch_plain_words(self):
        d = self._delivery_delivery_delivery()
        out = universal_devon(
            query="audit the universal devon delivery "
                  "delivery delivery",
            receipts=[d])
        self.assertEqual(out["action"],
                         "delivery_delivery_delivery_audit")
        out2 = universal_devon(
            query="watch the universal devon delivery "
                  "delivery delivery",
            receipts=[d])
        self.assertEqual(out2["action"],
                         "delivery_delivery_delivery_watch")
        self.assertEqual(out2["events"], ["no_change"])
        out3 = universal_devon(
            query="audit the universal devon delivery delivery",
            receipts=[self._delivery_delivery()])
        self.assertEqual(out3["action"],
                         "delivery_delivery_audit")


    def _delivery_delivery_delivery_delivery(self):
        return universal_devon(
            action="deliver_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery()])

    def test_dddd_plan_only_named_reasons(self):
        out = self._delivery_delivery_delivery_delivery()
        self.assertTrue(out["plan_only"])
        self.assertEqual(out["reason"],
                         "authorize_not_strict_true_plan_only")
        self.assertEqual(
            out["kind"],
            "universal_devon_delivery_delivery_delivery_delivery")
        no_sender = universal_devon(
            action="deliver_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery()],
            authorize=True)
        self.assertTrue(no_sender["plan_only"])
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected_plan_only")
        bad = universal_devon(
            action="deliver_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery()],
            sender="not-callable", authorize=True)
        self.assertTrue(bad["plan_only"])
        self.assertEqual(bad["reason"],
                         "sender_not_callable_plan_only")
        for row in (out, no_sender, bad):
            self.assertFalse(row["external_send_claimed"])
            self.assertFalse(row["fixed_claimed"])
            self.assertFalse(row["gating_authorized"])
            self.assertFalse(row["fixture_counts_as_live"])
            self.assertEqual(row["envelope"]["inline_receipts"], [])
            self.assertTrue(row["envelope"]["summary_only"])
            self.assertTrue(row["envelope"]["audit_hash"])
            self.assertTrue(row["envelope"]["watch_hash"])

    def test_dddd_injected_sender_once_summary_only(self):
        calls = []
        out = universal_devon(
            action="deliver_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery()],
            sender=lambda e: calls.append(e) or "ok",
            authorize=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["sent_to_injected_sender"])
        self.assertFalse(out["plan_only"])
        self.assertEqual(out["reason"],
                         "injected_sender_called_once")
        self.assertTrue(out["sender_result_hash"])
        self.assertEqual(calls[0]["delivery_key"],
                         out["delivery_key"])
        self.assertEqual(calls[0]["inline_receipts"], [])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])

    def test_dddd_non_true_authorize_never_sends(self):
        for authorize in (1, "true", None):
            calls = []
            out = universal_devon(
                action="deliver_delivery_delivery_delivery",
                receipts=[self._delivery_delivery_delivery()],
                sender=lambda e: calls.append(e),
                authorize=authorize)
            self.assertEqual(calls, [])
            self.assertTrue(out["plan_only"])
            self.assertEqual(
                out["reason"],
                "authorize_not_strict_true_plan_only")

    def test_dddd_verify_and_forgery(self):
        out = self._delivery_delivery_delivery_delivery()
        v = universal_devon(
            action="deliver_delivery_delivery_delivery_verify",
            receipt=out)
        self.assertTrue(v["valid"], v)
        self.assertFalse(v["external_send_claimed"])
        self.assertFalse(v["fixed_claimed"])
        self.assertFalse(v["gating_authorized"])
        forged = dict(out, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True,
                      sender_result_hash="x")
        v2 = universal_devon(
            action="deliver_delivery_delivery_delivery_verify",
            receipt=forged)
        self.assertFalse(v2["valid"])
        for name in ("fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "fixture_claimed_live",
                     "plan_only_with_sender_hash",
                     "receipt_hash_mismatch"):
            self.assertIn(name, v2["critical"])
        env = dict(out["envelope"], inline_receipts=[{"x": 1}])
        v3 = universal_devon(
            action="deliver_delivery_delivery_delivery_verify",
            receipt=dict(out, envelope=env))
        self.assertIn("inline_receipts_present", v3["critical"])
        self.assertIn("delivery_key_mismatch", v3["critical"])
        sent = universal_devon(
            action="deliver_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery()],
            sender=lambda e: "ok", authorize=True)
        v4 = universal_devon(
            action="deliver_delivery_delivery_delivery_verify",
            receipt=dict(sent, sender_result_hash=None))
        self.assertIn("sent_without_sender_hash", v4["critical"])

    def test_dddd_plain_words_dirty_advisory_not_gate(self):
        d = self._delivery_delivery_delivery()
        out = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery delivery watch",
            receipts=[d, d])
        self.assertEqual(out["action"],
                         "deliver_delivery_delivery_delivery")
        self.assertIn("duplicate_delivery_keys_present",
                      out["envelope"]["events"])
        self.assertTrue(out["plan_only"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["external_send_claimed"])
        lower = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery watch",
            receipts=[self._delivery_delivery()])
        self.assertEqual(lower["action"],
                         "deliver_delivery_delivery")


    def _delivery_delivery_delivery_delivery_delivery(self):
        return universal_devon(
            action="deliver_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery()])

    def test_ddddd_plan_only_named_reasons(self):
        out = self._delivery_delivery_delivery_delivery_delivery()
        self.assertTrue(out["plan_only"])
        self.assertEqual(out["reason"],
                         "authorize_not_strict_true_plan_only")
        self.assertEqual(
            out["kind"],
            "universal_devon_delivery_delivery_delivery_delivery_delivery")
        no_sender = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery()],
            authorize=True)
        self.assertTrue(no_sender["plan_only"])
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected_plan_only")
        bad = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery()],
            sender="not-callable", authorize=True)
        self.assertTrue(bad["plan_only"])
        self.assertEqual(bad["reason"],
                         "sender_not_callable_plan_only")
        for row in (out, no_sender, bad):
            self.assertFalse(row["external_send_claimed"])
            self.assertFalse(row["fixed_claimed"])
            self.assertFalse(row["gating_authorized"])
            self.assertFalse(row["fixture_counts_as_live"])
            self.assertEqual(row["envelope"]["inline_receipts"], [])
            self.assertTrue(row["envelope"]["summary_only"])
            self.assertTrue(row["envelope"]["audit_hash"])
            self.assertTrue(row["envelope"]["watch_hash"])

    def test_ddddd_injected_sender_once_summary_only(self):
        calls = []
        out = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery()],
            sender=lambda e: calls.append(e) or "ok",
            authorize=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["sent_to_injected_sender"])
        self.assertFalse(out["plan_only"])
        self.assertEqual(out["reason"],
                         "injected_sender_called_once")
        self.assertTrue(out["sender_result_hash"])
        self.assertEqual(calls[0]["delivery_key"],
                         out["delivery_key"])
        self.assertEqual(calls[0]["inline_receipts"], [])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])

    def test_ddddd_non_true_authorize_never_sends(self):
        for authorize in (1, "true", None):
            calls = []
            out = universal_devon(
                action="deliver_delivery_delivery_delivery_delivery",
                receipts=[self._delivery_delivery_delivery_delivery()],
                sender=lambda e: calls.append(e),
                authorize=authorize)
            self.assertEqual(calls, [])
            self.assertTrue(out["plan_only"])
            self.assertEqual(
                out["reason"],
                "authorize_not_strict_true_plan_only")

    def test_ddddd_verify_and_forgery(self):
        out = self._delivery_delivery_delivery_delivery_delivery()
        v = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_verify",
            receipt=out)
        self.assertTrue(v["valid"], v)
        self.assertFalse(v["external_send_claimed"])
        self.assertFalse(v["fixed_claimed"])
        self.assertFalse(v["gating_authorized"])
        forged = dict(out, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True,
                      sender_result_hash="x")
        v2 = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_verify",
            receipt=forged)
        self.assertFalse(v2["valid"])
        for name in ("fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "fixture_claimed_live",
                     "plan_only_with_sender_hash",
                     "receipt_hash_mismatch"):
            self.assertIn(name, v2["critical"])
        env = dict(out["envelope"], inline_receipts=[{"x": 1}])
        v3 = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_verify",
            receipt=dict(out, envelope=env))
        self.assertIn("inline_receipts_present", v3["critical"])
        self.assertIn("delivery_key_mismatch", v3["critical"])
        sent = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery()],
            sender=lambda e: "ok", authorize=True)
        v4 = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_verify",
            receipt=dict(sent, sender_result_hash=None))
        self.assertIn("sent_without_sender_hash", v4["critical"])

    def test_ddddd_plain_words_dirty_advisory_not_gate(self):
        d = self._delivery_delivery_delivery_delivery()
        out = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery delivery delivery watch",
            receipts=[d, d])
        self.assertEqual(out["action"],
                         "deliver_delivery_delivery_delivery_delivery")
        self.assertIn("duplicate_delivery_keys_present",
                      out["envelope"]["events"])
        self.assertTrue(out["plan_only"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["external_send_claimed"])
        lower = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery delivery watch",
            receipts=[self._delivery_delivery_delivery()])
        self.assertEqual(lower["action"],
                         "deliver_delivery_delivery_delivery")

    def _delivery_delivery_delivery_delivery_delivery_delivery(self):
        return universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery_delivery()])

    def test_dddddd_plan_only_named_reasons(self):
        out = self._delivery_delivery_delivery_delivery_delivery_delivery()
        self.assertTrue(out["plan_only"])
        self.assertEqual(out["reason"],
                         "authorize_not_strict_true_plan_only")
        self.assertEqual(
            out["kind"],
            "universal_devon_delivery_delivery_delivery_delivery_"
                 "delivery_delivery")
        no_sender = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery_delivery()],
            authorize=True)
        self.assertTrue(no_sender["plan_only"])
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected_plan_only")
        bad = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery_delivery()],
            sender="not-callable", authorize=True)
        self.assertTrue(bad["plan_only"])
        self.assertEqual(bad["reason"],
                         "sender_not_callable_plan_only")
        for row in (out, no_sender, bad):
            self.assertFalse(row["external_send_claimed"])
            self.assertFalse(row["fixed_claimed"])
            self.assertFalse(row["gating_authorized"])
            self.assertFalse(row["fixture_counts_as_live"])
            self.assertEqual(row["envelope"]["inline_receipts"], [])
            self.assertTrue(row["envelope"]["summary_only"])
            self.assertTrue(row["envelope"]["audit_hash"])
            self.assertTrue(row["envelope"]["watch_hash"])

    def test_dddddd_injected_sender_once_summary_only(self):
        calls = []
        out = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery_delivery()],
            sender=lambda e: calls.append(e) or "ok",
            authorize=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["sent_to_injected_sender"])
        self.assertFalse(out["plan_only"])
        self.assertEqual(out["reason"],
                         "injected_sender_called_once")
        self.assertTrue(out["sender_result_hash"])
        self.assertEqual(calls[0]["delivery_key"],
                         out["delivery_key"])
        self.assertEqual(calls[0]["inline_receipts"], [])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])

    def test_dddddd_non_true_authorize_never_sends(self):
        for authorize in (1, "true", None):
            calls = []
            out = universal_devon(
                action="deliver_delivery_delivery_delivery_delivery_delivery",
                receipts=[self._delivery_delivery_delivery_delivery_delivery(
                    )],
                sender=lambda e: calls.append(e),
                authorize=authorize)
            self.assertEqual(calls, [])
            self.assertTrue(out["plan_only"])
            self.assertEqual(
                out["reason"],
                "authorize_not_strict_true_plan_only")

    def test_dddddd_verify_and_forgery(self):
        out = self._delivery_delivery_delivery_delivery_delivery_delivery()
        v = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_"
                 "delivery_verify",
            receipt=out)
        self.assertTrue(v["valid"], v)
        self.assertFalse(v["external_send_claimed"])
        self.assertFalse(v["fixed_claimed"])
        self.assertFalse(v["gating_authorized"])
        forged = dict(out, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True,
                      sender_result_hash="x")
        v2 = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_"
                 "delivery_verify",
            receipt=forged)
        self.assertFalse(v2["valid"])
        for name in ("fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "fixture_claimed_live",
                     "plan_only_with_sender_hash",
                     "receipt_hash_mismatch"):
            self.assertIn(name, v2["critical"])
        env = dict(out["envelope"], inline_receipts=[{"x": 1}])
        v3 = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_"
                 "delivery_verify",
            receipt=dict(out, envelope=env))
        self.assertIn("inline_receipts_present", v3["critical"])
        self.assertIn("delivery_key_mismatch", v3["critical"])
        sent = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery_delivery()],
            sender=lambda e: "ok", authorize=True)
        v4 = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_"
                 "delivery_verify",
            receipt=dict(sent, sender_result_hash=None))
        self.assertIn("sent_without_sender_hash", v4["critical"])

    def test_dddddd_plain_words_dirty_advisory_not_gate(self):
        d = self._delivery_delivery_delivery_delivery_delivery()
        out = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery delivery delivery delivery watch",
            receipts=[d, d])
        self.assertEqual(out["action"],
                         "deliver_delivery_delivery_delivery_"
                              "delivery_delivery")
        self.assertIn("duplicate_delivery_keys_present",
                      out["envelope"]["events"])
        self.assertTrue(out["plan_only"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["external_send_claimed"])
        lower = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery delivery delivery watch",
            receipts=[self._delivery_delivery_delivery_delivery()])
        self.assertEqual(lower["action"],
                         "deliver_delivery_delivery_delivery_delivery")

    def test_dddddd_invariants_secret_cap_birth(self):
        out = self._delivery_delivery_delivery_delivery_delivery_delivery()
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        secret = "supersecretvalue123"
        refused = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_delivery",
            receipts=[{"note": "api_key='" + secret + "'"}])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")
        self.assertNotIn(secret, str(refused))
        capped = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_delivery",
            receipts=[{} for _ in range(201)])
        self.assertFalse(capped["ok"])
        self.assertIn("receipts cap 200", capped["error"])
        birth = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(birth["provisional"])
        self.assertFalse(birth["proven_on_live_task"])
        self.assertFalse(birth["fixture_counts_as_live"])
        self.assertEqual(birth["silent_skips"], 0)


    def test_dddd_audit_recount_sent_vs_plan_only(self):
        plan = self._delivery_delivery_delivery_delivery()
        inner = self._delivery_delivery_delivery()
        sent = universal_devon(
            action="deliver_delivery_delivery_delivery",
            receipts=[inner, inner],
            sender=lambda e: "ok", authorize=True)
        out = universal_devon(
            action="delivery_delivery_delivery_delivery_audit",
            receipts=[plan, sent])
        self.assertEqual(out["kind"],
                         "universal_devon_delivery_delivery_"
                         "delivery_delivery_audit")
        self.assertEqual(out["deliveries"], 2)
        self.assertEqual(out["sent_recounted"], 1)
        self.assertEqual(out["plan_only_recounted"], 1)
        self.assertEqual(out["unknown_recounted"], 0)
        self.assertEqual(out["critical"], [])
        self.assertIsNotNone(out["events_total"])
        self.assertIsNotNone(out["critical_total"])
        self.assertTrue(out["receipt_hash"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixture_counts_as_live"])

    def test_dddd_audit_forged_unknown_hash_flags(self):
        plan = self._delivery_delivery_delivery_delivery()
        forged = dict(plan, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True,
                      sender_result_hash="x")
        sent = universal_devon(
            action="deliver_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery()],
            sender=lambda e: "ok", authorize=True)
        sent_no_hash = dict(sent, sender_result_hash=None)
        out = universal_devon(
            action="delivery_delivery_delivery_delivery_audit",
            receipts=[forged, sent_no_hash, {}])
        self.assertEqual(out["unknown_recounted"], 1)
        for name in ("delivery_0_fixed_claimed_forged",
                     "delivery_0_external_send_claimed_forged",
                     "delivery_0_gating_authorized_forged",
                     "delivery_0_fixture_counts_as_live_forged",
                     "delivery_0_fixture_claimed_live",
                     "delivery_0_plan_only_with_sender_hash",
                     "delivery_0_hash_mismatch",
                     "delivery_1_sent_without_sender_hash",
                     "delivery_2_sent_state_unknown",
                     "delivery_2_envelope_missing"):
            self.assertIn(name, out["critical"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["external_send_claimed"])

    def test_dddd_audit_key_mismatch_dupes_null_totals(self):
        d = self._delivery_delivery_delivery_delivery()
        env = dict(d["envelope"], critical_count=99)
        out = universal_devon(
            action="delivery_delivery_delivery_delivery_audit",
            receipts=[dict(d, envelope=env,
                           delivery_key="tampered")])
        self.assertIn("delivery_0_delivery_key_mismatch",
                      out["critical"])
        self.assertIn("delivery_0_delivery_key_receipt_mismatch",
                      out["critical"])
        dup = universal_devon(
            action="delivery_delivery_delivery_delivery_audit",
            receipts=[d, d])
        self.assertEqual(dup["duplicate_delivery_keys"], 1)
        self.assertIn("duplicate_delivery_keys_present",
                      dup["critical"])
        for rows in ([], [{}]):
            empty = universal_devon(
                action="delivery_delivery_delivery_delivery_audit",
                receipts=rows)
            self.assertIsNone(empty["events_total"])
            self.assertIsNone(empty["critical_total"])

    def test_dddd_watch_sealed_zero_closed_events(self):
        d = self._delivery_delivery_delivery_delivery()
        clean = universal_devon(
            action="delivery_delivery_delivery_delivery_watch",
            receipts=[d])
        self.assertEqual(clean["kind"],
                         "universal_devon_delivery_delivery_"
                         "delivery_delivery_watch")
        self.assertEqual(clean["events"], ["no_change"])
        self.assertEqual(clean["thresholds"],
                         {"critical": 0,
                          "duplicate_delivery_keys": 0})
        self.assertFalse(clean["thresholds_caller_tunable"])
        self.assertEqual(clean["unknown_recounted"], 0)
        self.assertEqual(clean["plan_only_recounted"], 1)
        dirty = universal_devon(
            action="delivery_delivery_delivery_delivery_watch",
            receipts=[d, d, {}])
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        self.assertTrue(set(dirty["events"]) <= closed)
        self.assertIn("duplicate_delivery_keys_present",
                      dirty["events"])
        self.assertIn("delivery_sent_state_unknown",
                      dirty["events"])
        self.assertEqual(dirty["unknown_recounted"], 1)
        for out in (clean, dirty):
            self.assertFalse(out["external_send_claimed"])
            self.assertFalse(out["fixed_claimed"])
            self.assertFalse(out["gating_authorized"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertTrue(out["audit_hash"])
            self.assertTrue(out["receipt_hash"])

    def test_dddd_audit_watch_plain_words(self):
        d = self._delivery_delivery_delivery_delivery()
        out = universal_devon(
            query="audit the universal devon delivery "
                  "delivery delivery delivery",
            receipts=[d])
        self.assertEqual(
            out["action"],
            "delivery_delivery_delivery_delivery_audit")
        out2 = universal_devon(
            query="watch the universal devon delivery "
                  "delivery delivery delivery",
            receipts=[d])
        self.assertEqual(
            out2["action"],
            "delivery_delivery_delivery_delivery_watch")
        self.assertEqual(out2["events"], ["no_change"])
        out3 = universal_devon(
            query="audit the universal devon delivery "
                  "delivery delivery",
            receipts=[self._delivery_delivery_delivery()])
        self.assertEqual(out3["action"],
                         "delivery_delivery_delivery_audit")


    def test_ddddd_audit_recount_sent_vs_plan_only(self):
        plan = self._delivery_delivery_delivery_delivery_delivery()
        inner = self._delivery_delivery_delivery_delivery()
        sent = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery",
            receipts=[inner, inner],
            sender=lambda e: "ok", authorize=True)
        out = universal_devon(
            action="delivery_delivery_delivery_delivery_delivery_audit",
            receipts=[plan, sent])
        self.assertEqual(out["kind"],
                         "universal_devon_delivery_delivery_"
                         "delivery_delivery_delivery_audit")
        self.assertEqual(out["deliveries"], 2)
        self.assertEqual(out["sent_recounted"], 1)
        self.assertEqual(out["plan_only_recounted"], 1)
        self.assertEqual(out["unknown_recounted"], 0)
        self.assertEqual(out["critical"], [])
        self.assertIsNotNone(out["events_total"])
        self.assertIsNotNone(out["critical_total"])
        self.assertTrue(out["receipt_hash"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixture_counts_as_live"])

    def test_ddddd_audit_forged_unknown_hash_flags(self):
        plan = self._delivery_delivery_delivery_delivery_delivery()
        forged = dict(plan, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True,
                      sender_result_hash="x")
        sent = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery",
            receipts=[self._delivery_delivery_delivery_delivery()],
            sender=lambda e: "ok", authorize=True)
        sent_no_hash = dict(sent, sender_result_hash=None)
        out = universal_devon(
            action="delivery_delivery_delivery_delivery_delivery_audit",
            receipts=[forged, sent_no_hash, {}])
        self.assertEqual(out["unknown_recounted"], 1)
        for name in ("delivery_0_fixed_claimed_forged",
                     "delivery_0_external_send_claimed_forged",
                     "delivery_0_gating_authorized_forged",
                     "delivery_0_fixture_counts_as_live_forged",
                     "delivery_0_fixture_claimed_live",
                     "delivery_0_plan_only_with_sender_hash",
                     "delivery_0_hash_mismatch",
                     "delivery_1_sent_without_sender_hash",
                     "delivery_2_sent_state_unknown",
                     "delivery_2_envelope_missing"):
            self.assertIn(name, out["critical"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["external_send_claimed"])

    def test_ddddd_audit_key_mismatch_dupes_null_totals(self):
        d = self._delivery_delivery_delivery_delivery_delivery()
        env = dict(d["envelope"], critical_count=99)
        out = universal_devon(
            action="delivery_delivery_delivery_delivery_delivery_audit",
            receipts=[dict(d, envelope=env,
                           delivery_key="tampered")])
        self.assertIn("delivery_0_delivery_key_mismatch",
                      out["critical"])
        self.assertIn("delivery_0_delivery_key_receipt_mismatch",
                      out["critical"])
        dup = universal_devon(
            action="delivery_delivery_delivery_delivery_delivery_audit",
            receipts=[d, d])
        self.assertEqual(dup["duplicate_delivery_keys"], 1)
        self.assertIn("duplicate_delivery_keys_present",
                      dup["critical"])
        for rows in ([], [{}]):
            empty = universal_devon(
                action="delivery_delivery_delivery_delivery_delivery_audit",
                receipts=rows)
            self.assertIsNone(empty["events_total"])
            self.assertIsNone(empty["critical_total"])

    def test_ddddd_watch_sealed_zero_closed_events(self):
        d = self._delivery_delivery_delivery_delivery_delivery()
        clean = universal_devon(
            action="delivery_delivery_delivery_delivery_delivery_watch",
            receipts=[d])
        self.assertEqual(clean["kind"],
                         "universal_devon_delivery_delivery_"
                         "delivery_delivery_delivery_watch")
        self.assertEqual(clean["events"], ["no_change"])
        self.assertEqual(clean["thresholds"],
                         {"critical": 0,
                          "duplicate_delivery_keys": 0})
        self.assertFalse(clean["thresholds_caller_tunable"])
        self.assertEqual(clean["unknown_recounted"], 0)
        self.assertEqual(clean["plan_only_recounted"], 1)
        dirty = universal_devon(
            action="delivery_delivery_delivery_delivery_delivery_watch",
            receipts=[d, d, {}])
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        self.assertTrue(set(dirty["events"]) <= closed)
        self.assertIn("duplicate_delivery_keys_present",
                      dirty["events"])
        self.assertIn("delivery_sent_state_unknown",
                      dirty["events"])
        self.assertEqual(dirty["unknown_recounted"], 1)
        for out in (clean, dirty):
            self.assertFalse(out["external_send_claimed"])
            self.assertFalse(out["fixed_claimed"])
            self.assertFalse(out["gating_authorized"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertTrue(out["audit_hash"])
            self.assertTrue(out["receipt_hash"])

    def test_ddddd_audit_watch_plain_words(self):
        d = self._delivery_delivery_delivery_delivery_delivery()
        out = universal_devon(
            query="audit the universal devon delivery "
                  "delivery delivery delivery delivery",
            receipts=[d])
        self.assertEqual(out["action"], "delivery_delivery_delivery_delivery_delivery_audit")
        out2 = universal_devon(
            query="watch the universal devon delivery "
                  "delivery delivery delivery delivery",
            receipts=[d])
        self.assertEqual(out2["action"], "delivery_delivery_delivery_delivery_delivery_watch")
        self.assertEqual(out2["events"], ["no_change"])
        out3 = universal_devon(
            query="audit the universal devon delivery "
                  "delivery delivery delivery",
            receipts=[self._delivery_delivery_delivery_delivery()])
        self.assertEqual(out3["action"],
                         "delivery_delivery_delivery_delivery_audit")

    def test_dddddd_audit_recount_sent_vs_plan_only(self):
        plan = (
                self._delivery_delivery_delivery_delivery_delivery_delivery())
        inner = (
                self._delivery_delivery_delivery_delivery_delivery())
        sent = universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery"),
            receipts=[inner, inner],
            sender=lambda e: "ok", authorize=True)
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_audit"),
            receipts=[plan, sent])
        self.assertEqual(out["kind"],
                         "universal_devon_delivery_delivery_"
                         "delivery_delivery_delivery_delivery_audit")
        self.assertEqual(out["deliveries"], 2)
        self.assertEqual(out["sent_recounted"], 1)
        self.assertEqual(out["plan_only_recounted"], 1)
        self.assertEqual(out["unknown_recounted"], 0)
        self.assertEqual(out["critical"], [])
        self.assertIsNotNone(out["events_total"])
        self.assertIsNotNone(out["critical_total"])
        self.assertTrue(out["receipt_hash"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixture_counts_as_live"])

    def test_dddddd_audit_forged_unknown_hash_flags(self):
        plan = (
                self._delivery_delivery_delivery_delivery_delivery_delivery())
        forged = dict(plan, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True,
                      sender_result_hash="x")
        sent = universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery"),
            receipts=[
                self._delivery_delivery_delivery_delivery_delivery()],
            sender=lambda e: "ok", authorize=True)
        sent_no_hash = dict(sent, sender_result_hash=None)
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_audit"),
            receipts=[forged, sent_no_hash, {}])
        self.assertEqual(out["unknown_recounted"], 1)
        for name in ("delivery_0_fixed_claimed_forged",
                     "delivery_0_external_send_claimed_forged",
                     "delivery_0_gating_authorized_forged",
                     "delivery_0_fixture_counts_as_live_forged",
                     "delivery_0_fixture_claimed_live",
                     "delivery_0_plan_only_with_sender_hash",
                     "delivery_0_hash_mismatch",
                     "delivery_1_sent_without_sender_hash",
                     "delivery_2_sent_state_unknown",
                     "delivery_2_envelope_missing"):
            self.assertIn(name, out["critical"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["external_send_claimed"])

    def test_dddddd_audit_key_mismatch_dupes_null_totals(self):
        d = (
                self._delivery_delivery_delivery_delivery_delivery_delivery())
        env = dict(d["envelope"], critical_count=99)
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_audit"),
            receipts=[dict(d, envelope=env,
                           delivery_key="tampered")])
        self.assertIn("delivery_0_delivery_key_mismatch",
                      out["critical"])
        self.assertIn("delivery_0_delivery_key_receipt_mismatch",
                      out["critical"])
        dup = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_audit"),
            receipts=[d, d])
        self.assertEqual(dup["duplicate_delivery_keys"], 1)
        self.assertIn("duplicate_delivery_keys_present",
                      dup["critical"])
        for rows in ([], [{}]):
            empty = universal_devon(
                action=("delivery_delivery_delivery_delivery_d"
                        "elivery_delivery_audit"),
                receipts=rows)
            self.assertIsNone(empty["events_total"])
            self.assertIsNone(empty["critical_total"])

    def test_dddddd_watch_sealed_zero_closed_events(self):
        d = (
                self._delivery_delivery_delivery_delivery_delivery_delivery())
        clean = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_watch"),
            receipts=[d])
        self.assertEqual(clean["kind"],
                         "universal_devon_delivery_delivery_"
                         "delivery_delivery_delivery_delivery_watch")
        self.assertEqual(clean["events"], ["no_change"])
        self.assertEqual(clean["thresholds"],
                         {"critical": 0,
                          "duplicate_delivery_keys": 0})
        self.assertFalse(clean["thresholds_caller_tunable"])
        self.assertEqual(clean["unknown_recounted"], 0)
        self.assertEqual(clean["plan_only_recounted"], 1)
        dirty = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_watch"),
            receipts=[d, d, {}])
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        self.assertTrue(set(dirty["events"]) <= closed)
        self.assertIn("duplicate_delivery_keys_present",
                      dirty["events"])
        self.assertIn("delivery_sent_state_unknown",
                      dirty["events"])
        self.assertEqual(dirty["unknown_recounted"], 1)
        for out in (clean, dirty):
            self.assertFalse(out["external_send_claimed"])
            self.assertFalse(out["fixed_claimed"])
            self.assertFalse(out["gating_authorized"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertTrue(out["audit_hash"])
            self.assertTrue(out["receipt_hash"])

    def test_dddddd_audit_watch_plain_words(self):
        d = (
                self._delivery_delivery_delivery_delivery_delivery_delivery())
        out = universal_devon(
            query="audit the universal devon delivery "
                  "delivery delivery delivery delivery delivery",
            receipts=[d])
        self.assertEqual(out["action"],
                         "delivery_delivery_delivery_delivery_"
                         "delivery_delivery_audit")
        out2 = universal_devon(
            query="watch the universal devon delivery "
                  "delivery delivery delivery delivery delivery",
            receipts=[d])
        self.assertEqual(out2["action"],
                         "delivery_delivery_delivery_delivery_"
                         "delivery_delivery_watch")
        self.assertEqual(out2["events"], ["no_change"])
        out3 = universal_devon(
            query="audit the universal devon delivery "
                  "delivery delivery delivery",
            receipts=[self._delivery_delivery_delivery_delivery()])
        self.assertEqual(out3["action"],
                         "delivery_delivery_delivery_delivery_audit")

    def test_dddddd_audit_verify_and_forgery(self):
        d = (
                self._delivery_delivery_delivery_delivery_delivery_delivery())
        audit = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_audit"),
            receipts=[d])
        watch = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_watch"),
            receipts=[d])
        for rec in (audit, watch):
            out = universal_devon(
                action=("delivery_delivery_delivery_delivery_d"
                        "elivery_delivery_verify"),
                receipt=rec)
            self.assertTrue(out["valid"], out)
            self.assertEqual(out["critical"], [])
            self.assertTrue(out["hash_consistency_only"])
            self.assertFalse(out["external_send_claimed"])
            self.assertFalse(out["fixed_claimed"])
            self.assertFalse(out["gating_authorized"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertEqual(out["silent_skips"], 0)
        forged = dict(audit, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True)
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_verify"),
            receipt=forged)
        self.assertFalse(out["valid"])
        for name in ("receipt_hash_mismatch",
                     "fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "fixture_claimed_live"):
            self.assertIn(name, out["critical"])
        tampered = dict(watch, thresholds={"critical": 9},
                        thresholds_caller_tunable=True,
                        events=["made_up"], audit_hash=None)
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_verify"),
            receipt=tampered)
        self.assertFalse(out["valid"])
        for name in ("thresholds_not_sealed_zero",
                     "thresholds_caller_tunable_forged",
                     "events_not_closed_set",
                     "audit_hash_missing"):
            self.assertIn(name, out["critical"])
        plain = universal_devon(
            query="verify the universal devon delivery "
                  "delivery delivery delivery delivery delivery audit",
            receipt=audit)
        self.assertEqual(plain["action"],
                         "delivery_delivery_delivery_delivery_"
                         "delivery_delivery_verify")
        self.assertTrue(plain["valid"])

    def test_dddddd_audit_invariants_secret_cap_birth(self):
        d = (
                self._delivery_delivery_delivery_delivery_delivery_delivery())
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_audit"),
            receipts=[d])
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        secret = "supersecretvalue123"
        refused = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_audit"),
            receipts=[{"note": "api_key='" + secret + "'"}])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")
        self.assertNotIn(secret, str(refused))
        refused_v = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_verify"),
            receipt={"receipt_hash": "x",
                     "note": "api_key='" + secret + "'"})
        self.assertFalse(refused_v["ok"])
        self.assertNotIn(secret, str(refused_v))
        capped = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_watch"),
            receipts=[{} for _ in range(201)])
        self.assertFalse(capped["ok"])
        self.assertIn("receipts cap 200", capped["error"])
        birth = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(birth["provisional"])
        self.assertFalse(birth["proven_on_live_task"])
        self.assertFalse(birth["fixture_counts_as_live"])
        self.assertEqual(birth["silent_skips"], 0)


    def _delivery_delivery_delivery_delivery_delivery_delivery_delivery(self):
        return universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery_delivery"),
            receipts=[
            self._delivery_delivery_delivery_delivery_delivery_delivery()])

    def test_ddddddd_plan_only_named_reasons(self):
        out = (
        self._delivery_delivery_delivery_delivery_delivery_delivery_delivery())
        self.assertTrue(out["plan_only"])
        self.assertEqual(out["reason"],
                         "authorize_not_strict_true_plan_only")
        self.assertEqual(
            out["kind"],
            "universal_devon_delivery_delivery_delivery_delivery_"
                 "delivery_delivery_delivery")
        no_sender = universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery_delivery"),
            receipts=[
            self._delivery_delivery_delivery_delivery_delivery_delivery()],
            authorize=True)
        self.assertTrue(no_sender["plan_only"])
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected_plan_only")
        bad = universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery_delivery"),
            receipts=[
            self._delivery_delivery_delivery_delivery_delivery_delivery()],
            sender="not-callable", authorize=True)
        self.assertTrue(bad["plan_only"])
        self.assertEqual(bad["reason"],
                         "sender_not_callable_plan_only")
        for row in (out, no_sender, bad):
            self.assertFalse(row["external_send_claimed"])
            self.assertFalse(row["fixed_claimed"])
            self.assertFalse(row["gating_authorized"])
            self.assertFalse(row["fixture_counts_as_live"])
            self.assertEqual(row["envelope"]["inline_receipts"], [])
            self.assertTrue(row["envelope"]["summary_only"])
            self.assertTrue(row["envelope"]["audit_hash"])
            self.assertTrue(row["envelope"]["watch_hash"])

    def test_ddddddd_injected_sender_once_summary_only(self):
        calls = []
        out = universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery_delivery"),
            receipts=[
            self._delivery_delivery_delivery_delivery_delivery_delivery()],
            sender=lambda e: calls.append(e) or "ok",
            authorize=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["sent_to_injected_sender"])
        self.assertFalse(out["plan_only"])
        self.assertEqual(out["reason"],
                         "injected_sender_called_once")
        self.assertTrue(out["sender_result_hash"])
        self.assertEqual(calls[0]["delivery_key"],
                         out["delivery_key"])
        self.assertEqual(calls[0]["inline_receipts"], [])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])

    def test_ddddddd_non_true_authorize_never_sends(self):
        for authorize in (1, "true", None):
            calls = []
            out = universal_devon(
                action=("deliver_delivery_delivery_delivery_de"
                        "livery_delivery_delivery"),
                receipts=[
            self._delivery_delivery_delivery_delivery_delivery_delivery()],
                sender=lambda e: calls.append(e),
                authorize=authorize)
            self.assertEqual(calls, [])
            self.assertTrue(out["plan_only"])
            self.assertEqual(
                out["reason"],
                "authorize_not_strict_true_plan_only")

    def test_ddddddd_verify_and_forgery(self):
        out = (
        self._delivery_delivery_delivery_delivery_delivery_delivery_delivery())
        v = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_"
                 "delivery_delivery_verify",
            receipt=out)
        self.assertTrue(v["valid"], v)
        self.assertEqual(v["silent_skips"], 0)
        self.assertFalse(v["fixture_counts_as_live"])
        self.assertFalse(v["external_send_claimed"])
        self.assertFalse(v["fixed_claimed"])
        self.assertFalse(v["gating_authorized"])
        forged = dict(out, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True,
                      sender_result_hash="x")
        v2 = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_"
                 "delivery_delivery_verify",
            receipt=forged)
        self.assertFalse(v2["valid"])
        for name in ("fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "fixture_claimed_live",
                     "plan_only_with_sender_hash",
                     "receipt_hash_mismatch"):
            self.assertIn(name, v2["critical"])
        env = dict(out["envelope"], inline_receipts=[{"x": 1}])
        v3 = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_"
                 "delivery_delivery_verify",
            receipt=dict(out, envelope=env))
        self.assertIn("inline_receipts_present", v3["critical"])
        self.assertIn("delivery_key_mismatch", v3["critical"])
        sent = universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery_delivery"),
            receipts=[
            self._delivery_delivery_delivery_delivery_delivery_delivery()],
            sender=lambda e: "ok", authorize=True)
        v4 = universal_devon(
            action="deliver_delivery_delivery_delivery_delivery_"
                 "delivery_delivery_verify",
            receipt=dict(sent, sender_result_hash=None))
        self.assertIn("sent_without_sender_hash", v4["critical"])

    def test_ddddddd_plain_words_dirty_advisory_not_gate(self):
        d = (
        self._delivery_delivery_delivery_delivery_delivery_delivery())
        out = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery delivery delivery delivery delivery watch",
            receipts=[d, d])
        self.assertEqual(out["action"],
                         "deliver_delivery_delivery_delivery_"
                              "delivery_delivery_delivery")
        self.assertIn("duplicate_delivery_keys_present",
                      out["envelope"]["events"])
        self.assertTrue(out["plan_only"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["external_send_claimed"])
        lower = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery delivery delivery delivery watch",
            receipts=[
                self._delivery_delivery_delivery_delivery_delivery()])
        self.assertEqual(
            lower["action"],
            "deliver_delivery_delivery_delivery_delivery_delivery")

    def test_ddddddd_invariants_secret_cap_birth(self):
        out = (
        self._delivery_delivery_delivery_delivery_delivery_delivery_delivery())
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        secret = "supersecretvalue123"
        refused = universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery_delivery"),
            receipts=[{"note": "api_key='" + secret + "'"}])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")
        self.assertNotIn(secret, str(refused))
        refused_v = universal_devon(
            action=("deliver_delivery_delivery_delivery_"
                    "delivery_delivery_delivery_verify"),
            receipt={"receipt_hash": "x",
                     "note": "api_key='" + secret + "'"})
        self.assertFalse(refused_v["ok"])
        self.assertNotIn(secret, str(refused_v))
        capped = universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery_delivery"),
            receipts=[{} for _ in range(201)])
        self.assertFalse(capped["ok"])
        self.assertIn("receipts cap 200", capped["error"])
        birth = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(birth["provisional"])
        self.assertFalse(birth["proven_on_live_task"])
        self.assertFalse(birth["fixture_counts_as_live"])
        self.assertEqual(birth["silent_skips"], 0)

    def test_dddddddd_audit_recount_sent_vs_plan_only(self):
        plan = (
        self._delivery_delivery_delivery_delivery_delivery_delivery_delivery())
        inner = (
                self._delivery_delivery_delivery_delivery_delivery_delivery())
        sent = universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery_delivery"),
            receipts=[inner, inner],
            sender=lambda e: "ok", authorize=True)
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_audit"),
            receipts=[plan, sent])
        self.assertEqual(out["kind"],
                         "universal_devon_delivery_delivery_"
                         "delivery_delivery_delivery_delivery_delivery_audit")
        self.assertEqual(out["deliveries"], 2)
        self.assertEqual(out["sent_recounted"], 1)
        self.assertEqual(out["plan_only_recounted"], 1)
        self.assertEqual(out["unknown_recounted"], 0)
        self.assertEqual(out["critical"], [])
        self.assertIsNotNone(out["events_total"])
        self.assertIsNotNone(out["critical_total"])
        self.assertTrue(out["receipt_hash"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixture_counts_as_live"])

    def test_dddddddd_audit_forged_unknown_hash_flags(self):
        plan = (
        self._delivery_delivery_delivery_delivery_delivery_delivery_delivery())
        forged = dict(plan, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True,
                      sender_result_hash="x")
        sent = universal_devon(
            action=("deliver_delivery_delivery_delivery_de"
                    "livery_delivery_delivery"),
            receipts=[
                self._delivery_delivery_delivery_delivery_delivery_delivery()],
            sender=lambda e: "ok", authorize=True)
        sent_no_hash = dict(sent, sender_result_hash=None)
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_audit"),
            receipts=[forged, sent_no_hash, {}])
        self.assertEqual(out["unknown_recounted"], 1)
        for name in ("delivery_0_fixed_claimed_forged",
                     "delivery_0_external_send_claimed_forged",
                     "delivery_0_gating_authorized_forged",
                     "delivery_0_fixture_counts_as_live_forged",
                     "delivery_0_fixture_claimed_live",
                     "delivery_0_plan_only_with_sender_hash",
                     "delivery_0_hash_mismatch",
                     "delivery_1_sent_without_sender_hash",
                     "delivery_2_sent_state_unknown",
                     "delivery_2_envelope_missing"):
            self.assertIn(name, out["critical"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["external_send_claimed"])

    def test_dddddddd_audit_key_mismatch_dupes_null_totals(self):
        d = (
        self._delivery_delivery_delivery_delivery_delivery_delivery_delivery())
        env = dict(d["envelope"], critical_count=99)
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_audit"),
            receipts=[dict(d, envelope=env,
                           delivery_key="tampered")])
        self.assertIn("delivery_0_delivery_key_mismatch",
                      out["critical"])
        self.assertIn("delivery_0_delivery_key_receipt_mismatch",
                      out["critical"])
        dup = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_audit"),
            receipts=[d, d])
        self.assertEqual(dup["duplicate_delivery_keys"], 1)
        self.assertIn("duplicate_delivery_keys_present",
                      dup["critical"])
        for rows in ([], [{}]):
            empty = universal_devon(
                action=("delivery_delivery_delivery_delivery_d"
                        "elivery_delivery_delivery_audit"),
                receipts=rows)
            self.assertIsNone(empty["events_total"])
            self.assertIsNone(empty["critical_total"])

    def test_dddddddd_watch_sealed_zero_closed_events(self):
        d = (
        self._delivery_delivery_delivery_delivery_delivery_delivery_delivery())
        clean = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_watch"),
            receipts=[d])
        self.assertEqual(clean["kind"],
                         "universal_devon_delivery_delivery_"
                         "delivery_delivery_delivery_delivery_delivery_watch")
        self.assertEqual(clean["events"], ["no_change"])
        self.assertEqual(clean["thresholds"],
                         {"critical": 0,
                          "duplicate_delivery_keys": 0})
        self.assertFalse(clean["thresholds_caller_tunable"])
        self.assertEqual(clean["unknown_recounted"], 0)
        self.assertEqual(clean["plan_only_recounted"], 1)
        dirty = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_watch"),
            receipts=[d, d, {}])
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        self.assertTrue(set(dirty["events"]) <= closed)
        self.assertIn("duplicate_delivery_keys_present",
                      dirty["events"])
        self.assertIn("delivery_sent_state_unknown",
                      dirty["events"])
        self.assertEqual(dirty["unknown_recounted"], 1)
        for out in (clean, dirty):
            self.assertFalse(out["external_send_claimed"])
            self.assertFalse(out["fixed_claimed"])
            self.assertFalse(out["gating_authorized"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertTrue(out["audit_hash"])
            self.assertTrue(out["receipt_hash"])

    def test_dddddddd_audit_watch_plain_words(self):
        d = (
        self._delivery_delivery_delivery_delivery_delivery_delivery_delivery())
        out = universal_devon(
            query="audit the universal devon delivery "
                  "delivery delivery delivery delivery delivery delivery",
            receipts=[d])
        self.assertEqual(out["action"],
                         "delivery_delivery_delivery_delivery_"
                         "delivery_delivery_delivery_audit")
        out2 = universal_devon(
            query="watch the universal devon delivery "
                  "delivery delivery delivery delivery delivery delivery",
            receipts=[d])
        self.assertEqual(out2["action"],
                         "delivery_delivery_delivery_delivery_"
                         "delivery_delivery_delivery_watch")
        self.assertEqual(out2["events"], ["no_change"])
        out3 = universal_devon(
            query="audit the universal devon delivery "
                  "delivery delivery delivery",
            receipts=[self._delivery_delivery_delivery_delivery()])
        self.assertEqual(out3["action"],
                         "delivery_delivery_delivery_delivery_audit")

    def test_dddddddd_audit_verify_and_forgery(self):
        d = (
        self._delivery_delivery_delivery_delivery_delivery_delivery_delivery())
        audit = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_audit"),
            receipts=[d])
        watch = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_watch"),
            receipts=[d])
        for rec in (audit, watch):
            out = universal_devon(
                action=("delivery_delivery_delivery_delivery_d"
                        "elivery_delivery_delivery_verify"),
                receipt=rec)
            self.assertTrue(out["valid"], out)
            self.assertEqual(out["critical"], [])
            self.assertTrue(out["hash_consistency_only"])
            self.assertFalse(out["external_send_claimed"])
            self.assertFalse(out["fixed_claimed"])
            self.assertFalse(out["gating_authorized"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertEqual(out["silent_skips"], 0)
        forged = dict(audit, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True)
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_verify"),
            receipt=forged)
        self.assertFalse(out["valid"])
        for name in ("receipt_hash_mismatch",
                     "fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "fixture_claimed_live"):
            self.assertIn(name, out["critical"])
        tampered = dict(watch, thresholds={"critical": 9},
                        thresholds_caller_tunable=True,
                        events=["made_up"], audit_hash=None)
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_verify"),
            receipt=tampered)
        self.assertFalse(out["valid"])
        for name in ("thresholds_not_sealed_zero",
                     "thresholds_caller_tunable_forged",
                     "events_not_closed_set",
                     "audit_hash_missing"):
            self.assertIn(name, out["critical"])
        plain = universal_devon(
            query="verify the universal devon delivery "
                  "delivery delivery delivery delivery "
                  "delivery delivery audit",
            receipt=audit)
        self.assertEqual(plain["action"],
                         "delivery_delivery_delivery_delivery_"
                         "delivery_delivery_delivery_verify")
        self.assertTrue(plain["valid"])

    def test_dddddddd_audit_invariants_secret_cap_birth(self):
        d = (
        self._delivery_delivery_delivery_delivery_delivery_delivery_delivery())
        out = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_audit"),
            receipts=[d])
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        secret = "supersecretvalue123"
        refused = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_audit"),
            receipts=[{"note": "api_key='" + secret + "'"}])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")
        self.assertNotIn(secret, str(refused))
        refused_v = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_verify"),
            receipt={"receipt_hash": "x",
                     "note": "api_key='" + secret + "'"})
        self.assertFalse(refused_v["ok"])
        self.assertNotIn(secret, str(refused_v))
        capped = universal_devon(
            action=("delivery_delivery_delivery_delivery_d"
                    "elivery_delivery_delivery_watch"),
            receipts=[{} for _ in range(201)])
        self.assertFalse(capped["ok"])
        self.assertIn("receipts cap 200", capped["error"])
        birth = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(birth["provisional"])
        self.assertFalse(birth["proven_on_live_task"])
        self.assertFalse(birth["fixture_counts_as_live"])
        self.assertEqual(birth["silent_skips"], 0)


    # deliver + delivery x7 over the PR881 audit/watch layer.
    _ACT8 = "deliver_" + "delivery_" * 6 + "delivery"
    _ACT8V = _ACT8 + "_verify"

    def _delivery8_receipt(self, **kw):
        inner = getattr(
            self, "_" + "delivery_" * 6 + "delivery")()
        return universal_devon(action=self._ACT8,
                               receipts=[inner], **kw)

    def test_ddddddddd_plan_only_named_reasons(self):
        out = self._delivery8_receipt()
        self.assertTrue(out["plan_only"])
        self.assertEqual(out["action"], self._ACT8)
        self.assertEqual(out["reason"],
                         "authorize_not_strict_true_plan_only")
        self.assertEqual(
            out["kind"],
            "universal_devon_" + "delivery_" * 7 + "delivery")
        self.assertEqual(
            out["envelope"]["kind"],
            "universal_devon_" + "delivery_" * 7
            + "delivery_envelope")
        no_sender = self._delivery8_receipt(authorize=True)
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected_plan_only")
        bad = self._delivery8_receipt(sender="not-callable",
                                      authorize=True)
        self.assertEqual(bad["reason"],
                         "sender_not_callable_plan_only")
        for row in (out, no_sender, bad):
            self.assertTrue(row["plan_only"])
            self.assertFalse(row["external_send_claimed"])
            self.assertFalse(row["fixed_claimed"])
            self.assertFalse(row["gating_authorized"])
            self.assertFalse(row["fixture_counts_as_live"])
            self.assertEqual(row["envelope"]["inline_receipts"], [])
            self.assertTrue(row["envelope"]["summary_only"])
            self.assertTrue(row["envelope"]["audit_hash"])
            self.assertTrue(row["envelope"]["watch_hash"])
            self.assertEqual(row["silent_skips"], 0)

    def test_ddddddddd_injected_sender_once_summary_only(self):
        calls = []
        out = self._delivery8_receipt(
            sender=lambda e: calls.append(e) or "ok",
            authorize=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["sent_to_injected_sender"])
        self.assertFalse(out["plan_only"])
        self.assertEqual(out["reason"],
                         "injected_sender_called_once")
        self.assertTrue(out["sender_result_hash"])
        self.assertEqual(calls[0]["delivery_key"],
                         out["delivery_key"])
        self.assertEqual(calls[0]["inline_receipts"], [])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixture_counts_as_live"])

    def test_ddddddddd_non_true_authorize_never_sends(self):
        for authorize in (1, "true", None):
            calls = []
            out = self._delivery8_receipt(
                sender=lambda e: calls.append(e),
                authorize=authorize)
            self.assertEqual(calls, [])
            self.assertTrue(out["plan_only"])
            self.assertEqual(
                out["reason"],
                "authorize_not_strict_true_plan_only")

    def test_ddddddddd_verify_and_forgery(self):
        out = self._delivery8_receipt()
        v = universal_devon(action=self._ACT8V, receipt=out)
        self.assertTrue(v["valid"], v)
        self.assertTrue(v["hash_consistency_only"])
        self.assertEqual(v["silent_skips"], 0)
        self.assertFalse(v["fixture_counts_as_live"])
        self.assertFalse(v["external_send_claimed"])
        self.assertFalse(v["fixed_claimed"])
        self.assertFalse(v["gating_authorized"])
        forged = dict(out, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True, silent_skips=3,
                      kind="universal_devon_delivery",
                      sender_result_hash="x")
        v2 = universal_devon(action=self._ACT8V, receipt=forged)
        self.assertFalse(v2["valid"])
        for name in ("fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "fixture_claimed_live",
                     "plan_only_with_sender_hash",
                     "receipt_hash_mismatch",
                     "receipt_kind_mismatch",
                     "silent_skips_not_zero"):
            self.assertIn(name, v2["critical"])
        env = dict(out["envelope"], inline_receipts=[{"x": 1}],
                   summary_only=False, kind="made_up")
        v3 = universal_devon(
            action=self._ACT8V,
            receipt=dict(out, envelope=env))
        self.assertIn("inline_receipts_present", v3["critical"])
        self.assertIn("delivery_key_mismatch", v3["critical"])
        self.assertIn("envelope_kind_mismatch", v3["critical"])
        self.assertIn("summary_only_missing", v3["critical"])
        sent = self._delivery8_receipt(
            sender=lambda e: "ok", authorize=True)
        v4 = universal_devon(
            action=self._ACT8V,
            receipt=dict(sent, sender_result_hash=None))
        self.assertIn("sent_without_sender_hash", v4["critical"])

    def test_ddddddddd_plain_words_dirty_advisory_not_gate(self):
        inner = getattr(
            self, "_" + "delivery_" * 6 + "delivery")()
        out = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery delivery delivery delivery "
                  "delivery delivery watch",
            receipts=[inner, inner])
        self.assertEqual(out["action"], self._ACT8)
        self.assertIn("duplicate_delivery_keys_present",
                      out["envelope"]["events"])
        self.assertTrue(out["plan_only"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["external_send_claimed"])
        lower = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery delivery delivery delivery "
                  "delivery watch",
            receipts=[
                self._delivery_delivery_delivery_delivery_delivery_delivery()])
        self.assertEqual(
            lower["action"],
            "deliver_delivery_delivery_delivery_"
            "delivery_delivery_delivery")

    def test_ddddddddd_invariants_secret_cap_birth(self):
        out = self._delivery8_receipt()
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        secret = "supersecretvalue123"
        refused = universal_devon(
            action=self._ACT8,
            receipts=[{"note": "api_key='" + secret + "'"}])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")
        self.assertNotIn(secret, str(refused))
        refused_v = universal_devon(
            action=self._ACT8V,
            receipt={"receipt_hash": "x",
                     "note": "api_key='" + secret + "'"})
        self.assertFalse(refused_v["ok"])
        self.assertNotIn(secret, str(refused_v))
        capped = universal_devon(
            action=self._ACT8,
            receipts=[{} for _ in range(201)])
        self.assertFalse(capped["ok"])
        self.assertIn("receipts cap 200", capped["error"])
        birth = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(birth["provisional"])
        self.assertFalse(birth["proven_on_live_task"])
        self.assertFalse(birth["fixture_counts_as_live"])
        self.assertEqual(birth["silent_skips"], 0)



    # delivery x8 audit/watch/verify over PR901 delivery receipts.
    _ACT9 = "delivery_" * 7 + "delivery"
    _KIND9 = "universal_devon_" + _ACT9

    def test_dddddddddd_audit_recount_sent_vs_plan_only(self):
        sent = self._delivery8_receipt(
            sender=lambda e: "ok", authorize=True)
        inner = getattr(
            self, "_" + "delivery_" * 6 + "delivery")()
        plan = universal_devon(action=self._ACT8,
                               receipts=[inner, inner])
        out = universal_devon(action=self._ACT9 + "_audit",
                              receipts=[sent, plan])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self._ACT9 + "_audit")
        self.assertEqual(out["kind"], self._KIND9 + "_audit")
        self.assertEqual(out["deliveries"], 2)
        self.assertEqual(out["sent_recounted"], 1)
        self.assertEqual(out["plan_only_recounted"], 1)
        self.assertEqual(out["unknown_recounted"], 0)
        self.assertEqual(out["critical"], [])
        self.assertEqual(out["critical_count"], 0)
        self.assertIsNotNone(out["events_total"])
        self.assertIsNotNone(out["critical_total"])
        self.assertEqual(out["duplicate_delivery_keys"], 0)
        self.assertTrue(out["receipt_hash"])
        for field in ("external_send_claimed", "fixed_claimed",
                      "gating_authorized",
                      "fixture_counts_as_live"):
            self.assertFalse(out[field])
        self.assertEqual(out["silent_skips"], 0)

    def test_dddddddddd_audit_forged_unknown_kind_flags(self):
        d = self._delivery8_receipt()
        forged = dict(d, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True, silent_skips=2,
                      kind="universal_devon_delivery",
                      sender_result_hash="x")
        out = universal_devon(action=self._ACT9 + "_audit",
                              receipts=[forged, {}])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixture_counts_as_live"])
        for name in ("delivery_0_fixed_claimed_forged",
                     "delivery_0_external_send_claimed_forged",
                     "delivery_0_gating_authorized_forged",
                     "delivery_0_fixture_counts_as_live_forged",
                     "delivery_0_fixture_claimed_live",
                     "delivery_0_plan_only_with_sender_hash",
                     "delivery_0_hash_mismatch",
                     "delivery_0_receipt_kind_mismatch",
                     "delivery_0_silent_skips_not_zero",
                     "delivery_1_sent_state_unknown",
                     "delivery_1_envelope_missing",
                     "delivery_1_receipt_kind_mismatch"):
            self.assertIn(name, out["critical"])
        self.assertEqual(out["unknown_recounted"], 1)
        self.assertEqual(out["critical_count"],
                         len(out["critical"]))

    def test_dddddddddd_audit_key_dupes_null_totals(self):
        d = self._delivery8_receipt()
        env = dict(d["envelope"], kind="made_up",
                   summary_only=False)
        out = universal_devon(
            action=self._ACT9 + "_audit",
            receipts=[dict(d, envelope=env,
                           delivery_key="tampered")])
        for name in ("delivery_0_delivery_key_mismatch",
                     "delivery_0_delivery_key_receipt_mismatch",
                     "delivery_0_envelope_kind_mismatch",
                     "delivery_0_summary_only_missing"):
            self.assertIn(name, out["critical"])
        dup = universal_devon(action=self._ACT9 + "_audit",
                              receipts=[d, d])
        self.assertEqual(dup["duplicate_delivery_keys"], 1)
        self.assertIn("duplicate_delivery_keys_present",
                      dup["critical"])
        for rows in ([], [{}]):
            empty = universal_devon(
                action=self._ACT9 + "_audit", receipts=rows)
            self.assertIsNone(empty["events_total"])
            self.assertIsNone(empty["critical_total"])

    def test_dddddddddd_watch_sealed_zero_closed_events(self):
        d = self._delivery8_receipt()
        clean = universal_devon(action=self._ACT9 + "_watch",
                                receipts=[d])
        self.assertEqual(clean["kind"], self._KIND9 + "_watch")
        self.assertEqual(clean["events"], ["no_change"])
        self.assertEqual(clean["thresholds"],
                         {"critical": 0,
                          "duplicate_delivery_keys": 0})
        self.assertFalse(clean["thresholds_caller_tunable"])
        self.assertEqual(clean["unknown_recounted"], 0)
        self.assertEqual(clean["plan_only_recounted"], 1)
        dirty = universal_devon(action=self._ACT9 + "_watch",
                                receipts=[d, d, {}])
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        self.assertTrue(set(dirty["events"]) <= closed)
        self.assertIn("duplicate_delivery_keys_present",
                      dirty["events"])
        self.assertIn("delivery_sent_state_unknown",
                      dirty["events"])
        self.assertEqual(dirty["unknown_recounted"], 1)
        for out in (clean, dirty):
            self.assertFalse(out["external_send_claimed"])
            self.assertFalse(out["fixed_claimed"])
            self.assertFalse(out["gating_authorized"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertTrue(out["audit_hash"])
            self.assertTrue(out["receipt_hash"])
            self.assertEqual(out["silent_skips"], 0)

    def test_dddddddddd_audit_watch_plain_words(self):
        d = self._delivery8_receipt()
        phrase = "delivery " * 7 + "delivery"
        out = universal_devon(
            query="audit the universal devon " + phrase,
            receipts=[d])
        self.assertEqual(out["action"], self._ACT9 + "_audit")
        out2 = universal_devon(
            query="watch the universal devon " + phrase,
            receipts=[d])
        self.assertEqual(out2["action"], self._ACT9 + "_watch")
        self.assertEqual(out2["events"], ["no_change"])
        lower = universal_devon(
            query="audit the universal devon delivery "
                  "delivery delivery delivery delivery "
                  "delivery delivery",
            receipts=[getattr(
                self, "_" + "delivery_" * 6 + "delivery")()])
        self.assertEqual(
            lower["action"],
            "delivery_delivery_delivery_delivery_"
            "delivery_delivery_delivery_audit")
        deliver = universal_devon(
            query="deliver the universal devon delivery "
                  "delivery delivery delivery delivery "
                  "delivery delivery watch",
            receipts=[getattr(
                self, "_" + "delivery_" * 6 + "delivery")()])
        self.assertEqual(deliver["action"], self._ACT8)

    def test_dddddddddd_audit_verify_and_forgery(self):
        d = self._delivery8_receipt()
        audit = universal_devon(action=self._ACT9 + "_audit",
                                receipts=[d])
        watch = universal_devon(action=self._ACT9 + "_watch",
                                receipts=[d])
        for rec in (audit, watch):
            out = universal_devon(
                action=self._ACT9 + "_verify", receipt=rec)
            self.assertTrue(out["valid"], out)
            self.assertEqual(out["critical"], [])
            self.assertTrue(out["hash_consistency_only"])
            self.assertFalse(out["external_send_claimed"])
            self.assertFalse(out["fixed_claimed"])
            self.assertFalse(out["gating_authorized"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertEqual(out["silent_skips"], 0)
        forged = dict(audit, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True, silent_skips=3,
                      kind=self._KIND9)
        out = universal_devon(action=self._ACT9 + "_verify",
                              receipt=forged)
        self.assertFalse(out["valid"])
        for name in ("receipt_hash_mismatch",
                     "receipt_kind_mismatch",
                     "silent_skips_not_zero",
                     "fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "fixture_claimed_live"):
            self.assertIn(name, out["critical"])
        tampered = dict(watch, thresholds={"critical": 9},
                        thresholds_caller_tunable=True,
                        events=["made_up"], audit_hash=None)
        out = universal_devon(action=self._ACT9 + "_verify",
                              receipt=tampered)
        self.assertFalse(out["valid"])
        for name in ("thresholds_not_sealed_zero",
                     "thresholds_caller_tunable_forged",
                     "events_not_closed_set",
                     "audit_hash_missing"):
            self.assertIn(name, out["critical"])
        plain = universal_devon(
            query="verify the universal devon "
                  + "delivery " * 7 + "delivery audit",
            receipt=audit)
        self.assertEqual(plain["action"],
                         self._ACT9 + "_verify")
        self.assertTrue(plain["valid"])

    def test_dddddddddd_audit_invariants_secret_cap_birth(self):
        d = self._delivery8_receipt()
        out = universal_devon(action=self._ACT9 + "_audit",
                              receipts=[d])
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        secret = "sk-" + "x" * 24
        refused = universal_devon(
            action=self._ACT9 + "_audit",
            receipts=[{"note": "api_key='" + secret + "'"}])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")
        self.assertNotIn(secret, str(refused))
        refused_v = universal_devon(
            action=self._ACT9 + "_verify",
            receipt={"receipt_hash": "x",
                     "note": "api_key='" + secret + "'"})
        self.assertFalse(refused_v["ok"])
        self.assertNotIn(secret, str(refused_v))
        capped = universal_devon(
            action=self._ACT9 + "_watch",
            receipts=[{} for _ in range(201)])
        self.assertFalse(capped["ok"])
        self.assertIn("receipts cap 200", capped["error"])
        birth = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(birth["provisional"])
        self.assertFalse(birth["proven_on_live_task"])
        self.assertFalse(birth["fixture_counts_as_live"])
        self.assertEqual(birth["silent_skips"], 0)


    # deliver + delivery x8 over PR911 audit/watch layer.
    _ACT10 = "deliver_" + "delivery_" * 7 + "delivery"
    _ACT10V = _ACT10 + "_verify"

    def _delivery9_receipt(self, **kw):
        inner = self._delivery8_receipt()
        return universal_devon(action=self._ACT10,
                               receipts=[inner], **kw)

    def test_ddddddddddd_plan_only_named_reasons(self):
        out = self._delivery9_receipt()
        self.assertTrue(out["plan_only"])
        self.assertEqual(out["action"], self._ACT10)
        self.assertEqual(out["reason"],
                         "authorize_not_strict_true_plan_only")
        self.assertEqual(
            out["kind"],
            "universal_devon_" + "delivery_" * 8 + "delivery")
        self.assertEqual(
            out["envelope"]["kind"],
            "universal_devon_" + "delivery_" * 8
            + "delivery_envelope")
        no_sender = self._delivery9_receipt(authorize=True)
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected_plan_only")
        bad = self._delivery9_receipt(sender="not-callable",
                                      authorize=True)
        self.assertEqual(bad["reason"],
                         "sender_not_callable_plan_only")
        for row in (out, no_sender, bad):
            self.assertTrue(row["plan_only"])
            self.assertFalse(row["external_send_claimed"])
            self.assertFalse(row["fixed_claimed"])
            self.assertFalse(row["gating_authorized"])
            self.assertFalse(row["fixture_counts_as_live"])
            self.assertEqual(row["envelope"]["inline_receipts"], [])
            self.assertTrue(row["envelope"]["summary_only"])
            self.assertTrue(row["envelope"]["audit_hash"])
            self.assertTrue(row["envelope"]["watch_hash"])
            self.assertEqual(row["silent_skips"], 0)

    def test_ddddddddddd_injected_sender_once_summary_only(self):
        calls = []
        out = self._delivery9_receipt(
            sender=lambda e: calls.append(e) or "ok",
            authorize=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["sent_to_injected_sender"])
        self.assertFalse(out["plan_only"])
        self.assertEqual(out["reason"],
                         "injected_sender_called_once")
        self.assertTrue(out["sender_result_hash"])
        self.assertEqual(calls[0]["delivery_key"],
                         out["delivery_key"])
        self.assertEqual(calls[0]["inline_receipts"], [])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixture_counts_as_live"])

    def test_ddddddddddd_non_true_authorize_never_sends(self):
        for authorize in (1, "true", None):
            calls = []
            out = self._delivery9_receipt(
                sender=lambda e: calls.append(e),
                authorize=authorize)
            self.assertEqual(calls, [])
            self.assertTrue(out["plan_only"])
            self.assertEqual(
                out["reason"],
                "authorize_not_strict_true_plan_only")

    def test_ddddddddddd_envelope_totals_null_and_dirty(self):
        empty = universal_devon(action=self._ACT10, receipts=[])
        self.assertEqual(empty["envelope"]["deliveries"], 0)
        self.assertIsNone(empty["envelope"]["events_total"])
        self.assertIsNone(empty["envelope"]["critical_total"])
        self.assertEqual(empty["envelope"]["events"],
                         ["no_change"])
        inner = self._delivery8_receipt()
        dirty = universal_devon(action=self._ACT10,
                                receipts=[inner, inner, {}])
        self.assertEqual(dirty["envelope"]["deliveries"], 3)
        self.assertEqual(
            dirty["envelope"]["duplicate_delivery_keys"], 1)
        self.assertEqual(dirty["envelope"]["unknown_recounted"], 1)
        self.assertIn("duplicate_delivery_keys_present",
                      dirty["envelope"]["events"])
        self.assertIn("delivery_sent_state_unknown",
                      dirty["envelope"]["events"])
        self.assertTrue(dirty["plan_only"])
        self.assertFalse(dirty["gating_authorized"])

    def test_ddddddddddd_verify_and_forgery(self):
        out = self._delivery9_receipt()
        v = universal_devon(action=self._ACT10V, receipt=out)
        self.assertTrue(v["valid"], v)
        self.assertTrue(v["hash_consistency_only"])
        self.assertEqual(v["silent_skips"], 0)
        self.assertFalse(v["fixture_counts_as_live"])
        self.assertFalse(v["external_send_claimed"])
        self.assertFalse(v["fixed_claimed"])
        self.assertFalse(v["gating_authorized"])
        forged = dict(out, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      fixture=True, live=True, silent_skips=3,
                      kind="universal_devon_delivery",
                      sender_result_hash="x")
        v2 = universal_devon(action=self._ACT10V, receipt=forged)
        self.assertFalse(v2["valid"])
        for name in ("fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "fixture_claimed_live",
                     "plan_only_with_sender_hash",
                     "receipt_hash_mismatch",
                     "receipt_kind_mismatch",
                     "silent_skips_not_zero"):
            self.assertIn(name, v2["critical"])
        env = dict(out["envelope"], inline_receipts=[{"x": 1}],
                   summary_only=False, kind="made_up")
        v3 = universal_devon(
            action=self._ACT10V,
            receipt=dict(out, envelope=env))
        self.assertIn("inline_receipts_present", v3["critical"])
        self.assertIn("delivery_key_mismatch", v3["critical"])
        self.assertIn("envelope_kind_mismatch", v3["critical"])
        self.assertIn("summary_only_missing", v3["critical"])
        sent = self._delivery9_receipt(
            sender=lambda e: "ok", authorize=True)
        v4 = universal_devon(
            action=self._ACT10V,
            receipt=dict(sent, sender_result_hash=None))
        self.assertIn("sent_without_sender_hash", v4["critical"])

    def test_ddddddddddd_plain_words_dirty_advisory_not_gate(self):
        inner = self._delivery8_receipt()
        out = universal_devon(
            query="deliver the universal devon "
                  + "delivery " * 7 + "delivery watch",
            receipts=[inner, inner])
        self.assertEqual(out["action"], self._ACT10)
        self.assertIn("duplicate_delivery_keys_present",
                      out["envelope"]["events"])
        self.assertTrue(out["plan_only"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["external_send_claimed"])
        lower = universal_devon(
            query="deliver the universal devon "
                  + "delivery " * 6 + "delivery watch",
            receipts=[getattr(
                self, "_" + "delivery_" * 6 + "delivery")()])
        self.assertEqual(lower["action"], self._ACT8)
        audit = universal_devon(
            query="audit the universal devon "
                  + "delivery " * 7 + "delivery",
            receipts=[inner])
        self.assertEqual(audit["action"], self._ACT9 + "_audit")

    def test_ddddddddddd_invariants_secret_cap_birth(self):
        out = self._delivery9_receipt()
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        secret = "sk-" + "A" * 24
        refused = universal_devon(
            action=self._ACT10,
            receipts=[{"note": "api_key='" + secret + "'"}])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")
        self.assertNotIn(secret, str(refused))
        refused_v = universal_devon(
            action=self._ACT10V,
            receipt={"receipt_hash": "x",
                     "note": "api_key='" + secret + "'"})
        self.assertFalse(refused_v["ok"])
        self.assertNotIn(secret, str(refused_v))
        capped = universal_devon(
            action=self._ACT10,
            receipts=[{} for _ in range(201)])
        self.assertFalse(capped["ok"])
        self.assertIn("receipts cap 200", capped["error"])
        birth = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(birth["provisional"])
        self.assertFalse(birth["proven_on_live_task"])
        self.assertFalse(birth["fixture_counts_as_live"])
        self.assertEqual(birth["silent_skips"], 0)

    # delivery x9 audit/watch/verify over PR922 delivery receipts.
    _ACT11 = "delivery_" * 8 + "delivery"
    _KIND11 = "universal_devon_" + _ACT11

    def test_dddddddddddd_audit_recount_sent_vs_plan_only(self):
        sent = self._delivery9_receipt(
            sender=lambda e: "ok", authorize=True)
        inner = self._delivery8_receipt()
        plan = universal_devon(action=self._ACT10,
                               receipts=[inner, inner])
        out = universal_devon(action=self._ACT11 + "_audit",
                              receipts=[sent, plan])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self._ACT11 + "_audit")
        self.assertEqual(out["kind"], self._KIND11 + "_audit")
        self.assertEqual(out["deliveries"], 2)
        self.assertEqual(out["sent_recounted"], 1)
        self.assertEqual(out["plan_only_recounted"], 1)
        self.assertEqual(out["unknown_recounted"], 0)
        self.assertEqual(out["critical"], [])
        self.assertIsNotNone(out["events_total"])
        self.assertIsNotNone(out["critical_total"])
        self.assertEqual(out["duplicate_delivery_keys"], 0)
        for field in ("external_send_claimed", "fixed_claimed",
                      "gating_authorized",
                      "fixture_counts_as_live",
                      "ack_is_fix", "watch_is_fix"):
            self.assertFalse(out[field])
        self.assertEqual(out["silent_skips"], 0)

    def test_dddddddddddd_audit_forged_unknown_kind_flags(self):
        d = self._delivery9_receipt()
        forged = dict(d, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      ack_is_fix=True, fixture=True, live=True,
                      silent_skips=2,
                      kind="universal_devon_delivery",
                      sender_result_hash="x")
        out = universal_devon(action=self._ACT11 + "_audit",
                              receipts=[forged, {}])
        for field in ("fixed_claimed", "external_send_claimed",
                      "gating_authorized",
                      "fixture_counts_as_live", "ack_is_fix"):
            self.assertFalse(out[field])
        for name in ("delivery_0_fixed_claimed_forged",
                     "delivery_0_external_send_claimed_forged",
                     "delivery_0_gating_authorized_forged",
                     "delivery_0_fixture_counts_as_live_forged",
                     "delivery_0_fixture_claimed_live",
                     "delivery_0_ack_watch_claimed_fix",
                     "delivery_0_plan_only_with_sender_hash",
                     "delivery_0_hash_mismatch",
                     "delivery_0_receipt_kind_mismatch",
                     "delivery_0_silent_skips_not_zero",
                     "delivery_1_sent_state_unknown",
                     "delivery_1_envelope_missing",
                     "delivery_1_receipt_kind_mismatch"):
            self.assertIn(name, out["critical"])
        self.assertEqual(out["unknown_recounted"], 1)
        self.assertEqual(out["critical_count"],
                         len(out["critical"]))

    def test_dddddddddddd_audit_key_dupes_null_totals(self):
        d = self._delivery9_receipt()
        env = dict(d["envelope"], kind="made_up",
                   summary_only=False)
        out = universal_devon(
            action=self._ACT11 + "_audit",
            receipts=[dict(d, envelope=env,
                           delivery_key="tampered")])
        for name in ("delivery_0_delivery_key_mismatch",
                     "delivery_0_delivery_key_receipt_mismatch",
                     "delivery_0_envelope_kind_mismatch",
                     "delivery_0_summary_only_missing"):
            self.assertIn(name, out["critical"])
        dup = universal_devon(action=self._ACT11 + "_audit",
                              receipts=[d, d])
        self.assertEqual(dup["duplicate_delivery_keys"], 1)
        self.assertIn("duplicate_delivery_keys_present",
                      dup["critical"])
        for rows in ([], [{}]):
            empty = universal_devon(
                action=self._ACT11 + "_audit", receipts=rows)
            self.assertIsNone(empty["events_total"])
            self.assertIsNone(empty["critical_total"])

    def test_dddddddddddd_watch_sealed_zero_closed_events(self):
        d = self._delivery9_receipt()
        clean = universal_devon(action=self._ACT11 + "_watch",
                                receipts=[d])
        self.assertEqual(clean["kind"], self._KIND11 + "_watch")
        self.assertEqual(clean["events"], ["no_change"])
        self.assertEqual(clean["thresholds"],
                         {"critical": 0,
                          "duplicate_delivery_keys": 0})
        self.assertFalse(clean["thresholds_caller_tunable"])
        self.assertFalse(clean["ack_is_fix"])
        self.assertFalse(clean["gating_authorized"])
        dirty = universal_devon(action=self._ACT11 + "_watch",
                                receipts=[d, d, {}])
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        self.assertTrue(set(dirty["events"]) <= closed)
        self.assertIn("duplicate_delivery_keys_present",
                      dirty["events"])
        self.assertIn("delivery_sent_state_unknown",
                      dirty["events"])
        self.assertFalse(dirty["gating_authorized"])
        self.assertFalse(dirty["fixed_claimed"])

    def test_dddddddddddd_audit_watch_plain_words(self):
        d = self._delivery9_receipt()
        phrase = "delivery " * 8 + "delivery"
        out = universal_devon(
            query="audit the universal devon " + phrase,
            receipts=[d])
        self.assertEqual(out["action"], self._ACT11 + "_audit")
        out2 = universal_devon(
            query="watch the universal devon " + phrase,
            receipts=[d])
        self.assertEqual(out2["action"], self._ACT11 + "_watch")
        self.assertEqual(out2["events"], ["no_change"])
        lower = universal_devon(
            query="audit the universal devon "
                  + "delivery " * 7 + "delivery",
            receipts=[self._delivery8_receipt()])
        self.assertEqual(lower["action"], self._ACT9 + "_audit")
        deliver = universal_devon(
            query="deliver the universal devon "
                  + "delivery " * 7 + "delivery watch",
            receipts=[self._delivery8_receipt()])
        self.assertEqual(deliver["action"], self._ACT10)

    def test_dddddddddddd_audit_verify_and_forgery(self):
        d = self._delivery9_receipt()
        audit = universal_devon(action=self._ACT11 + "_audit",
                                receipts=[d])
        watch = universal_devon(action=self._ACT11 + "_watch",
                                receipts=[d])
        for rec in (audit, watch):
            out = universal_devon(
                action=self._ACT11 + "_verify", receipt=rec)
            self.assertTrue(out["valid"], out)
            self.assertTrue(out["hash_consistency_only"])
            self.assertFalse(out["ack_is_fix"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertEqual(out["silent_skips"], 0)
        forged = dict(audit, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      ack_is_fix=True, watch_is_fix=True,
                      fixture=True, live=True, silent_skips=3,
                      kind=self._KIND11)
        out = universal_devon(action=self._ACT11 + "_verify",
                              receipt=forged)
        self.assertFalse(out["valid"])
        for name in ("receipt_hash_mismatch",
                     "receipt_kind_mismatch",
                     "silent_skips_not_zero",
                     "fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "ack_is_fix_forged", "watch_is_fix_forged",
                     "fixture_claimed_live"):
            self.assertIn(name, out["critical"])
        tampered = dict(watch, thresholds={"critical": 9},
                        thresholds_caller_tunable=True,
                        events=["made_up"], audit_hash=None)
        out = universal_devon(action=self._ACT11 + "_verify",
                              receipt=tampered)
        for name in ("thresholds_not_sealed_zero",
                     "thresholds_caller_tunable_forged",
                     "events_not_closed_set",
                     "audit_hash_missing"):
            self.assertIn(name, out["critical"])
        plain = universal_devon(
            query="verify the universal devon "
                  + "delivery " * 8 + "delivery audit",
            receipt=audit)
        self.assertEqual(plain["action"],
                         self._ACT11 + "_verify")
        self.assertTrue(plain["valid"])

    def test_dddddddddddd_audit_invariants_secret_cap_birth(self):
        d = self._delivery9_receipt()
        out = universal_devon(action=self._ACT11 + "_audit",
                              receipts=[d])
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        secret = "supersecretvalue123"
        refused = universal_devon(
            action=self._ACT11 + "_audit",
            receipts=[{"note": "api_key='" + secret + "'"}])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")
        self.assertNotIn(secret, str(refused))
        refused_v = universal_devon(
            action=self._ACT11 + "_verify",
            receipt={"receipt_hash": "x",
                     "note": "api_key='" + secret + "'"})
        self.assertFalse(refused_v["ok"])
        self.assertNotIn(secret, str(refused_v))
        capped = universal_devon(
            action=self._ACT11 + "_watch",
            receipts=[{} for _ in range(201)])
        self.assertFalse(capped["ok"])
        self.assertIn("receipts cap 200", capped["error"])
        birth = universal_devon(
            action="birth", gap="g", proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(birth["provisional"])
        self.assertFalse(birth["proven_on_live_task"])
        self.assertFalse(birth["fixture_counts_as_live"])
        self.assertEqual(birth["silent_skips"], 0)



    # deliver + delivery x9 over PR937 audit/watch layer.
    _ACT12 = "deliver_" + "delivery_" * 8 + "delivery"
    _ACT12V = _ACT12 + "_verify"
    _KIND12 = "universal_devon_" + "delivery_" * 9 + "delivery"

    def _delivery10_receipt(self, **kw):
        inner = self._delivery9_receipt()
        return universal_devon(action=self._ACT12,
                               receipts=[inner], **kw)

    def test_ddddddddddddd_plan_only_named_reasons(self):
        out = self._delivery10_receipt()
        self.assertTrue(out["plan_only"])
        self.assertEqual(out["action"], self._ACT12)
        self.assertEqual(out["reason"],
                         "authorize_not_strict_true_plan_only")
        self.assertEqual(out["kind"], self._KIND12)
        self.assertEqual(out["envelope"]["kind"],
                         self._KIND12 + "_envelope")
        no_sender = self._delivery10_receipt(authorize=True)
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected_plan_only")
        bad = self._delivery10_receipt(sender="not-callable",
                                       authorize=True)
        self.assertEqual(bad["reason"],
                         "sender_not_callable_plan_only")
        for row in (out, no_sender, bad):
            self.assertTrue(row["plan_only"])
            for field in ("external_send_claimed", "fixed_claimed",
                          "gating_authorized",
                          "fixture_counts_as_live",
                          "ack_is_fix", "watch_is_fix"):
                self.assertFalse(row[field])
            self.assertEqual(row["envelope"]["inline_receipts"], [])
            self.assertTrue(row["envelope"]["summary_only"])
            self.assertTrue(row["envelope"]["audit_hash"])
            self.assertTrue(row["envelope"]["watch_hash"])
            self.assertIsNone(row["envelope"]["target_masked"])
            self.assertIsNone(row["envelope"]["target_hash"])
            self.assertEqual(row["silent_skips"], 0)

    def test_ddddddddddddd_injected_sender_once_masked_target(self):
        calls = []
        out = self._delivery10_receipt(
            sender=lambda e: calls.append(e) or "ok",
            authorize=True, target="team-channel-42")
        self.assertEqual(len(calls), 1)
        self.assertTrue(out["sent_to_injected_sender"])
        self.assertFalse(out["plan_only"])
        self.assertEqual(out["reason"],
                         "injected_sender_called_once")
        self.assertTrue(out["sender_result_hash"])
        self.assertEqual(calls[0]["delivery_key"],
                         out["delivery_key"])
        self.assertEqual(calls[0]["inline_receipts"], [])
        self.assertEqual(out["envelope"]["target_masked"],
                         "te***42")
        self.assertTrue(out["envelope"]["target_hash"])
        self.assertNotIn("team-channel-42", str(out))
        self.assertNotIn("team-channel-42", str(calls))
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixture_counts_as_live"])

    def test_ddddddddddddd_non_true_authorize_never_sends(self):
        for authorize in (1, "true", None):
            calls = []
            out = self._delivery10_receipt(
                sender=lambda e: calls.append(e),
                authorize=authorize)
            self.assertEqual(calls, [])
            self.assertTrue(out["plan_only"])
            self.assertEqual(
                out["reason"],
                "authorize_not_strict_true_plan_only")

    def test_ddddddddddddd_envelope_totals_null_and_dirty(self):
        empty = universal_devon(action=self._ACT12, receipts=[])
        self.assertEqual(empty["envelope"]["deliveries"], 0)
        self.assertIsNone(empty["envelope"]["events_total"])
        self.assertIsNone(empty["envelope"]["critical_total"])
        self.assertEqual(empty["envelope"]["events"], ["no_change"])
        inner = self._delivery9_receipt()
        dirty = universal_devon(action=self._ACT12,
                                receipts=[inner, inner, {}])
        self.assertEqual(dirty["envelope"]["deliveries"], 3)
        self.assertEqual(
            dirty["envelope"]["duplicate_delivery_keys"], 1)
        self.assertEqual(dirty["envelope"]["unknown_recounted"], 1)
        self.assertIn("duplicate_delivery_keys_present",
                      dirty["envelope"]["events"])
        self.assertIn("delivery_sent_state_unknown",
                      dirty["envelope"]["events"])
        self.assertTrue(dirty["plan_only"])
        self.assertFalse(dirty["gating_authorized"])
        self.assertFalse(dirty["fixed_claimed"])

    def test_ddddddddddddd_verify_and_forgery(self):
        out = self._delivery10_receipt(target="team-channel-42")
        v = universal_devon(action=self._ACT12V, receipt=out)
        self.assertTrue(v["valid"], v)
        self.assertTrue(v["hash_consistency_only"])
        self.assertEqual(v["silent_skips"], 0)
        self.assertFalse(v["ack_is_fix"])
        self.assertFalse(v["fixture_counts_as_live"])
        forged = dict(out, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      ack_is_fix=True, watch_is_fix=True,
                      fixture=True, live=True, silent_skips=3,
                      kind="universal_devon_delivery",
                      sender_result_hash="x",
                      target="team-channel-42")
        v2 = universal_devon(action=self._ACT12V, receipt=forged)
        self.assertFalse(v2["valid"])
        for name in ("fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "ack_is_fix_forged", "watch_is_fix_forged",
                     "fixture_claimed_live",
                     "plan_only_with_sender_hash",
                     "receipt_hash_mismatch",
                     "receipt_kind_mismatch",
                     "silent_skips_not_zero",
                     "target_unmasked_present"):
            self.assertIn(name, v2["critical"])
        env = dict(out["envelope"], inline_receipts=[{"x": 1}],
                   summary_only=False, kind="made_up",
                   target_masked="team-channel-42",
                   target_hash=None)
        v3 = universal_devon(action=self._ACT12V,
                             receipt=dict(out, envelope=env))
        for name in ("inline_receipts_present",
                     "delivery_key_mismatch",
                     "envelope_kind_mismatch",
                     "summary_only_missing", "target_not_masked",
                     "target_mask_hash_mismatch"):
            self.assertIn(name, v3["critical"])
        sent = self._delivery10_receipt(
            sender=lambda e: "ok", authorize=True)
        v4 = universal_devon(
            action=self._ACT12V,
            receipt=dict(sent, sender_result_hash=None))
        self.assertIn("sent_without_sender_hash", v4["critical"])

    def test_ddddddddddddd_plain_words_dirty_advisory_not_gate(self):
        inner = self._delivery9_receipt()
        out = universal_devon(
            query="deliver the universal devon "
                  + "delivery " * 8 + "delivery watch",
            receipts=[inner, inner])
        self.assertEqual(out["action"], self._ACT12)
        self.assertIn("duplicate_delivery_keys_present",
                      out["envelope"]["events"])
        self.assertTrue(out["plan_only"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["external_send_claimed"])
        lower = universal_devon(
            query="deliver the universal devon "
                  + "delivery " * 7 + "delivery watch",
            receipts=[self._delivery8_receipt()])
        self.assertEqual(lower["action"], self._ACT10)
        audit = universal_devon(
            query="audit the universal devon "
                  + "delivery " * 8 + "delivery",
            receipts=[inner])
        self.assertEqual(audit["action"], self._ACT11 + "_audit")

    def test_ddddddddddddd_invariants_secret_cap_birth(self):
        out = self._delivery10_receipt()
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        secret = "s3cr3t-value-123456"
        refused = universal_devon(
            action=self._ACT12,
            receipts=[{"note": "api_key='" + secret + "'"}])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")
        self.assertNotIn(secret, str(refused))
        refused_t = universal_devon(
            action=self._ACT12, receipts=[],
            target="api_key='" + secret + "'")
        self.assertFalse(refused_t["ok"])
        self.assertNotIn(secret, str(refused_t))
        refused_v = universal_devon(
            action=self._ACT12V,
            receipt={"receipt_hash": "x",
                     "note": "api_key='" + secret + "'"})
        self.assertFalse(refused_v["ok"])
        self.assertNotIn(secret, str(refused_v))
        capped = universal_devon(
            action=self._ACT12,
            receipts=[{} for _ in range(201)])
        self.assertFalse(capped["ok"])
        self.assertIn("receipts cap 200", capped["error"])
        capped_t = universal_devon(
            action=self._ACT12, receipts=[],
            target="x" * 20001)
        self.assertFalse(capped_t["ok"])
        self.assertIn("target cap 20000", capped_t["error"])
        birth = universal_devon(
            action="birth", gap="g",
            proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(birth["provisional"])
        self.assertFalse(birth["proven_on_live_task"])
        self.assertFalse(birth["fixture_counts_as_live"])
        self.assertEqual(birth["silent_skips"], 0)



    # delivery x10 audit/watch/verify over PR951 delivery receipts.
    _ACT13 = "delivery_" * 9 + "delivery"
    _KIND13 = "universal_devon_" + _ACT13

    def test_dddddddddddddd_audit_recount_sent_vs_plan_only(self):
        sent = self._delivery10_receipt(
            sender=lambda e: "ok", authorize=True,
            target="team-channel-42")
        plan = self._delivery10_receipt()
        out = universal_devon(action=self._ACT13 + "_audit",
                              receipts=[sent, plan])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self._ACT13 + "_audit")
        self.assertEqual(out["kind"], self._KIND13 + "_audit")
        self.assertEqual(out["deliveries"], 2)
        self.assertEqual(out["sent_recounted"], 1)
        self.assertEqual(out["plan_only_recounted"], 1)
        self.assertEqual(out["unknown_recounted"], 0)
        self.assertEqual(out["critical"], [])
        self.assertIsNotNone(out["events_total"])
        self.assertIsNotNone(out["critical_total"])
        self.assertEqual(out["duplicate_delivery_keys"], 0)
        self.assertNotIn("team-channel-42", str(out))
        for field in ("external_send_claimed", "fixed_claimed",
                      "gating_authorized",
                      "fixture_counts_as_live",
                      "ack_is_fix", "watch_is_fix"):
            self.assertFalse(out[field])
        self.assertEqual(out["silent_skips"], 0)

    def test_dddddddddddddd_audit_forged_unknown_kind_flags(self):
        d = self._delivery10_receipt(target="team-channel-42")
        forged = dict(d, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      ack_is_fix=True, fixture=True, live=True,
                      silent_skips=2,
                      kind="universal_devon_delivery",
                      sender_result_hash="x",
                      target="team-channel-42")
        out = universal_devon(action=self._ACT13 + "_audit",
                              receipts=[forged, {}])
        for field in ("fixed_claimed", "external_send_claimed",
                      "gating_authorized",
                      "fixture_counts_as_live", "ack_is_fix"):
            self.assertFalse(out[field])
        for name in ("delivery_0_fixed_claimed_forged",
                     "delivery_0_external_send_claimed_forged",
                     "delivery_0_gating_authorized_forged",
                     "delivery_0_fixture_counts_as_live_forged",
                     "delivery_0_fixture_claimed_live",
                     "delivery_0_ack_watch_claimed_fix",
                     "delivery_0_plan_only_with_sender_hash",
                     "delivery_0_hash_mismatch",
                     "delivery_0_receipt_kind_mismatch",
                     "delivery_0_silent_skips_not_zero",
                     "delivery_0_target_unmasked_present",
                     "delivery_1_sent_state_unknown",
                     "delivery_1_envelope_missing",
                     "delivery_1_receipt_kind_mismatch"):
            self.assertIn(name, out["critical"])
        self.assertEqual(out["unknown_recounted"], 1)
        self.assertEqual(out["critical_count"],
                         len(out["critical"]))

    def test_dddddddddddddd_audit_key_dupes_null_totals(self):
        d = self._delivery10_receipt(target="team-channel-42")
        env = dict(d["envelope"], kind="made_up",
                   summary_only=False,
                   target_masked="team-channel-42",
                   target_hash=None)
        out = universal_devon(
            action=self._ACT13 + "_audit",
            receipts=[dict(d, envelope=env,
                           delivery_key="tampered")])
        for name in ("delivery_0_delivery_key_mismatch",
                     "delivery_0_delivery_key_receipt_mismatch",
                     "delivery_0_envelope_kind_mismatch",
                     "delivery_0_summary_only_missing",
                     "delivery_0_target_not_masked",
                     "delivery_0_target_mask_hash_mismatch"):
            self.assertIn(name, out["critical"])
        dup = universal_devon(action=self._ACT13 + "_audit",
                              receipts=[d, d])
        self.assertEqual(dup["duplicate_delivery_keys"], 1)
        self.assertIn("duplicate_delivery_keys_present",
                      dup["critical"])
        for rows in ([], [{}]):
            empty = universal_devon(
                action=self._ACT13 + "_audit", receipts=rows)
            self.assertIsNone(empty["events_total"])
            self.assertIsNone(empty["critical_total"])

    def test_dddddddddddddd_watch_sealed_zero_closed_events(self):
        d = self._delivery10_receipt()
        clean = universal_devon(action=self._ACT13 + "_watch",
                                receipts=[d])
        self.assertEqual(clean["kind"], self._KIND13 + "_watch")
        self.assertEqual(clean["events"], ["no_change"])
        self.assertEqual(clean["thresholds"],
                         {"critical": 0,
                          "duplicate_delivery_keys": 0})
        self.assertFalse(clean["thresholds_caller_tunable"])
        self.assertFalse(clean["ack_is_fix"])
        self.assertFalse(clean["gating_authorized"])
        dirty = universal_devon(action=self._ACT13 + "_watch",
                                receipts=[d, d, {}])
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        self.assertTrue(set(dirty["events"]) <= closed)
        self.assertIn("duplicate_delivery_keys_present",
                      dirty["events"])
        self.assertIn("delivery_sent_state_unknown",
                      dirty["events"])
        self.assertFalse(dirty["gating_authorized"])
        self.assertFalse(dirty["fixed_claimed"])

    def test_dddddddddddddd_audit_watch_plain_words(self):
        d = self._delivery10_receipt()
        phrase = "delivery " * 9 + "delivery"
        out = universal_devon(
            query="audit the universal devon " + phrase,
            receipts=[d])
        self.assertEqual(out["action"], self._ACT13 + "_audit")
        out2 = universal_devon(
            query="watch the universal devon " + phrase,
            receipts=[d])
        self.assertEqual(out2["action"], self._ACT13 + "_watch")
        self.assertEqual(out2["events"], ["no_change"])
        lower = universal_devon(
            query="audit the universal devon "
                  + "delivery " * 8 + "delivery",
            receipts=[self._delivery9_receipt()])
        self.assertEqual(lower["action"], self._ACT11 + "_audit")
        deliver = universal_devon(
            query="deliver the universal devon "
                  + "delivery " * 8 + "delivery watch",
            receipts=[self._delivery9_receipt()])
        self.assertEqual(deliver["action"], self._ACT12)

    def test_dddddddddddddd_audit_verify_and_forgery(self):
        d = self._delivery10_receipt()
        audit = universal_devon(action=self._ACT13 + "_audit",
                                receipts=[d])
        watch = universal_devon(action=self._ACT13 + "_watch",
                                receipts=[d])
        for rec in (audit, watch):
            out = universal_devon(
                action=self._ACT13 + "_verify", receipt=rec)
            self.assertTrue(out["valid"], out)
            self.assertTrue(out["hash_consistency_only"])
            self.assertFalse(out["ack_is_fix"])
            self.assertFalse(out["fixture_counts_as_live"])
            self.assertEqual(out["silent_skips"], 0)
        forged = dict(audit, fixed_claimed=True,
                      external_send_claimed=True,
                      gating_authorized=True,
                      fixture_counts_as_live=True,
                      ack_is_fix=True, watch_is_fix=True,
                      fixture=True, live=True, silent_skips=3,
                      kind=self._KIND13)
        out = universal_devon(action=self._ACT13 + "_verify",
                              receipt=forged)
        self.assertFalse(out["valid"])
        for name in ("receipt_hash_mismatch",
                     "receipt_kind_mismatch",
                     "silent_skips_not_zero",
                     "fixed_claimed_forged",
                     "external_send_claimed_forged",
                     "gating_authorized_forged",
                     "fixture_counts_as_live_forged",
                     "ack_is_fix_forged", "watch_is_fix_forged",
                     "fixture_claimed_live"):
            self.assertIn(name, out["critical"])
        tampered = dict(watch, thresholds={"critical": 9},
                        thresholds_caller_tunable=True,
                        events=["made_up"], audit_hash=None)
        out = universal_devon(action=self._ACT13 + "_verify",
                              receipt=tampered)
        for name in ("thresholds_not_sealed_zero",
                     "thresholds_caller_tunable_forged",
                     "events_not_closed_set",
                     "audit_hash_missing"):
            self.assertIn(name, out["critical"])
        plain = universal_devon(
            query="verify the universal devon "
                  + "delivery " * 9 + "delivery audit",
            receipt=audit)
        self.assertEqual(plain["action"],
                         self._ACT13 + "_verify")
        self.assertTrue(plain["valid"])

    def test_dddddddddddddd_audit_invariants_secret_cap_birth(self):
        d = self._delivery10_receipt()
        out = universal_devon(action=self._ACT13 + "_audit",
                              receipts=[d])
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["fixture_counts_as_live"])
        secret = "sk-" + "x" * 24
        refused = universal_devon(
            action=self._ACT13 + "_audit",
            receipts=[{"note": "api_key='" + secret + "'"}])
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")
        self.assertNotIn(secret, str(refused))
        refused_v = universal_devon(
            action=self._ACT13 + "_verify",
            receipt={"receipt_hash": "x",
                     "note": "api_key='" + secret + "'"})
        self.assertFalse(refused_v["ok"])
        self.assertNotIn(secret, str(refused_v))
        capped = universal_devon(
            action=self._ACT13 + "_watch",
            receipts=[{} for _ in range(201)])
        self.assertFalse(capped["ok"])
        self.assertIn("receipts cap 200", capped["error"])
        birth = universal_devon(
            action="birth", gap="g",
            proposed_tool={"name": "x_tool"},
            proof={"kind": "fixture", "task": "t",
                   "evidence_hash": "abc"})
        self.assertTrue(birth["provisional"])
        self.assertFalse(birth["proven_on_live_task"])
        self.assertFalse(birth["fixture_counts_as_live"])
        self.assertEqual(birth["silent_skips"], 0)



if __name__ == "__main__":
    unittest.main()
