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


class ExpansionAuditTests(unittest.TestCase):
    def _plan(self):
        return expansion_planner(
            action="plan", goal="g", domains=["legal"],
            existing_departments=["music"])

    def test_audit_clean_plan_fixed_false(self):
        plan = self._plan()
        out = expansion_planner(action="audit", receipt=plan)
        self.assertTrue(out["ok"])
        self.assertEqual(out["verdict"], "clean")
        self.assertEqual(out["critical_count"], 0)
        self.assertFalse(out["fixed"])
        self.assertFalse(out["ack_is_fix"])
        self.assertTrue(out["receipt_only"])
        self.assertEqual(out["audited_receipt_hash"],
                         plan["receipt_hash"])

    def test_audit_hash_tamper_critical(self):
        forged = dict(self._plan(), new_count=999)
        out = expansion_planner(action="audit", receipt=forged)
        self.assertEqual(out["verdict"], "findings")
        codes = [f["code"] for f in out["findings"]]
        self.assertIn("receipt_hash_mismatch", codes)
        self.assertIn("receipt_hash_mismatch",
                      out["remediation_owed"])

    def test_audit_sha_consistency(self):
        plan = self._plan()
        ok = expansion_planner(
            action="audit", receipt=plan,
            expected_sha=plan["receipt_hash"][:12])
        self.assertEqual(ok["verdict"], "clean")
        bad = expansion_planner(
            action="audit", receipt=plan,
            expected_sha="0" * 12)
        codes = [f["code"] for f in bad["findings"]]
        self.assertIn("sha_inconsistent", codes)

    def test_audit_strict_bool_flags(self):
        plan = dict(self._plan(), built="false", live=0)
        out = expansion_planner(action="audit", receipt=plan)
        codes = [f["code"] for f in out["findings"]]
        self.assertIn("built_not_strict_bool", codes)
        self.assertIn("live_not_strict_bool", codes)
        out = expansion_planner(action="audit",
                                receipt=self._plan(),
                                fixture="true")
        self.assertFalse(out["ok"])

    def test_audit_fixture_never_live(self):
        plan = dict(self._plan(), live=True)
        out = expansion_planner(action="audit", receipt=plan,
                                fixture=True)
        codes = [f["code"] for f in out["findings"]]
        self.assertIn("fixture_claimed_live", codes)
        self.assertIn("live_claimed", codes)
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])

    def test_audit_existing_department_and_birth_claims(self):
        plan = self._plan()
        name = plan["new_departments"][0]["name"]
        out = expansion_planner(
            action="audit", receipt=plan,
            existing_departments=[name])
        codes = [f["code"] for f in out["findings"]]
        self.assertIn("department_not_beyond_existing", codes)

    def test_dispatch_no_sender_receipt_only_masked(self):
        out = expansion_planner(
            action="dispatch_audit", receipt=self._plan(),
            recipient="someone@example.com")
        self.assertTrue(out["ok"])
        self.assertFalse(out["sent"])
        self.assertEqual(out["status"],
                         "sealed_not_sent_no_sender")
        self.assertEqual(out["recipient_masked"],
                         "s***@example.com")
        self.assertNotIn("someone@", json.dumps(out))
        self.assertTrue(out["packet"]["sealed"])
        verdict = expansion_planner(
            action="verify_packet", packet=out["packet"])
        self.assertTrue(verdict["valid"])

    def test_dispatch_injected_sender_strict_accept(self):
        seen = []
        out = expansion_planner(
            action="dispatch_audit", receipt=self._plan(),
            recipient="ops-team", now=1000,
            sender=lambda pkt: seen.append(pkt) or True)
        self.assertTrue(out["sent"])
        self.assertEqual(out["status"], "sent_sender_accepted")
        self.assertEqual(seen[0]["recipient_masked"], "op***")
        self.assertNotIn("ops-team", json.dumps(out))
        # Truthy-but-not-strict acceptance is not acceptance.
        out = expansion_planner(
            action="dispatch_audit", receipt=self._plan(),
            recipient="ops-team", now=1000,
            sender=lambda pkt: {"accepted": "yes"})
        self.assertFalse(out["sent"])
        out = expansion_planner(
            action="dispatch_audit", receipt=self._plan(),
            recipient="ops-team", now=1000,
            sender=lambda pkt: 1)
        self.assertFalse(out["sent"])

    def test_dispatch_sender_failure_named_not_sent(self):
        def boom(pkt):
            raise RuntimeError("down")
        out = expansion_planner(
            action="dispatch_audit", receipt=self._plan(),
            recipient="ops", sender=boom)
        self.assertFalse(out["sent"])
        self.assertEqual(out["sender_error"], "RuntimeError")

    def test_dispatch_dedupe_cooldown(self):
        plan = self._plan()
        first = expansion_planner(
            action="dispatch_audit", receipt=plan,
            recipient="ops@example.com", now=1000,
            sender=lambda pkt: True)
        self.assertTrue(first["sent"])
        calls = []
        second = expansion_planner(
            action="dispatch_audit", receipt=plan,
            recipient="ops@example.com", now=2000,
            cooldown_seconds=3600,
            prior_dispatches=[{
                "dedupe_key": first["dedupe_key"],
                "dispatched_at": first["dispatched_at"]}],
            sender=lambda pkt: calls.append(pkt) or True)
        self.assertFalse(second["sent"])
        self.assertEqual(second["status"], "suppressed_duplicate")
        self.assertEqual(second["suppressed_reason"],
                         "duplicate_within_cooldown")
        self.assertEqual(calls, [])
        # After cooldown the same packet may dispatch again.
        third = expansion_planner(
            action="dispatch_audit", receipt=plan,
            recipient="ops@example.com", now=100000,
            cooldown_seconds=3600,
            prior_dispatches=[{
                "dedupe_key": first["dedupe_key"],
                "dispatched_at": first["dispatched_at"]}],
            sender=lambda pkt: True)
        self.assertTrue(third["sent"])

    def test_dispatch_fixture_sender_not_called(self):
        calls = []
        out = expansion_planner(
            action="dispatch_audit", receipt=self._plan(),
            recipient="ops@example.com", fixture=True,
            sender=lambda pkt: calls.append(pkt) or True)
        self.assertFalse(out["sent"])
        self.assertEqual(out["status"], "fixture_sealed_not_sent")
        self.assertEqual(calls, [])
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])

    def test_dispatch_hash_inconsistent_refused(self):
        forged = dict(self._plan(), new_count=999)
        out = expansion_planner(
            action="dispatch_audit", receipt=forged,
            recipient="ops@example.com",
            sender=lambda pkt: True)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "refused")

    def test_packet_tamper_verify_fails(self):
        out = expansion_planner(
            action="dispatch_audit", receipt=self._plan(),
            recipient="ops@example.com")
        pkt = dict(out["packet"], fixed=True)
        verdict = expansion_planner(action="verify_packet",
                                    packet=pkt)
        self.assertFalse(verdict["valid"])
        self.assertIn("packet_hash_mismatch", verdict["critical"])
        self.assertIn("packet_claims_fixed", verdict["critical"])

    def test_ack_is_not_a_fix(self):
        plan = dict(self._plan(), silent_skips=3)
        # Re-seal hash so dispatch proceeds with findings owed.
        import hashlib as _h
        body = {k: v for k, v in plan.items()
                if k not in ("ok", "action", "receipt_hash")}
        plan["receipt_hash"] = _h.sha256(json.dumps(
            body, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        disp = expansion_planner(
            action="dispatch_audit", receipt=plan,
            recipient="ops@example.com")
        self.assertTrue(disp["ok"])
        ack = expansion_planner(
            action="ack_audit", packet=disp["packet"],
            acknowledged=True,
            acknowledged_by="lead@example.com")
        self.assertTrue(ack["ok"])
        self.assertTrue(ack["acknowledged"])
        self.assertFalse(ack["fixed"])
        self.assertFalse(ack["ack_is_fix"])
        self.assertTrue(ack["remediation_still_owed"])
        self.assertIn("silent_skips_nonzero",
                      ack["remediation_owed"])
        self.assertEqual(ack["acknowledged_by_masked"],
                         "l***@example.com")
        self.assertNotIn("lead@", json.dumps(ack))

    def test_ack_strict_bool_and_tampered_packet(self):
        disp = expansion_planner(
            action="dispatch_audit", receipt=self._plan(),
            recipient="ops@example.com")
        out = expansion_planner(
            action="ack_audit", packet=disp["packet"],
            acknowledged="yes")
        self.assertFalse(out["ok"])
        pkt = dict(disp["packet"], verdict="clean")
        out = expansion_planner(
            action="ack_audit", packet=pkt, acknowledged=True)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "refused")

    def test_audit_secret_refused_not_echoed(self):
        plan = dict(self._plan(),
                    goal="api_key=" + chr(39) + "supersecretvalue123"
                    + chr(39))
        out = expansion_planner(action="audit", receipt=plan)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))
        out = expansion_planner(
            action="dispatch_audit", receipt=self._plan(),
            recipient="api_key=" + chr(39)
            + "supersecretvalue123" + chr(39))
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))

    def test_audit_plain_words_and_status(self):
        out = expansion_planner(query="audit the expansion plan",
                                receipt=self._plan())
        self.assertEqual(out["action"], "audit")
        status = expansion_planner()
        for act in ("audit", "dispatch_audit", "ack_audit",
                    "verify_packet"):
            self.assertIn(act, status["actions"])


class ExpansionAuditDeliveryTests(unittest.TestCase):
    def _packet(self, **kw):
        plan = expansion_planner(
            action="plan", goal="g", domains=["legal"],
            existing_departments=["music"])
        disp = expansion_planner(
            action="dispatch_audit", receipt=plan,
            recipient="ops@example.com", **kw)
        return plan, disp

    def test_deliver_no_sender_receipt_only_masked(self):
        _, disp = self._packet()
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"])
        self.assertTrue(out["ok"])
        self.assertFalse(out["delivered"])
        self.assertFalse(out["sent"])
        self.assertEqual(out["status"],
                         "sealed_not_delivered_no_sender")
        self.assertEqual(out["recipient_masked"],
                         "o***@example.com")
        self.assertNotIn("ops@", json.dumps(out))
        self.assertFalse(out["fixed"])
        self.assertFalse(out["delivery_is_fix"])
        verdict = expansion_planner(
            action="verify_delivery", delivery_receipt=out)
        self.assertTrue(verdict["valid"])

    def test_deliver_injected_sender_strict_accept(self):
        _, disp = self._packet()
        seen = []
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            recipient="ops@example.com", now=1000,
            sender=lambda env: seen.append(env) or True)
        self.assertTrue(out["delivered"])
        self.assertEqual(out["status"],
                         "delivered_sender_accepted")
        self.assertEqual(seen[0]["recipient_masked"],
                         "o***@example.com")
        self.assertNotIn("ops@", json.dumps(seen))
        self.assertEqual(out["delivered_at"], 1000)
        for bad in ({"accepted": "yes"}, {"delivered": 1}, 1,
                    "true"):
            out = expansion_planner(
                action="deliver_audit", packet=disp["packet"],
                now=1000, sender=lambda env, b=bad: b)
            self.assertFalse(out["delivered"], bad)
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            now=1000, sender=lambda env: {"delivered": True})
        self.assertTrue(out["delivered"])

    def test_deliver_sender_failure_named_not_delivered(self):
        _, disp = self._packet()
        def boom(env):
            raise RuntimeError("down")
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            sender=boom)
        self.assertFalse(out["delivered"])
        self.assertEqual(out["sender_error"], "RuntimeError")

    def test_deliver_recipient_mismatch_refused(self):
        _, disp = self._packet()
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            recipient="lead@example.com",
            sender=lambda env: True)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "refused")

    def test_deliver_tampered_packet_refused_hash(self):
        _, disp = self._packet()
        pkt = dict(disp["packet"], fixed=True)
        out = expansion_planner(
            action="deliver_audit", packet=pkt,
            sender=lambda env: True)
        self.assertFalse(out["ok"])
        self.assertIn("packet_hash_mismatch", out["error"])

    def test_deliver_dispatch_receipt_hash_verified(self):
        _, disp = self._packet()
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            dispatch_receipt=disp, now=1000,
            sender=lambda env: True)
        self.assertTrue(out["delivered"])
        self.assertFalse(out["dispatch_sent"])
        forged = dict(disp, sent=True)
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            dispatch_receipt=forged, sender=lambda env: True)
        self.assertFalse(out["ok"])
        self.assertIn("hash mismatch", out["error"])

    def test_deliver_dedupe_cooldown(self):
        _, disp = self._packet()
        first = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            now=1000, sender=lambda env: True)
        self.assertTrue(first["delivered"])
        calls = []
        second = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            now=2000, cooldown_seconds=3600,
            prior_deliveries=[{
                "delivery_key": first["delivery_key"],
                "delivered": True,
                "delivered_at": first["delivered_at"]}],
            sender=lambda env: calls.append(env) or True)
        self.assertFalse(second["delivered"])
        self.assertEqual(second["status"], "suppressed_duplicate")
        self.assertEqual(calls, [])
        # Duplicate without clock evidence also suppresses.
        third = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            prior_deliveries=[{
                "delivery_key": first["delivery_key"],
                "delivered": True, "delivered_at": 1000}],
            sender=lambda env: True)
        self.assertEqual(third["suppressed_reason"],
                         "duplicate_without_clock_evidence")
        # After cooldown, delivery may happen again.
        fourth = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            now=100000, cooldown_seconds=3600,
            prior_deliveries=[{
                "delivery_key": first["delivery_key"],
                "delivered": True, "delivered_at": 1000}],
            sender=lambda env: True)
        self.assertTrue(fourth["delivered"])
        # Non-strict prior delivered flag is unusable evidence.
        bad = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            now=100000,
            prior_deliveries=[{
                "delivery_key": first["delivery_key"],
                "delivered": "yes", "delivered_at": 1000}],
            sender=lambda env: True)
        self.assertFalse(bad["ok"])

    def test_deliver_fixture_never_live(self):
        _, disp = self._packet(fixture=True)
        calls = []
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            fixture=True,
            sender=lambda env: calls.append(env) or True)
        self.assertFalse(out["delivered"])
        self.assertEqual(out["status"],
                         "fixture_sealed_not_delivered")
        self.assertEqual(calls, [])
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        # Fixture packet presented as live delivery is refused.
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            sender=lambda env: True)
        self.assertFalse(out["ok"])
        # Strict-bool fixture only.
        _, disp2 = self._packet()
        out = expansion_planner(
            action="deliver_audit", packet=disp2["packet"],
            fixture="true", sender=lambda env: True)
        self.assertFalse(out["ok"])

    def test_verify_delivery_tamper_and_claims(self):
        _, disp = self._packet()
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            now=1000, sender=lambda env: True)
        verdict = expansion_planner(
            action="verify_delivery", delivery_receipt=out)
        self.assertTrue(verdict["valid"])
        self.assertTrue(verdict["delivered"])
        self.assertFalse(verdict["fixed"])
        forged = dict(out, fixed=True)
        verdict = expansion_planner(
            action="verify_delivery", delivery_receipt=forged)
        self.assertFalse(verdict["valid"])
        self.assertIn("receipt_hash_mismatch", verdict["critical"])
        self.assertIn("delivery_claims_fixed", verdict["critical"])
        forged = dict(out, delivered="yes")
        verdict = expansion_planner(
            action="verify_delivery", delivery_receipt=forged)
        self.assertIn("delivered_not_strict_bool",
                      verdict["critical"])

    def test_ack_delivery_is_not_a_fix(self):
        plan = expansion_planner(
            action="plan", goal="g", domains=["legal"],
            existing_departments=["music"])
        plan = dict(plan, silent_skips=3)
        import hashlib as _h
        body = {k: v for k, v in plan.items()
                if k not in ("ok", "action", "receipt_hash")}
        plan["receipt_hash"] = _h.sha256(json.dumps(
            body, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        disp = expansion_planner(
            action="dispatch_audit", receipt=plan,
            recipient="ops@example.com")
        delivery = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            now=1000, sender=lambda env: True)
        self.assertTrue(delivery["delivered"])
        self.assertTrue(delivery["remediation_still_owed"])
        ack = expansion_planner(
            action="ack_delivery", delivery_receipt=delivery,
            acknowledged=True,
            acknowledged_by="lead@example.com")
        self.assertTrue(ack["ok"])
        self.assertTrue(ack["acknowledged"])
        self.assertTrue(ack["delivered"])
        self.assertFalse(ack["fixed"])
        self.assertFalse(ack["ack_is_fix"])
        self.assertFalse(ack["delivery_is_fix"])
        self.assertTrue(ack["remediation_still_owed"])
        self.assertIn("silent_skips_nonzero",
                      ack["remediation_owed"])
        self.assertEqual(ack["acknowledged_by_masked"],
                         "l***@example.com")
        self.assertNotIn("lead@", json.dumps(ack))

    def test_ack_delivery_strict_bool_and_tamper(self):
        _, disp = self._packet()
        delivery = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            now=1000, sender=lambda env: True)
        out = expansion_planner(
            action="ack_delivery", delivery_receipt=delivery,
            acknowledged="yes")
        self.assertFalse(out["ok"])
        forged = dict(delivery, delivered=False)
        out = expansion_planner(
            action="ack_delivery", delivery_receipt=forged,
            acknowledged=True)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "refused")

    def test_delivery_secret_refused_not_echoed(self):
        _, disp = self._packet()
        out = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            recipient="api_key=" + chr(39)
            + "supersecretvalue123" + chr(39),
            sender=lambda env: True)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))

    def test_delivery_plain_words_and_status(self):
        _, disp = self._packet()
        out = expansion_planner(
            query="deliver the expansion audit packet",
            packet=disp["packet"])
        self.assertEqual(out["action"], "deliver_audit")
        self.assertFalse(out["delivered"])
        status = expansion_planner()
        for act in ("deliver_audit", "verify_delivery",
                    "ack_delivery"):
            self.assertIn(act, status["actions"])


class ExpansionAuditWatchTests(unittest.TestCase):
    def _delivery(self, now=1000, owed=False, sender=True):
        plan = expansion_planner(
            action="plan", goal="g", domains=["legal"],
            existing_departments=["music"])
        if owed:
            plan = dict(plan, silent_skips=3)
            import hashlib as _h
            body = {k: v for k, v in plan.items()
                    if k not in ("ok", "action", "receipt_hash")}
            plan["receipt_hash"] = _h.sha256(json.dumps(
                body, sort_keys=True,
                separators=(",", ":")).encode()).hexdigest()
        disp = expansion_planner(
            action="dispatch_audit", receipt=plan,
            recipient="ops@example.com")
        kw = {"sender": (lambda env: True)} if sender else {}
        return expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            now=now, **kw)

    def _ack(self, delivery, acked=True):
        return expansion_planner(
            action="ack_delivery", delivery_receipt=delivery,
            acknowledged=acked,
            acknowledged_by="lead@example.com")

    def _watch(self, deliveries, acks=None, now=2000, **kw):
        return expansion_planner(
            action="watch_audit_delivery",
            deliveries=deliveries, delivery_acks=acks or [],
            now=now, **kw)

    def test_watch_unacked_within_sla(self):
        d = self._delivery(now=1000)
        out = self._watch([d], now=2000, ack_sla_seconds=3600)
        self.assertTrue(out["ok"])
        self.assertEqual(out["entries"][0]["state"],
                         "delivered_unacked_within_sla")
        self.assertEqual(out["counts"]["accounted"], 1)
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["sent"])
        self.assertFalse(out["watch_is_fix"])
        self.assertFalse(out["plan_is_bytes"])

    def test_watch_ack_overdue_escalation_plan_only(self):
        d = self._delivery(now=1000)
        out = self._watch([d], now=100000, ack_sla_seconds=3600)
        self.assertEqual(out["verdict"], "escalate")
        self.assertEqual(out["entries"][0]["state"], "ack_overdue")
        self.assertEqual(out["escalations"][0]["reason"],
                         "ack_overdue")
        self.assertEqual(
            out["escalations"][0]["recipient_masked"],
            "o***@example.com")
        self.assertNotIn("ops@", json.dumps(out))
        # Escalation is a plan: nothing was sent or fixed.
        self.assertFalse(out["escalated"])
        self.assertFalse(out["delivered_by_watch"])
        self.assertFalse(out["fixed"])

    def test_watch_acked_remediation_owed_then_overdue(self):
        d = self._delivery(now=1000, owed=True)
        self.assertTrue(d["remediation_still_owed"])
        ack = self._ack(d)
        out = self._watch([d], [ack], now=2000,
                          remediation_sla_seconds=3600)
        self.assertEqual(out["entries"][0]["state"],
                         "acked_remediation_owed")
        self.assertEqual(out["counts"]["acked"], 1)
        out = self._watch([d], [ack], now=100000,
                          remediation_sla_seconds=3600)
        self.assertEqual(out["entries"][0]["state"],
                         "remediation_overdue")
        self.assertEqual(out["verdict"], "escalate")
        self.assertFalse(out["ack_is_fix"])

    def test_watch_acked_no_remediation_clear_not_fixed(self):
        d = self._delivery(now=1000)
        out = self._watch([d], [self._ack(d)], now=100000)
        self.assertEqual(out["entries"][0]["state"],
                         "acked_no_remediation_owed")
        self.assertEqual(out["verdict"], "clear")
        self.assertFalse(out["fixed"])
        verdict = expansion_planner(
            action="verify_audit_watch", watch_receipt=out)
        self.assertTrue(verdict["valid"])

    def test_watch_invalid_delivery_named_accounted(self):
        d = self._delivery(now=1000)
        forged = dict(d, delivered=False)
        out = self._watch([forged, "junk", d], now=2000)
        self.assertEqual(out["counts"]["total"], 3)
        self.assertEqual(out["counts"]["accounted"], 3)
        self.assertEqual(out["counts"]["invalid"], 2)
        self.assertEqual(out["entries"][0]["state"],
                         "invalid_delivery")
        self.assertEqual(out["silent_skips"], 0)
        self.assertEqual(out["verdict"], "escalate")

    def test_watch_fixture_never_live(self):
        plan = expansion_planner(
            action="plan", goal="g", domains=["legal"],
            existing_departments=["music"])
        disp = expansion_planner(
            action="dispatch_audit", receipt=plan,
            recipient="ops@example.com", fixture=True)
        fx_delivery = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            fixture=True, sender=lambda env: True)
        self.assertFalse(fx_delivery["delivered"])
        out = self._watch([fx_delivery], now=100000)
        self.assertEqual(out["entries"][0]["state"],
                         "fixture_not_live")
        self.assertEqual(out["escalation_count"], 0)
        # Fixture watch of a live delivered receipt is named.
        live = self._delivery(now=1000)
        out = self._watch([live], now=2000, fixture=True)
        self.assertEqual(out["entries"][0]["state"],
                         "fixture_watch_of_live_delivery")
        out = self._watch([live], now=2000, fixture="true")
        self.assertFalse(out["ok"])

    def test_watch_clock_missing_and_future(self):
        plan = expansion_planner(
            action="plan", goal="g", domains=["legal"],
            existing_departments=["music"])
        disp = expansion_planner(
            action="dispatch_audit", receipt=plan,
            recipient="ops@example.com")
        no_clock = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            sender=lambda env: True)
        self.assertTrue(no_clock["delivered"])
        self.assertIsNone(no_clock["delivered_at"])
        out = self._watch([no_clock], now=2000)
        self.assertEqual(out["entries"][0]["state"],
                         "clock_evidence_missing")
        future = self._delivery(now=999999)
        out = self._watch([future], now=2000)
        self.assertEqual(out["entries"][0]["state"],
                         "future_timestamp")

    def test_watch_duplicates_orphan_and_invalid_acks(self):
        d = self._delivery(now=1000)
        ack = self._ack(d)
        orphan = dict(ack)
        import hashlib as _h
        orphan["delivery_key"] = "0" * 64
        body = {k: v for k, v in orphan.items()
                if k not in ("ok", "action", "receipt_hash")}
        orphan["receipt_hash"] = _h.sha256(json.dumps(
            body, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        bad_ack = dict(ack, acknowledged=False)
        out = self._watch([d, d], [ack, ack, orphan, bad_ack],
                          now=2000)
        self.assertEqual(out["counts"]["duplicates_named"], 1)
        self.assertEqual(out["counts"]["duplicate_acks"], 1)
        self.assertEqual(out["counts"]["orphan_acks"], 1)
        self.assertEqual(out["counts"]["invalid_acks"], 1)
        self.assertEqual(out["entries"][1]["state"],
                         "duplicate_delivery")
        self.assertEqual(out["counts"]["acked"], 1)

    def test_watch_ack_refused_still_unacked(self):
        d = self._delivery(now=1000)
        out = self._watch([d], [self._ack(d, acked=False)],
                          now=100000, ack_sla_seconds=3600)
        self.assertEqual(out["entries"][0]["state"], "ack_overdue")
        self.assertIn("ack_refused", out["entries"][0]["codes"])
        self.assertEqual(out["counts"]["unacked"], 1)

    def test_watch_now_and_sla_strict(self):
        d = self._delivery(now=1000)
        out = expansion_planner(action="watch_audit_delivery",
                                deliveries=[d])
        self.assertFalse(out["ok"])  # no clock, no verdict
        for bad in (True, -1, 2592001, 1.5, "soon"):
            out = self._watch([d], ack_sla_seconds=bad)
            self.assertFalse(out["ok"], bad)
        out = self._watch([d], ack_sla_seconds="3600")
        self.assertTrue(out["ok"])
        out = self._watch([], now=2000)
        self.assertFalse(out["ok"])  # empty != all-clear

    def test_watch_not_delivered_and_suppressed(self):
        d = self._delivery(now=1000, sender=False)
        self.assertFalse(d["delivered"])
        out = self._watch([d], now=2000)
        self.assertEqual(out["entries"][0]["state"],
                         "not_delivered")
        self.assertEqual(out["verdict"], "escalate")
        self.assertFalse(out["sent"])

    def test_watch_secret_and_unmasked_recipient(self):
        d = self._delivery(now=1000)
        secret = dict(d, note="api_key='supersecretvalue123'")
        out = self._watch([secret], now=2000)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))
        raw = dict(d, recipient_masked="ops@example.com")
        import hashlib as _h
        body = {k: v for k, v in raw.items()
                if k not in ("ok", "action", "receipt_hash")}
        raw["receipt_hash"] = _h.sha256(json.dumps(
            body, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        out = self._watch([raw], now=2000)
        self.assertIn("recipient_not_masked",
                      out["entries"][0]["codes"])
        self.assertNotIn("ops@example.com", json.dumps(out))

    def test_verify_watch_tamper_and_claims(self):
        d = self._delivery(now=1000)
        out = self._watch([d], now=100000, ack_sla_seconds=3600)
        for forged, code in (
                (dict(out, fixed=True), "watch_claims_fixed"),
                (dict(out, escalated=True),
                 "watch_claims_it_sent_or_escalated"),
                (dict(out, watch_is_fix=True),
                 "watch_claimed_as_fix"),
                (dict(out, silent_skips=2),
                 "silent_skips_nonzero")):
            verdict = expansion_planner(
                action="verify_audit_watch", watch_receipt=forged)
            self.assertFalse(verdict["valid"])
            self.assertIn(code, verdict["critical"])
            self.assertIn("receipt_hash_mismatch",
                          verdict["critical"])

    def test_ack_watch_is_not_a_fix(self):
        d = self._delivery(now=1000, owed=True)
        watch = self._watch([d], now=100000,
                            ack_sla_seconds=3600)
        ack = expansion_planner(
            action="ack_audit_watch", watch_receipt=watch,
            acknowledged=True,
            acknowledged_by="lead@example.com")
        self.assertTrue(ack["ok"])
        self.assertTrue(ack["acknowledged"])
        self.assertFalse(ack["fixed"])
        self.assertFalse(ack["watch_is_fix"])
        self.assertIn("ack_overdue",
                      ack["escalations_still_owed"])
        self.assertTrue(ack["remediation_still_owed"])
        self.assertEqual(ack["acknowledged_by_masked"],
                         "l***@example.com")
        self.assertNotIn("lead@", json.dumps(ack))
        bad = expansion_planner(
            action="ack_audit_watch", watch_receipt=watch,
            acknowledged="yes")
        self.assertFalse(bad["ok"])
        forged = dict(watch, verdict="clear")
        bad = expansion_planner(
            action="ack_audit_watch", watch_receipt=forged,
            acknowledged=True)
        self.assertFalse(bad["ok"])

    def test_watch_plain_words_and_status(self):
        d = self._delivery(now=1000)
        out = expansion_planner(
            query="watch the expansion audit deliveries",
            deliveries=[d], now=2000)
        self.assertEqual(out["action"], "watch_audit_delivery")
        self.assertFalse(out["sent"])
        status = expansion_planner()
        for act in ("watch_audit_delivery",
                    "verify_audit_watch", "ack_audit_watch"):
            self.assertIn(act, status["actions"])


class ExpansionAuditEscalationTests(unittest.TestCase):
    def _watch(self, owed=False, acked=False, now=100000,
               fixture=False):
        plan = expansion_planner(
            action="plan", goal="g", domains=["legal"],
            existing_departments=["music"])
        if owed:
            plan = dict(plan, silent_skips=3)
            import hashlib as _h
            body = {k: v for k, v in plan.items()
                    if k not in ("ok", "action", "receipt_hash")}
            plan["receipt_hash"] = _h.sha256(json.dumps(
                body, sort_keys=True,
                separators=(",", ":")).encode()).hexdigest()
        disp = expansion_planner(
            action="dispatch_audit", receipt=plan,
            recipient="ops@example.com", fixture=fixture)
        delivery = expansion_planner(
            action="deliver_audit", packet=disp["packet"],
            now=1000, fixture=fixture,
            sender=None if fixture else (lambda env: True))
        acks = []
        if acked:
            acks = [expansion_planner(
                action="ack_delivery",
                delivery_receipt=delivery, acknowledged=True,
                acknowledged_by="lead@example.com")]
        return expansion_planner(
            action="watch_audit_delivery",
            deliveries=[delivery], delivery_acks=acks, now=now,
            ack_sla_seconds=3600, fixture=fixture)

    def _escalate(self, watch, **kw):
        kw.setdefault("recipient", "oncall@example.com")
        return expansion_planner(
            action="escalate_audit_watch", watch_receipt=watch,
            **kw)

    def test_escalate_no_sender_receipt_only_masked(self):
        watch = self._watch()
        self.assertEqual(watch["verdict"], "escalate")
        out = self._escalate(watch, now=100100)
        self.assertTrue(out["ok"])
        self.assertEqual(out["status"],
                         "sealed_not_escalated_no_sender")
        self.assertFalse(out["escalated"])
        self.assertFalse(out["sent"])
        self.assertEqual(out["recipient_masked"],
                         "o***@example.com")
        self.assertNotIn("oncall@", json.dumps(out))
        self.assertEqual(out["counts"]["accounted"],
                         out["counts"]["total"])
        self.assertEqual(out["silent_skips"], 0)
        self.assertFalse(out["escalation_is_fix"])
        self.assertFalse(out["plan_is_bytes"])

    def test_escalate_injected_sender_strict_accept(self):
        watch = self._watch()
        seen = []
        out = self._escalate(
            watch, now=100100,
            sender=lambda env: seen.append(env) or True)
        self.assertTrue(out["escalated"])
        self.assertEqual(out["status"],
                         "escalated_sender_accepted")
        self.assertEqual(out["escalated_at"], 100100)
        self.assertEqual(seen[0]["recipient_masked"],
                         "o***@example.com")
        self.assertNotIn("oncall@", json.dumps(seen))
        for weak in ("yes", 1, {"accepted": "true"}, {}):
            out = self._escalate(watch, now=100100,
                                 sender=lambda env, w=weak: w)
            self.assertFalse(out["escalated"], weak)
            self.assertEqual(out["status"],
                             "sender_did_not_accept")

    def test_escalate_sender_failure_named_not_escalated(self):
        watch = self._watch()

        def boom(env):
            raise RuntimeError("down")

        out = self._escalate(watch, now=100100, sender=boom)
        self.assertFalse(out["escalated"])
        self.assertEqual(out["sender_error"], "RuntimeError")
        self.assertNotIn('"down"', json.dumps(out))

    def test_escalate_clear_watch_calls_no_sender(self):
        watch = self._watch(acked=True, now=2000)
        self.assertEqual(watch["escalation_count"], 0)
        calls = []
        out = self._escalate(
            watch, now=2100,
            sender=lambda env: calls.append(env) or True)
        self.assertEqual(out["status"], "no_escalation_owed")
        self.assertFalse(out["escalated"])
        self.assertEqual(calls, [])
        verdict = expansion_planner(
            action="verify_escalation", escalation_receipt=out)
        self.assertTrue(verdict["valid"])

    def test_escalate_tampered_watch_refused(self):
        watch = self._watch()
        forged = dict(watch, verdict="clear")
        out = self._escalate(forged, sender=lambda env: True)
        self.assertFalse(out["ok"])
        self.assertIn("watch receipt invalid", out["error"])

    def test_escalate_watch_ack_never_cancels(self):
        watch = self._watch(owed=True)
        wack = expansion_planner(
            action="ack_audit_watch", watch_receipt=watch,
            acknowledged=True,
            acknowledged_by="lead@example.com")
        out = self._escalate(watch, now=100100,
                             watch_ack_receipt=wack,
                             sender=lambda env: True)
        self.assertTrue(out["escalated"])
        self.assertTrue(out["watch_acknowledged"])
        self.assertTrue(out["remediation_still_owed"])
        self.assertFalse(out["ack_is_fix"])
        other = self._watch(now=200000)
        bad_ack = expansion_planner(
            action="ack_audit_watch", watch_receipt=other,
            acknowledged=True)
        out = self._escalate(watch, watch_ack_receipt=bad_ack)
        self.assertFalse(out["ok"])
        self.assertIn("watch_ack_names_a_different_watch",
                      out["error"])

    def test_escalate_dedupe_cooldown(self):
        watch = self._watch()
        first = self._escalate(watch, now=100100,
                               sender=lambda env: True)
        prior = [{"escalation_key": first["escalation_key"],
                  "escalated": True, "escalated_at": 100100}]
        calls = []
        out = self._escalate(
            watch, now=100200, prior_escalations=prior,
            cooldown_seconds=3600,
            sender=lambda env: calls.append(env) or True)
        self.assertEqual(out["status"], "suppressed_duplicate")
        self.assertEqual(out["suppressed_reason"],
                         "duplicate_within_cooldown")
        self.assertEqual(calls, [])
        out = self._escalate(watch, prior_escalations=prior,
                             sender=lambda env: True)
        self.assertEqual(out["suppressed_reason"],
                         "duplicate_without_clock_evidence")
        out = self._escalate(
            watch, now=200000, prior_escalations=prior,
            cooldown_seconds=3600, sender=lambda env: True)
        self.assertTrue(out["escalated"])
        bad = [dict(prior[0], escalated="yes")]
        out = self._escalate(watch, now=100200,
                             prior_escalations=bad)
        self.assertFalse(out["ok"])

    def test_escalate_fixture_never_live(self):
        watch = self._watch()
        calls = []
        out = self._escalate(
            watch, now=100100, fixture=True,
            sender=lambda env: calls.append(env) or True)
        self.assertEqual(out["status"],
                         "fixture_sealed_not_escalated")
        self.assertFalse(out["escalated"])
        self.assertEqual(calls, [])
        fx_watch = self._watch(fixture=True)
        out = self._escalate(fx_watch, sender=lambda env: True)
        self.assertFalse(out["ok"])  # fixture watch as live
        out = self._escalate(watch, fixture="true")
        self.assertFalse(out["ok"])

    def test_escalate_recipient_and_secret_refused(self):
        watch = self._watch()
        out = expansion_planner(
            action="escalate_audit_watch", watch_receipt=watch)
        self.assertFalse(out["ok"])  # recipient required
        secret = "api_key=supersecretvalue123"
        out = self._escalate(watch, recipient=secret)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))
        forged = dict(watch, note=secret)
        out = self._escalate(forged)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))

    def test_escalate_unmasked_plan_recipient_withheld(self):
        watch = self._watch()
        import hashlib as _h
        forged = json.loads(json.dumps(watch))
        forged["escalations"][0]["recipient_masked"] = \
            "ops@example.com"
        body = {k: v for k, v in forged.items()
                if k not in ("ok", "action", "receipt_hash")}
        forged["receipt_hash"] = _h.sha256(json.dumps(
            body, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        out = self._escalate(forged, now=100100)
        self.assertTrue(out["ok"])
        self.assertEqual(
            out["envelope"]["escalations"][0]
            ["recipient_masked"], "***")
        self.assertNotIn("ops@example.com", json.dumps(out))

    def test_verify_escalation_tamper_and_claims(self):
        watch = self._watch()
        out = self._escalate(watch, now=100100,
                             sender=lambda env: True)
        verdict = expansion_planner(
            action="verify_escalation", escalation_receipt=out)
        self.assertTrue(verdict["valid"])
        for forged, code in (
                (dict(out, fixed=True),
                 "escalation_claims_fixed"),
                (dict(out, escalation_is_fix=True),
                 "escalation_claimed_as_fix"),
                (dict(out, fixture=True),
                 "fixture_claimed_escalated_live"),
                (dict(out, silent_skips=2),
                 "silent_skips_nonzero"),
                (dict(out, status="sealed_not_escalated_no_sender"),
                 "escalated_without_sender_acceptance")):
            verdict = expansion_planner(
                action="verify_escalation",
                escalation_receipt=forged)
            self.assertFalse(verdict["valid"])
            self.assertIn(code, verdict["critical"])
            self.assertIn("receipt_hash_mismatch",
                          verdict["critical"])

    def test_ack_escalation_is_not_a_fix(self):
        watch = self._watch(owed=True)
        esc = self._escalate(watch, now=100100,
                             sender=lambda env: True)
        ack = expansion_planner(
            action="ack_escalation", escalation_receipt=esc,
            acknowledged=True,
            acknowledged_by="lead@example.com")
        self.assertTrue(ack["ok"])
        self.assertTrue(ack["acknowledged"])
        self.assertTrue(ack["escalated"])
        self.assertFalse(ack["fixed"])
        self.assertFalse(ack["escalation_is_fix"])
        self.assertIn("ack_overdue",
                      ack["escalations_still_owed"])
        self.assertTrue(ack["remediation_still_owed"])
        self.assertEqual(ack["acknowledged_by_masked"],
                         "l***@example.com")
        self.assertNotIn("lead@", json.dumps(ack))

    def test_ack_escalation_strict_bool_and_tamper(self):
        watch = self._watch()
        esc = self._escalate(watch, now=100100)
        bad = expansion_planner(
            action="ack_escalation", escalation_receipt=esc,
            acknowledged="yes")
        self.assertFalse(bad["ok"])
        forged = dict(esc, escalated=True)
        bad = expansion_planner(
            action="ack_escalation", escalation_receipt=forged,
            acknowledged=True)
        self.assertFalse(bad["ok"])

    def test_escalate_cooldown_caps_never_clamped(self):
        watch = self._watch()
        for bad in (True, -1, 86401, "soon"):
            out = self._escalate(watch, cooldown_seconds=bad)
            self.assertFalse(out["ok"], bad)
        out = self._escalate(watch, sender="not-callable")
        self.assertFalse(out["ok"])

    def test_escalation_plain_words_and_status(self):
        watch = self._watch()
        out = expansion_planner(
            query="escalate the expansion audit watch",
            watch_receipt=watch,
            recipient="oncall@example.com", now=100100)
        self.assertEqual(out["action"], "escalate_audit_watch")
        self.assertFalse(out["escalated"])  # no sender injected
        esc = out
        out = expansion_planner(
            query="verify the escalation",
            escalation_receipt=esc)
        self.assertEqual(out["action"], "verify_escalation")
        out = expansion_planner(
            query="acknowledge the escalation",
            escalation_receipt=esc, acknowledged=True)
        self.assertEqual(out["action"], "ack_escalation")
        status = expansion_planner()
        for act in ("escalate_audit_watch", "verify_escalation",
                    "ack_escalation"):
            self.assertIn(act, status["actions"])
