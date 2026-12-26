import json
import unittest

from nomorals.tools.scene_kernel import scene_kernel

SCENE = {
    "name": "harbour", "source": "fixture",
    "entities": [
        {"id": "tower", "kind": "mesh", "position": [0, 5, 0],
         "scale": [2, 10, 2], "material": "stone", "static": True},
        {"id": "boat", "kind": "prop", "position": [3, 0, -4],
         "velocity": [1, 0, 0], "material": "wood", "mass": 10},
        {"id": "ghost", "kind": "sprite", "position": [0, 1, -2],
         "material": "glass", "opacity": 0.5},
        {"id": "behind", "kind": "prop", "position": [0, 0, 50],
         "material": "wood"},
    ],
    "lights": [
        {"id": "sun", "kind": "directional", "intensity": 3,
         "casts_shadow": True},
        {"id": "lamp", "kind": "point", "position": [0, 3, 0],
         "intensity": 8},
    ],
    "camera": {"position": [0, 2, 10], "target": [0, 2, 0],
               "fov_degrees": 60, "near": 0.1, "far": 100},
    "physics": {"gravity": [0, -10, 0], "dt": 0.1},
}


class SceneKernelTests(unittest.TestCase):
    def test_status(self):
        out = scene_kernel()
        self.assertTrue(out["ok"])
        self.assertIn("render_plan", out["actions"])
        self.assertFalse(out["live"])
        self.assertTrue(out["simulation"])
        self.assertFalse(out["observation"])

    def test_scene_normalised_bounds_and_census(self):
        out = scene_kernel(action="scene", scene=SCENE)
        self.assertEqual(out["entities"], 4)
        self.assertEqual(out["by_kind"]["prop"], 2)
        self.assertIsNotNone(out["bounds"]["centroid"])
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])

    def test_entities_measured_duplicates_named(self):
        scene = dict(SCENE, entities=SCENE["entities"] + [
            {"id": "boat", "position": [0, 0, 0]}])
        out = scene_kernel(action="entities", scene=scene)
        self.assertEqual(out["duplicate_ids"], ["boat"])
        self.assertEqual(out["transparent_count"], 1)

    def test_lighting_inverse_square_and_dominant(self):
        out = scene_kernel(action="lighting", scene=SCENE)
        self.assertEqual(out["dominant"], "sun")
        self.assertEqual(out["shadow_casters"], 1)
        self.assertGreater(out["total_at_centroid"], 3)

    def test_lighting_no_lights_warned(self):
        out = scene_kernel(action="lighting",
                           scene=dict(SCENE, lights=[]))
        self.assertIn("no lights", out["warnings"][0])

    def test_camera_visibility_and_culling_reasons(self):
        out = scene_kernel(action="camera", scene=SCENE)
        visible = {r["id"] for r in out["visible"]}
        self.assertIn("tower", visible)
        culled = {r["id"]: r["reason"] for r in out["culled"]}
        self.assertEqual(culled.get("behind"), "outside_fov")

    def test_camera_degenerate_refused(self):
        scene = dict(SCENE, camera={"position": [0, 0, 0],
                                    "target": [0, 0, 0]})
        self.assertFalse(scene_kernel(action="camera",
                                      scene=scene)["ok"])

    def test_physics_deterministic_simulation_not_observation(self):
        a = scene_kernel(action="physics", scene=SCENE, steps=10)
        b = scene_kernel(action="physics", scene=SCENE, steps=10)
        self.assertEqual(a["receipt_hash"], b["receipt_hash"])
        self.assertTrue(a["simulation"])
        self.assertFalse(a["observation"])
        boat = [s for s in a["final_state"] if s["id"] == "boat"][0]
        self.assertAlmostEqual(boat["position"][0], 4.0)
        self.assertLess(boat["position"][1], 0)

    def test_physics_steps_cap_refused_by_name(self):
        out = scene_kernel(action="physics", scene=SCENE, steps=1001)
        self.assertFalse(out["ok"])
        self.assertIn("steps cap", out["error"])

    def test_render_plan_passes_order_budget_not_rendered(self):
        out = scene_kernel(action="render_plan", scene=SCENE,
                           triangle_budget=10)
        self.assertEqual(out["passes"][0], "shadow")
        self.assertFalse(out["rendered"])
        self.assertFalse(out["within_budget"])
        self.assertEqual(out["draw_order"][-1], "ghost")

    def test_validate_names_defects(self):
        scene = {"entities": [{"id": "x", "scale": [0, 1, 1],
                               "opacity": 2}],
                 "camera": {"fov_degrees": 200, "near": 5, "far": 1}}
        out = scene_kernel(action="validate", scene=scene)
        self.assertFalse(out["valid"])
        self.assertGreaterEqual(out["error_count"], 3)
        self.assertEqual(out["silent_skips"], 0)

    def test_validate_clean_scene(self):
        out = scene_kernel(action="validate", scene=SCENE)
        self.assertTrue(out["valid"], out["errors"])

    def test_verify_receipt_and_forgery(self):
        plan = scene_kernel(action="render_plan", scene=SCENE)
        self.assertTrue(scene_kernel(action="verify",
                                     receipt=plan)["valid"])
        forged = dict(plan, live=True, rendered=True)
        bad = scene_kernel(action="verify", receipt=forged)
        self.assertFalse(bad["valid"])

    def test_fixture_never_live(self):
        out = scene_kernel(action="scene", scene=SCENE)
        self.assertTrue(out["fixture"])
        self.assertFalse(out["fixture_counts_as_live"])
        self.assertFalse(out["live"])

    def test_entities_cap_refused_by_name(self):
        scene = {"entities": [{"id": str(i)} for i in range(501)]}
        out = scene_kernel(action="scene", scene=scene)
        self.assertFalse(out["ok"])
        self.assertIn("entities cap", out["error"])

    def test_secret_refused_not_echoed(self):
        scene = {"name": "api_key='supersecretvalue123'",
                 "entities": []}
        out = scene_kernel(action="scene", scene=scene)
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue", json.dumps(out))

    def test_plain_words_route(self):
        out = scene_kernel(query="render plan for this scene",
                           scene=SCENE)
        self.assertEqual(out["action"], "render_plan")
        out = scene_kernel(query="simulate physics please",
                           scene=SCENE, steps=1)
        self.assertEqual(out["action"], "physics")

    def test_unknown_action_named(self):
        out = scene_kernel(action="explode")
        self.assertFalse(out["ok"])
        self.assertIn("unknown action", out["error"])


class SceneAuditTests(unittest.TestCase):
    def audit(self, scene=SCENE, **kw):
        return scene_kernel(action="audit", scene=scene, **kw)

    def test_audit_baseline_fixture_info_not_live(self):
        out = self.audit()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["events"], [{"event": "baseline"}])
        codes = {f["code"] for f in out["findings"]}
        self.assertIn("fixture_scene_not_live", codes)
        self.assertIn("culled_entities", codes)
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        self.assertFalse(out["rendered"])
        self.assertFalse(out["external_send"])
        self.assertFalse(out["persisted"])
        self.assertIn("not_authenticity", out["hash_kind"])

    def test_audit_verify_rederives_and_rehash_forgery_fails(self):
        import hashlib
        out = self.audit(triangle_budget=10)
        self.assertEqual(out["verdict"], "fail")
        ok = scene_kernel(action="audit_verify", receipt=out)
        self.assertTrue(ok["valid"], ok)
        forged = dict(out, verdict="pass", findings=[])
        body = {k: v for k, v in forged.items()
                if k not in ("ok", "action", "receipt_hash")}
        forged["receipt_hash"] = hashlib.sha256(json.dumps(
            body, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False).encode()).hexdigest()
        bad = scene_kernel(action="audit_verify", receipt=forged)
        self.assertFalse(bad["valid"])
        self.assertIn("findings_mismatch", bad["critical"])
        self.assertIn("verdict_mismatch", bad["critical"])

    def test_audit_verify_claimed_live_rendered_critical(self):
        out = self.audit()
        bad = scene_kernel(action="audit_verify",
                           receipt=dict(out, live=True,
                                        rendered=True))
        self.assertFalse(bad["valid"])
        self.assertIn("fixture_claimed_live", bad["critical"])
        self.assertIn("audit_claimed_rendered", bad["critical"])
        bad2 = scene_kernel(action="audit_verify",
                            receipt=dict(out, live="yes"))
        self.assertIn("non_bool_live", bad2["critical"])

    def test_audit_policy_strict_bool_and_unknown_keys(self):
        out = self.audit(policy={"require_lights": "false"})
        self.assertFalse(out["ok"])
        self.assertIn("strict bool", out["error"])
        out = self.audit(policy={"send_alert": True})
        self.assertFalse(out["ok"])
        self.assertIn("unknown policy keys", out["error"])
        out = self.audit(policy={"max_culled": True})
        self.assertFalse(out["ok"])

    def test_audit_no_lights_policy_severity(self):
        scene = dict(SCENE, lights=[])
        out = self.audit(scene)
        finding = [f for f in out["findings"]
                   if f["code"] == "no_lights"][0]
        self.assertEqual(finding["severity"], "error")
        out = self.audit(scene, policy={"require_lights": False})
        finding = [f for f in out["findings"]
                   if f["code"] == "no_lights"][0]
        self.assertEqual(finding["severity"], "warning")

    def test_audit_over_budget_and_culled_limit(self):
        out = self.audit(policy={"triangle_budget": 10,
                                 "max_culled": 0})
        codes = {f["code"] for f in out["findings"]}
        self.assertIn("over_triangle_budget", codes)
        self.assertIn("culled_over_limit", codes)
        self.assertEqual(out["verdict"], "fail")

    def test_audit_delta_new_and_resolved_and_no_change(self):
        first = self.audit()
        same = self.audit(previous=first)
        self.assertEqual(same["events"], [{"event": "no_change"}])
        worse = self.audit(dict(SCENE, lights=[]), previous=first)
        events = {e["event"] for e in worse["events"]}
        self.assertIn("new_finding", events)
        self.assertIn("scene_changed", events)
        fixed = self.audit(previous=worse)
        events = {e["event"] for e in fixed["events"]}
        self.assertIn("finding_resolved", events)

    def test_audit_previous_tampered_or_live_refused(self):
        first = self.audit()
        out = self.audit(previous=dict(first, verdict="fail"))
        self.assertFalse(out["ok"])
        self.assertIn("receipt_hash mismatch", out["error"])
        out = self.audit(previous=dict(first, live=True))
        self.assertFalse(out["ok"])
        self.assertIn("claimed live", out["error"])

    def test_audit_secret_policy_and_previous_not_echoed(self):
        secret = "api_key='supersecretvalue123'"
        out = self.audit(policy={"require_lights": secret})
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue", json.dumps(out))
        first = self.audit()
        out = self.audit(previous=dict(first, note=secret))
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue", json.dumps(out))

    def test_audit_strict_scene_bools(self):
        scene = json.loads(json.dumps(SCENE))
        scene["entities"][0]["static"] = "false"
        out = self.audit(scene)
        self.assertFalse(out["ok"])
        self.assertIn("strict bool", out["error"])

    def test_audit_dedupe_and_deterministic(self):
        scene = dict(SCENE, entities=SCENE["entities"] * 2)
        a, b = self.audit(scene), self.audit(scene)
        self.assertEqual(a["receipt_hash"], b["receipt_hash"])
        keys = [(f["code"], f["severity"], f["detail"])
                for f in a["findings"]]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertIn("duplicate_entity_ids",
                      {f["code"] for f in a["findings"]})

    def test_audit_plain_words_and_status(self):
        out = scene_kernel(query="audit the scene", scene=SCENE)
        self.assertEqual(out["action"], "audit")
        out = scene_kernel(query="verify audit", receipt=out)
        self.assertEqual(out["action"], "audit_verify")
        self.assertTrue(out["valid"])
        status = scene_kernel()
        self.assertIn("audit", status["actions"])
        self.assertIn("over_triangle_budget",
                      status["audit_finding_codes"])



class SceneAuditDeliveryTests(unittest.TestCase):
    def audit(self, scene=SCENE, **kw):
        return scene_kernel(action="audit", scene=scene, **kw)

    def deliver(self, audit=None, envelope=None, **kw):
        env = {"recipients": ["Alice@Example.com",
                              "alice@example.com",
                              "+1 (555) 010-1234"],
               "channel": "email", "allow_fixture": True}
        env.update(envelope or {})
        return scene_kernel(
            action="audit_delivery",
            receipt=audit if audit is not None else self.audit(),
            envelope=env, **kw)

    def test_sealed_no_sender_masked_deduped(self):
        out = self.deliver()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "sealed_no_sender")
        self.assertFalse(out["external_send"])
        self.assertFalse(out["sender_outcome"]["sender_called"])
        self.assertEqual(out["envelope"]["recipient_count"], 2)
        self.assertEqual(
            out["envelope"]["duplicates_suppressed"], 1)
        masked = out["envelope"]["recipients_masked"]
        self.assertIn("a***@example.com", masked)
        self.assertIn("+***1234", masked)
        self.assertNotIn("alice@example.com",
                         json.dumps(out).lower())
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        self.assertFalse(out["ack_is_fix"])

    def test_fixture_blocked_without_allowance_sender_idle(self):
        calls = []
        out = self.deliver(envelope={"allow_fixture": False},
                           sender=lambda p: calls.append(p))
        self.assertEqual(out["status"],
                         "blocked_fixture_not_live")
        self.assertEqual(calls, [])
        self.assertFalse(out["external_send"])

    def test_dry_run_sender_not_called(self):
        calls = []
        out = self.deliver(envelope={"dry_run": True},
                           sender=lambda p: calls.append(p) or True)
        self.assertEqual(out["status"], "dry_run")
        self.assertEqual(calls, [])

    def test_injected_sender_ack_is_not_a_fix(self):
        audit = self.audit(triangle_budget=10)
        seen = []

        def sender(payload):
            seen.append(payload)
            return {"accepted": True, "acknowledged": True,
                    "message_id": "msg-1"}

        out = self.deliver(audit, sender=sender)
        self.assertEqual(out["status"], "sent_acknowledged")
        self.assertTrue(out["external_send"])
        self.assertEqual(len(seen), 1)
        self.assertNotIn("alice@example.com",
                         json.dumps(seen).lower())
        self.assertIn("a***@example.com",
                      seen[0]["recipients_masked"])
        self.assertFalse(out["ack_is_fix"])
        self.assertEqual(out["verdict"], "fail")
        self.assertEqual(out["findings_resolved_by_delivery"], 0)
        self.assertEqual(out["unresolved_finding_count"],
                         len(audit["findings"]))
        ok = scene_kernel(action="audit_delivery_verify",
                          receipt=out)
        self.assertTrue(ok["valid"], ok)

    def test_sender_fixed_live_claims_rejected(self):
        out = self.deliver(
            sender=lambda p: {"accepted": True, "ack": True,
                              "fixed": True, "live": True,
                              "rendered": True})
        self.assertEqual(out["status"], "sent_acknowledged")
        rejected = out["sender_outcome"]["sender_claims_rejected"]
        self.assertIn("sender_claimed_fixed", rejected)
        self.assertIn("sender_claimed_live", rejected)
        self.assertFalse(out["live"])
        self.assertFalse(out["rendered"])
        self.assertFalse(out["ack_is_fix"])

    def test_envelope_strict_bool_unknown_channel_recipients(self):
        for env in ({"dry_run": "false"},
                    {"allow_fixture": 1},
                    {"send_now": True},
                    {"channel": "pigeon"},
                    {"recipients": []},
                    {"recipients": [42]},
                    {"min_severity": "fatal"}):
            out = self.deliver(envelope=env)
            self.assertFalse(out["ok"], env)
        out = self.deliver(envelope={"dry_run": "false"})
        self.assertIn("strict bool", out["error"])

    def test_tampered_or_rehashed_audit_refused(self):
        import hashlib
        audit = self.audit(triangle_budget=10)
        out = self.deliver(dict(audit, verdict="pass"))
        self.assertFalse(out["ok"])
        self.assertIn("failed verification", out["error"])
        forged = dict(audit, verdict="pass", findings=[])
        body = {k: v for k, v in forged.items()
                if k not in ("ok", "action", "receipt_hash")}
        forged["receipt_hash"] = hashlib.sha256(json.dumps(
            body, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False).encode()).hexdigest()
        out = self.deliver(forged)
        self.assertFalse(out["ok"])
        self.assertIn("findings_mismatch", out["error"])

    def test_duplicate_previous_delivery_suppressed(self):
        calls = []

        def sender(payload):
            calls.append(payload)
            return True

        first = self.deliver(sender=sender)
        self.assertEqual(first["status"], "sent")
        second = self.deliver(sender=sender,
                              previous_delivery=first)
        self.assertEqual(second["status"],
                         "duplicate_suppressed")
        self.assertEqual(second["duplicate_of"],
                         first["receipt_hash"])
        self.assertEqual(len(calls), 1)
        bad = self.deliver(
            previous_delivery=dict(first, status="sent_ack"))
        self.assertFalse(bad["ok"])
        self.assertIn("receipt_hash mismatch", bad["error"])

    def test_sender_error_kind_only_not_echoed(self):
        def sender(payload):
            raise RuntimeError("api_key='supersecretvalue123'")

        out = self.deliver(sender=sender)
        self.assertEqual(out["status"], "sender_error")
        self.assertEqual(
            out["sender_outcome"]["sender_error_kind"],
            "RuntimeError")
        self.assertFalse(out["external_send"])
        self.assertNotIn("supersecretvalue", json.dumps(out))

    def test_non_bool_ack_malformed_unacknowledged(self):
        out = self.deliver(
            envelope={"require_ack": True},
            sender=lambda p: {"accepted": True, "ack": "yes"})
        self.assertEqual(out["status"], "sent_unacknowledged")
        self.assertTrue(out["sender_outcome"]["ack_malformed"])
        self.assertFalse(out["sender_outcome"]["acknowledged"])
        self.assertTrue(out["external_send"])

    def test_delivery_verify_rehash_forgery_fails(self):
        import hashlib
        out = self.deliver()
        ok = scene_kernel(action="audit_delivery_verify",
                          receipt=out)
        self.assertTrue(ok["valid"], ok)
        forged = dict(out, status="sent_acknowledged",
                      external_send=True, ack_is_fix=True,
                      findings_resolved_by_delivery=3,
                      unresolved_finding_count=0)
        body = {k: v for k, v in forged.items()
                if k not in ("ok", "action", "receipt_hash")}
        forged["receipt_hash"] = hashlib.sha256(json.dumps(
            body, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False).encode()).hexdigest()
        bad = scene_kernel(action="audit_delivery_verify",
                           receipt=forged)
        self.assertFalse(bad["valid"])
        self.assertIn("ack_claimed_as_fix", bad["critical"])
        self.assertIn("external_send_mismatch", bad["critical"])
        self.assertIn("status_mismatch", bad["critical"])
        self.assertIn("ack_resolved_findings_claim",
                      bad["critical"])

    def test_secret_envelope_refused_and_severity_filter(self):
        secret = "api_key='supersecretvalue123'"
        out = self.deliver(envelope={"recipients": [secret]})
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue", json.dumps(out))
        audit = self.audit(triangle_budget=10)
        out = self.deliver(audit,
                           envelope={"min_severity": "error"})
        errors = [f for f in audit["findings"]
                  if f["severity"] == "error"]
        self.assertEqual(out["message"]["findings_included"],
                         len(errors))
        self.assertNotIn("fixture_scene_not_live",
                         out["message"]["body"])

    def test_declared_scene_delivery_and_plain_words(self):
        scene = dict(SCENE, source="declared")
        audit = self.audit(scene)
        self.assertFalse(audit["fixture"])
        out = scene_kernel(
            query="deliver scene audit", receipt=audit,
            envelope={"recipients": ["team-lead"],
                      "channel": "chat"},
            sender=lambda p: True)
        self.assertEqual(out["action"], "audit_delivery")
        self.assertEqual(out["status"], "sent")
        self.assertIn("t***d",
                      out["envelope"]["recipients_masked"])
        verify = scene_kernel(query="verify audit delivery",
                              receipt=out)
        self.assertEqual(verify["action"],
                         "audit_delivery_verify")
        self.assertTrue(verify["valid"], verify)
        status = scene_kernel()
        self.assertIn("audit_delivery", status["actions"])
        self.assertIn("sealed_no_sender",
                      status["delivery_statuses"])


class SceneAuditWatchTests(unittest.TestCase):
    def audit(self, scene=SCENE, **kw):
        return scene_kernel(action="audit", scene=scene, **kw)

    def watch(self, audit=None, **kw):
        kw.setdefault("watch_policy", {"allow_fixture": True})
        return scene_kernel(
            action="audit_watch",
            receipt=audit if audit is not None else self.audit(),
            **kw)

    def deliver(self, audit, sender=None):
        return scene_kernel(
            action="audit_delivery", receipt=audit,
            envelope={"recipients": ["team-lead"],
                      "channel": "chat", "allow_fixture": True},
            sender=sender)

    def test_baseline_fixture_only_and_allowance(self):
        out = scene_kernel(action="audit_watch",
                           receipt=self.audit(), tick=5)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "fixture_only")
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        self.assertFalse(out["observation"])
        self.assertTrue(out["simulation"])
        self.assertFalse(out["rendered"])
        self.assertFalse(out["external_send"])
        self.assertFalse(out["watch_is_fix"])
        self.assertEqual(out["findings_resolved_by_watch"], 0)
        self.assertIn({"event": "baseline"}, out["events"])
        allowed = self.watch(tick=5)
        self.assertEqual(allowed["status"], "baseline")
        ok = scene_kernel(action="audit_watch_verify",
                          receipt=allowed)
        self.assertTrue(ok["valid"], ok)

    def test_no_change_steady_and_tick_derived(self):
        first = self.watch(tick=5)
        second = self.watch(previous_watch=first)
        self.assertEqual(second["tick"], 6)
        self.assertEqual(second["tick_source"], "derived_next")
        self.assertFalse(second["tick_is_wall_clock"])
        self.assertEqual(second["status"], "steady")
        self.assertIn({"event": "no_change"}, second["events"])
        self.assertIn("fixture_persisting",
                      {e["event"] for e in second["events"]})

    def test_new_error_and_verdict_worsen_escalates(self):
        first = self.watch(tick=1)
        worse_audit = self.audit(dict(SCENE, lights=[]))
        out = self.watch(worse_audit, previous_watch=first,
                         tick=2)
        events = {e["event"] for e in out["events"]}
        self.assertIn("new_error_finding", events)
        self.assertIn("verdict_worsened", events)
        self.assertIn("scene_changed", events)
        self.assertEqual(out["status"], "escalation_required")
        self.assertIn("new_error_finding",
                      out["escalation_reasons"])
        self.assertIn("verdict_worsened",
                      out["escalation_reasons"])

    def test_escalation_policy_off_is_attention_not_silence(self):
        first = self.watch(tick=1)
        out = self.watch(
            self.audit(dict(SCENE, lights=[])),
            previous_watch=first, tick=2,
            watch_policy={"allow_fixture": True,
                          "escalate_on_new_error": False,
                          "escalate_on_verdict_worsen": False})
        self.assertEqual(out["status"], "attention")
        self.assertFalse(out["escalation_required"])
        self.assertTrue(out["attention_required"])

    def test_improved_cleared_in_audit_watch_resolves_nothing(self):
        worse = self.watch(self.audit(dict(SCENE, lights=[])),
                           tick=1)
        out = self.watch(previous_watch=worse, tick=2)
        events = {e["event"] for e in out["events"]}
        self.assertIn("finding_cleared_in_audit", events)
        self.assertIn("verdict_improved", events)
        self.assertEqual(out["status"], "improved")
        self.assertEqual(out["findings_resolved_by_watch"], 0)
        self.assertFalse(out["watch_is_fix"])

    def test_stale_gap_and_tick_regression_refused(self):
        first = self.watch(tick=1)
        out = self.watch(previous_watch=first, tick=50,
                         watch_policy={"allow_fixture": True,
                                       "stale_after_ticks": 10})
        self.assertEqual(out["status"], "stale")
        self.assertEqual(out["tick_gap"], 49)
        for tick in (1, 0, True, "soon", -1):
            bad = self.watch(previous_watch=first, tick=tick)
            self.assertFalse(bad["ok"], tick)

    def test_ack_never_suppresses_escalation(self):
        audit = self.audit(triangle_budget=10)
        delivery = self.deliver(
            audit, sender=lambda p: {"accepted": True,
                                     "acknowledged": True})
        self.assertEqual(delivery["status"], "sent_acknowledged")
        out = self.watch(
            audit, delivery=delivery, tick=1,
            watch_policy={"allow_fixture": True,
                          "max_unresolved_errors": 0})
        self.assertEqual(out["status"], "escalation_required")
        self.assertIn("unresolved_errors_over_limit",
                      out["escalation_reasons"])
        events = {e["event"] for e in out["events"]}
        self.assertIn("delivery_acknowledged_errors_persist",
                      events)
        self.assertFalse(out["ack_is_fix"])
        self.assertFalse(out["external_send"])
        self.assertTrue(out["delivery_external_send"])
        self.assertGreater(out["unresolved_error_count"], 0)

    def test_require_delivery_and_ack_escalate(self):
        audit = self.audit()
        sealed = self.deliver(audit)
        self.assertEqual(sealed["status"], "sealed_no_sender")
        out = self.watch(
            audit, delivery=sealed, tick=1,
            watch_policy={"allow_fixture": True,
                          "require_delivery": True,
                          "require_delivery_ack": True})
        self.assertIn("delivery_not_sent",
                      out["escalation_reasons"])
        self.assertIn("delivery_not_acknowledged",
                      out["escalation_reasons"])
        none_out = self.watch(
            audit, tick=1,
            watch_policy={"allow_fixture": True,
                          "require_delivery": True})
        self.assertIn("delivery_not_sent",
                      none_out["escalation_reasons"])

    def test_delivery_regression_attention(self):
        audit = self.audit()
        sent = self.deliver(audit, sender=lambda p: True)
        first = self.watch(audit, delivery=sent, tick=1)
        second = self.watch(audit, previous_watch=first, tick=2)
        events = {e["event"] for e in second["events"]}
        self.assertIn("delivery_status_changed", events)
        self.assertIn("delivery_regressed", events)
        self.assertEqual(second["status"], "attention")

    def test_mismatched_or_tampered_delivery_refused(self):
        audit = self.audit()
        other = self.deliver(self.audit(triangle_budget=10))
        out = self.watch(audit, delivery=other, tick=1)
        self.assertFalse(out["ok"])
        self.assertIn("different audit", out["error"])
        tampered = dict(self.deliver(audit), status="sent")
        out = self.watch(audit, delivery=tampered, tick=1)
        self.assertFalse(out["ok"])
        self.assertIn("failed verification", out["error"])

    def test_watch_policy_strict_unknown_and_secret(self):
        for policy in ({"allow_fixture": "true"},
                       {"require_delivery": 1},
                       {"send_alert": True},
                       {"stale_after_ticks": 0},
                       {"max_unresolved_errors": True}):
            out = self.watch(watch_policy=policy)
            self.assertFalse(out["ok"], policy)
        secret = "api_key=" + chr(34) + "supersecretvalue" + chr(34)
        out = self.watch(watch_policy={"note": secret})
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue", json.dumps(out))

    def test_previous_watch_tampered_or_live_refused(self):
        first = self.watch(tick=1)
        out = self.watch(previous_watch=dict(first,
                                             verdict="fail"),
                         tick=2)
        self.assertFalse(out["ok"])
        self.assertIn("receipt_hash mismatch", out["error"])
        out = self.watch(previous_watch=dict(first, live=True),
                         tick=2)
        self.assertFalse(out["ok"])
        self.assertIn("claimed live", out["error"])
        out = self.watch(previous_watch=dict(first,
                                             watch_is_fix=True),
                         tick=2)
        self.assertFalse(out["ok"])

    def test_watch_verify_rehash_forgery_fails(self):
        import hashlib
        audit = self.audit(triangle_budget=10)
        out = self.watch(
            audit, tick=1,
            watch_policy={"allow_fixture": True,
                          "max_unresolved_errors": 0})
        self.assertEqual(out["status"], "escalation_required")
        forged = dict(out, status="steady",
                      escalation_required=False,
                      escalation_reasons=[],
                      attention_required=False, live=True,
                      rendered=True, watch_is_fix=True,
                      findings_resolved_by_watch=3,
                      unresolved_error_count=0)
        body = {k: v for k, v in forged.items()
                if k not in ("ok", "action", "receipt_hash")}
        forged["receipt_hash"] = hashlib.sha256(json.dumps(
            body, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False).encode()).hexdigest()
        bad = scene_kernel(action="audit_watch_verify",
                           receipt=forged)
        self.assertFalse(bad["valid"])
        for code in ("status_mismatch",
                     "escalation_reasons_mismatch",
                     "watch_claimed_as_fix",
                     "watch_claimed_rendered",
                     "fixture_claimed_live",
                     "findings_resolved_by_watch_mismatch"):
            self.assertIn(code, bad["critical"])

    def test_declared_scene_fresh_audit_and_plain_words(self):
        scene = dict(SCENE, source="declared")
        out = scene_kernel(query="watch scene audit", scene=scene,
                           tick=3)
        self.assertEqual(out["action"], "audit_watch")
        self.assertFalse(out["fixture"])
        self.assertEqual(out["status"], "baseline")
        verify = scene_kernel(query="verify audit watch",
                              receipt=out)
        self.assertEqual(verify["action"], "audit_watch_verify")
        self.assertTrue(verify["valid"], verify)
        status = scene_kernel()
        self.assertIn("audit_watch", status["actions"])
        self.assertIn("escalation_required",
                      status["watch_statuses"])
        self.assertFalse(status["watch_sends"])
        explicit = scene_kernel(action="audit", scene=scene,
                                query="watch scene audit")
        self.assertEqual(explicit["action"], "audit")


class SceneAuditWatchDeliveryTests(unittest.TestCase):
    def audit(self, scene=SCENE, **kw):
        return scene_kernel(action="audit", scene=scene, **kw)

    def watch(self, audit=None, **kw):
        kw.setdefault("watch_policy", {"allow_fixture": True})
        return scene_kernel(
            action="audit_watch",
            receipt=audit if audit is not None else self.audit(),
            **kw)

    def escalated(self):
        first = self.watch(tick=1)
        return self.watch(self.audit(dict(SCENE, lights=[])),
                          previous_watch=first, tick=2)

    def deliver_watch(self, watch, sender=None, **kw):
        kw.setdefault("envelope", {
            "recipients": ["Team-Lead@example.com",
                           "team-lead@example.com"],
            "channel": "chat", "allow_fixture": True})
        return scene_kernel(action="audit_watch_delivery",
                            watch=watch, sender=sender, **kw)

    def test_sealed_no_sender_masked_escalation_kept(self):
        watch = self.escalated()
        out = self.deliver_watch(watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "sealed_no_sender")
        self.assertTrue(out["meets_threshold"])
        self.assertTrue(out["escalation_required"])
        self.assertFalse(out["escalation_cleared_by_delivery"])
        self.assertFalse(out["external_send"])
        self.assertFalse(out["live"])
        self.assertFalse(out["rendered"])
        self.assertTrue(out["fixture"])
        self.assertEqual(out["envelope"]["recipient_count"], 1)
        self.assertNotIn("team-lead@example.com",
                         json.dumps(out))
        self.assertIn("escalation_required",
                      out["message"]["subject"])
        ok = scene_kernel(
            action="audit_watch_delivery_verify", receipt=out)
        self.assertTrue(ok["valid"], ok)

    def test_below_threshold_suppression_is_not_a_fix(self):
        steady = self.watch(tick=1)
        calls = []
        out = self.deliver_watch(
            steady, sender=lambda p: calls.append(p) or True)
        self.assertEqual(out["status"],
                         "suppressed_below_threshold")
        self.assertEqual(calls, [])
        self.assertFalse(out["external_send"])
        self.assertFalse(out["suppression_is_fix"])
        self.assertEqual(out["findings_resolved_by_delivery"], 0)
        always = self.deliver_watch(
            steady, watch_delivery_policy={"deliver_on": "always"})
        self.assertEqual(always["status"], "sealed_no_sender")
        attention = self.watch(tick=1, watch_policy={})
        out2 = self.deliver_watch(
            attention,
            watch_delivery_policy={
                "deliver_on": "escalation_only"})
        self.assertEqual(attention["status"], "fixture_only")
        self.assertEqual(out2["status"],
                         "suppressed_below_threshold")

    def test_injected_sender_ack_never_clears_escalation(self):
        watch = self.escalated()
        seen = {}

        def sender(payload):
            seen.update(payload)
            return {"accepted": True, "acknowledged": True,
                    "message_id": "m-1", "fixed": True,
                    "live": True}
        out = self.deliver_watch(watch, sender=sender)
        self.assertEqual(out["status"], "sent_acknowledged")
        self.assertTrue(out["external_send"])
        self.assertTrue(out["escalation_required"])
        self.assertFalse(out["ack_is_fix"])
        self.assertGreater(out["unresolved_error_count"], 0)
        self.assertEqual(out["findings_resolved_by_delivery"], 0)
        self.assertIn("sender_claimed_fixed",
                      out["sender_outcome"]
                      ["sender_claims_rejected"])
        self.assertNotIn("team-lead@example.com",
                         json.dumps(seen))
        self.assertFalse(seen["escalation_cleared_by_delivery"])

    def test_fixture_blocked_and_dry_run_sender_idle(self):
        watch = self.escalated()
        calls = []
        blocked = self.deliver_watch(
            watch, sender=lambda p: calls.append(p) or True,
            envelope={"recipients": ["team-lead"],
                      "channel": "chat"})
        self.assertEqual(blocked["status"],
                         "blocked_fixture_not_live")
        dry = self.deliver_watch(
            watch, sender=lambda p: calls.append(p) or True,
            envelope={"recipients": ["team-lead"],
                      "channel": "chat", "allow_fixture": True,
                      "dry_run": True})
        self.assertEqual(dry["status"], "dry_run")
        self.assertEqual(calls, [])

    def test_duplicate_suppressed_escalation_still_sealed(self):
        watch = self.escalated()
        first = self.deliver_watch(watch)
        calls = []
        out = self.deliver_watch(
            watch, sender=lambda p: calls.append(p) or True,
            previous_watch_delivery=first)
        self.assertEqual(out["status"], "duplicate_suppressed")
        self.assertEqual(out["duplicate_of"],
                         first["receipt_hash"])
        self.assertEqual(calls, [])
        self.assertTrue(out["escalation_required"])
        self.assertFalse(out["suppression_is_fix"])

    def test_policy_strict_unknown_secret_and_sender_type(self):
        watch = self.escalated()
        for policy in ({"deliver_on": "sometimes"},
                       {"include_events": "yes"},
                       {"max_events": 0}, {"max_events": True},
                       {"send_alert": True}):
            out = self.deliver_watch(
                watch, watch_delivery_policy=policy)
            self.assertFalse(out["ok"], policy)
        secret = "api_" + "key=" + chr(34) + "supersecretvalue" + chr(34)
        out = self.deliver_watch(
            watch, watch_delivery_policy={"note": secret})
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue", json.dumps(out))
        out = self.deliver_watch(watch, sender="not-callable")
        self.assertFalse(out["ok"])
        self.assertIn("host-injected", out["error"])

    def test_tampered_watch_and_previous_refused(self):
        watch = self.escalated()
        out = self.deliver_watch(dict(watch, status="steady"))
        self.assertFalse(out["ok"])
        self.assertIn("failed verification", out["error"])
        first = self.deliver_watch(watch)
        out = self.deliver_watch(
            watch, previous_watch_delivery=dict(
                first, ack_is_fix=True))
        self.assertFalse(out["ok"])
        self.assertIn("ack/suppression-as-fix", out["error"])

    def test_verify_rehash_forgery_fails(self):
        import hashlib
        out = self.deliver_watch(self.escalated())
        forged = dict(out, status="sent_acknowledged",
                      escalation_required=False,
                      escalation_reasons=[],
                      escalation_cleared_by_delivery=True,
                      ack_is_fix=True, live=True, rendered=True,
                      findings_resolved_by_delivery=2,
                      unresolved_error_count=0,
                      meets_threshold=False)
        body = {k: v for k, v in forged.items()
                if k not in ("ok", "action", "receipt_hash")}
        forged["receipt_hash"] = hashlib.sha256(json.dumps(
            body, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False).encode()).hexdigest()
        bad = scene_kernel(
            action="audit_watch_delivery_verify", receipt=forged)
        self.assertFalse(bad["valid"])
        for code in ("status_mismatch",
                     "escalation_required_mismatch",
                     "escalation_claimed_cleared_by_delivery",
                     "ack_claimed_as_fix",
                     "watch_delivery_claimed_rendered",
                     "fixture_claimed_live",
                     "delivery_resolved_findings_claim",
                     "meets_threshold_mismatch"):
            self.assertIn(code, bad["critical"])

    def test_fresh_watch_build_and_plain_words(self):
        scene = dict(SCENE, source="declared")
        out = scene_kernel(
            query="deliver audit watch", scene=scene, tick=3,
            envelope={"recipients": ["team-lead"]},
            watch_delivery_policy={"deliver_on": "always"})
        self.assertEqual(out["action"], "audit_watch_delivery")
        self.assertEqual(out["status"], "sealed_no_sender")
        self.assertFalse(out["fixture"])
        verify = scene_kernel(
            query="verify audit watch delivery", receipt=out)
        self.assertEqual(verify["action"],
                         "audit_watch_delivery_verify")
        self.assertTrue(verify["valid"], verify)
        status = scene_kernel()
        self.assertIn("audit_watch_delivery", status["actions"])
        self.assertIn("suppressed_below_threshold",
                      status["watch_delivery_statuses"])
        explicit = scene_kernel(action="audit_watch", scene=scene,
                                query="deliver audit watch")
        self.assertEqual(explicit["action"], "audit_watch")


if __name__ == "__main__":
    unittest.main()
