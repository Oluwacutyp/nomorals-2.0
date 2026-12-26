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


if __name__ == "__main__":
    unittest.main()
