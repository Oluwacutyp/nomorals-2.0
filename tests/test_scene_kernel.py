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


if __name__ == "__main__":
    unittest.main()
