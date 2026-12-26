"""World-rendering kernel: contracts, physics, renders, replay."""

import math
import unittest

from nomorals.tools.world_render import (
    build_preset, parse_ask, validate_scene, world_render)

BALL_SCENE = {
    "name": "drop", "seed": 1,
    "bounds": {"width": 400, "height": 400},
    "gravity": [0, 900], "time": {"dt": 1 / 60},
    "entities": [
        {"id": "ball", "kind": "ball",
         "transform": {"x": 200, "y": 50},
         "body": {"shape": "circle", "radius": 20,
                  "restitution": 0.8},
         "material": {"color": "#ff0000"}},
        {"id": "floor", "kind": "ground",
         "transform": {"x": 200, "y": 390},
         "body": {"shape": "box", "width": 400, "height": 20,
                  "static": True, "restitution": 0.8},
         "material": {"color": "#33415e"}},
    ],
}


class TestContracts(unittest.TestCase):
    def test_describe_names_contracts_and_caps(self):
        out = world_render(action="describe")
        self.assertTrue(out["ok"])
        self.assertEqual(out["caps"]["entities"], 256)
        self.assertIn("physics", out["contracts"])
        self.assertEqual(out["proof"],
                         "local-deterministic-simulation")

    def test_validate_normalizes_and_hashes(self):
        out = world_render(action="validate", scene=BALL_SCENE)
        self.assertTrue(out["ok"])
        self.assertEqual(out["entities"], 2)
        self.assertEqual(len(out["scene_hash"]), 64)

    def test_refusals_are_named_not_clamped(self):
        for scene, fragment in (
                ({"entities": [{"id": "x", "body": {"shape": "cone"}}]},
                 "shape"),
                ({"entities": [{"id": "x"}, {"id": "x"}]}, "duplicate"),
                ({"entities": [{"id": "x", "material":
                                 {"color": "red"}}]}, "color"),
                ({"lights": [{"kind": "laser"}]}, "kind"),
                ({"entities": [{"id": f"e{i}"} for i in range(257)]},
                 "at most 256")):
            out = validate_scene(scene)
            self.assertFalse(out["ok"], scene)
            self.assertIn(fragment, out["error"])

    def test_bad_action_steps_format_refuse(self):
        self.assertFalse(world_render(action="explode")["ok"])
        self.assertFalse(world_render(
            action="render", preset="bouncing", steps=1001)["ok"])
        self.assertFalse(world_render(
            action="render", preset="bouncing", format="png")["ok"])
        self.assertFalse(world_render(
            action="render", preset="bouncing",
            scene=BALL_SCENE)["ok"])


class TestPhysics(unittest.TestCase):
    def test_gravity_accelerates_and_floor_bounces(self):
        early = world_render(action="simulate", scene=BALL_SCENE,
                             steps=10)
        ball = early["state"]["entities"][0]
        self.assertGreater(ball["vy"], 100)
        later = world_render(action="simulate", scene=BALL_SCENE,
                             steps=120)
        ball = later["state"]["entities"][0]
        self.assertLessEqual(ball["y"], 380)
        self.assertGreater(later["state"]["contacts"], 0)

    def test_circle_collision_transfers_momentum(self):
        scene = {"name": "clash", "bounds": {"width": 800,
                                             "height": 400},
                 "gravity": [0, 0],
                 "entities": [
                     {"id": "a", "transform": {"x": 200, "y": 200},
                      "velocity": [300, 0],
                      "body": {"shape": "circle", "radius": 25,
                               "restitution": 1.0, "friction": 0}},
                     {"id": "b", "transform": {"x": 400, "y": 200},
                      "body": {"shape": "circle", "radius": 25,
                               "restitution": 1.0, "friction": 0}}]}
        out = world_render(action="simulate", scene=scene, steps=90)
        a, b = out["state"]["entities"]
        self.assertGreater(b["vx"], 200)
        self.assertLess(abs(a["vx"]), 60)

    def test_deterministic_replay_and_hash_sensitivity(self):
        one = world_render(action="render", preset="bouncing",
                           seed=7, steps=120)
        two = world_render(action="render", preset="bouncing",
                           seed=7, steps=120)
        self.assertEqual(one["receipt"]["frame_hash"],
                         two["receipt"]["frame_hash"])
        replay = world_render(
            action="replay", preset="bouncing", seed=7, steps=120,
            expected_frame_hash=one["receipt"]["frame_hash"])
        self.assertTrue(replay["replay_match"])
        other = world_render(action="render", preset="bouncing",
                             seed=8, steps=120)
        self.assertNotEqual(one["receipt"]["frame_hash"],
                            other["receipt"]["frame_hash"])

    def test_orbit_planets_hold_their_rings(self):
        out = world_render(action="simulate", preset="orbit",
                           seed=7, steps=600)
        for ent in out["state"]["entities"]:
            if ent["kind"] != "planet":
                continue
            dist = math.hypot(ent["x"] - 400, ent["y"] - 300)
            self.assertGreater(dist, 60)
            self.assertLess(dist, 290)

    def test_pendulum_bobs_keep_rod_length(self):
        start = world_render(action="simulate", preset="pendulum",
                             seed=3, steps=0)
        end = world_render(action="simulate", preset="pendulum",
                           seed=3, steps=240)
        for before, after in zip(start["state"]["entities"],
                                 end["state"]["entities"]):
            if before["kind"] != "bob":
                continue
            rod0 = math.hypot(before["x"] - 400, before["y"] - 60)
            rod1 = math.hypot(after["x"] - 400, after["y"] - 60)
            self.assertAlmostEqual(rod0, rod1, delta=2.0)


class TestRender(unittest.TestCase):
    def test_svg_ascii_json_share_one_state(self):
        svg = world_render(action="render", preset="skyline",
                           seed=3, steps=0, format="svg")
        self.assertTrue(svg["render"].startswith("<svg"))
        self.assertIn('data-kind="building"', svg["render"])
        ascii_out = world_render(action="render", preset="skyline",
                                 seed=3, steps=0, format="ascii")
        self.assertIn("#", ascii_out["render"])
        self.assertIn("C", ascii_out["render"])
        frame = world_render(action="render", preset="skyline",
                             seed=3, steps=0, format="json")
        first = frame["render"]["entities"][0]
        self.assertIn("screen", first)
        self.assertIn("shaded", first)
        hashes = {svg["receipt"]["frame_hash"],
                  ascii_out["receipt"]["frame_hash"],
                  frame["receipt"]["frame_hash"]}
        self.assertEqual(len(hashes), 1)

    def test_lighting_shades_material(self):
        dark = dict(BALL_SCENE)
        dark["lights"] = [{"kind": "ambient", "intensity": 0.05}]
        bright = dict(BALL_SCENE)
        bright["lights"] = [{"kind": "ambient", "intensity": 1.0}]
        dark_frame = world_render(action="render", scene=dark,
                                  steps=0, format="json")
        bright_frame = world_render(action="render", scene=bright,
                                    steps=0, format="json")
        self.assertNotEqual(
            dark_frame["render"]["entities"][0]["shaded"],
            bright_frame["render"]["entities"][0]["shaded"])

    def test_presets_all_build_under_caps(self):
        for preset in ("bouncing", "orbit", "skyline", "rain",
                       "pendulum", "garden"):
            for seed in (0, 7, 99):
                out = world_render(action="validate",
                                   preset=preset, seed=seed)
                self.assertTrue(out["ok"], (preset, seed, out))
                self.assertLessEqual(out["entities"], 256)

    def test_plain_words(self):
        parsed = parse_ask("render a city skyline at night seed 3 "
                           "as ascii")
        self.assertEqual(parsed["preset"], "skyline")
        self.assertEqual(parsed["seed"], 3)
        self.assertEqual(parsed["format"], "ascii")
        out = world_render(action="ask",
                           text="make a solar system seed 7")
        self.assertTrue(out["ok"])
        self.assertIn("<svg", out["render"])
        self.assertFalse(world_render(
            action="ask", text="do something vague")["ok"])

    def test_preset_scene_is_pure(self):
        self.assertEqual(build_preset("garden", 5),
                         build_preset("garden", 5))




class TestBreakerRegressions(unittest.TestCase):
    """Striker Breaker BROKEN on c7a5597: every finding pinned."""

    def test_ascii_max_contract_clips_to_grid_fast(self):
        import time
        scene = {"camera": {"width": 16, "height": 16, "zoom": 100},
                 "entities": [{"id": "big",
                               "transform": {"x": 400, "y": 300,
                                             "scale": 100},
                               "body": {"shape": "circle",
                                        "radius": 5000}}]}
        start = time.monotonic()
        out = world_render(action="render", scene=scene, steps=0,
                           format="ascii", cols=200, rows=80)
        self.assertTrue(out["ok"])
        self.assertLess(time.monotonic() - start, 2.0)

    def test_laws_validated_and_inside_scene_hash(self):
        base = {"gravity": [0, 0], "entities": [
            {"id": "p", "kind": "planet",
             "transform": {"x": 500, "y": 300},
             "velocity": [0, 260]}]}
        hashes = set()
        for extra in ({}, {"orbit_well": {"x": 400, "y": 300,
                                          "mu": 2600 ** 2}},
                      {"orbit_well": {"x": 400, "y": 300, "mu": 1}}):
            out = world_render(action="validate",
                               scene={**base, **extra})
            self.assertTrue(out["ok"], out)
            hashes.add(out["scene_hash"])
        self.assertEqual(len(hashes), 3)
        for scene in ({**base, "orbit_well": {"x": 400, "y": 300,
                                              "mu": "boom"}},
                      {**base, "orbit_well": {"x": 400, "y": 300}},
                      {**base, "pendulum_anchor": "x"},
                      {**base, "pendulum_anchor": {"x": "a", "y": 1}},
                      {**base, "orbit_well": {"x": 1, "y": 2,
                                              "mu": 3, "zz": 4}}):
            out = validate_scene(scene)
            self.assertFalse(out["ok"], scene)
            self.assertEqual(out["error_kind"], "bad_input")

    def test_work_budget_refuses_named_and_broadphase_is_fast(self):
        import time
        many = {"entities": [
            {"id": f"e{i}",
             "transform": {"x": 10 + i % 16 * 48,
                           "y": 10 + i // 16 * 36}}
            for i in range(256)]}
        refused = world_render(action="simulate", scene=many,
                               steps=1000)
        self.assertFalse(refused["ok"])
        self.assertIn("work budget", refused["error"])
        start = time.monotonic()
        out = world_render(action="simulate", scene=many, steps=100)
        self.assertTrue(out["ok"], out)
        self.assertLess(time.monotonic() - start, 10.0)
        self.assertLessEqual(out["receipt"]["work_pairs"],
                             out["receipt"]["work_budget"])

    def test_malformed_input_refuses_not_crashes(self):
        self.assertFalse(validate_scene("[" * 10000)["ok"])
        self.assertFalse(parse_ask(
            "render rain seed " + "9" * 500)["ok"])
        self.assertFalse(parse_ask(
            "render rain for " + "9" * 500 + " steps")["ok"])
        self.assertFalse(validate_scene(
            {"junk": "x" * 2_000_000})["ok"])
        self.assertFalse(validate_scene(
            {"entities": [{"id": "a", "material":
                           {"color": "#ffffff",
                            "pad": "x" * 300_000}}]})["ok"])

    def test_light_color_and_direction_are_real(self):
        def shaded(light, rotation=0):
            scene = {"entities": [
                {"id": "a", "transform": {"rotation": rotation},
                 "material": {"color": "#ffffff"}}],
                "lights": [light]}
            out = world_render(action="render", scene=scene,
                               steps=0, format="json")
            return out["render"]["entities"][0]["shaded"]
        red = shaded({"kind": "ambient", "intensity": 0.5,
                      "color": "#ff0000"})
        blue = shaded({"kind": "ambient", "intensity": 0.5,
                       "color": "#0000ff"})
        self.assertNotEqual(red, blue)
        east = shaded({"kind": "directional", "intensity": 1,
                       "direction": [1, -1]}, rotation=90)
        west = shaded({"kind": "directional", "intensity": 1,
                       "direction": [-1, -1]}, rotation=90)
        self.assertNotEqual(east, west)

    def test_shape_none_renders_as_field_point(self):
        scene = {"entities": [{"id": "d", "kind": "rain",
                               "velocity": [-20, 500],
                               "body": {"shape": "none"},
                               "material": {"glyph": "|"}}]}
        svg = world_render(action="render", scene=scene, steps=0,
                           format="svg")
        self.assertIn("<line", svg["render"])
        self.assertNotIn("<circle", svg["render"])
        ascii_out = world_render(action="render", scene=scene,
                                 steps=0, format="ascii")
        self.assertEqual(ascii_out["render"].count("|"), 1)

    def test_unknown_and_mistyped_fields_refuse(self):
        for scene in ({"gravtiy": [0, 0]},
                      {"entities": [{"id": "a", "transform": []}]},
                      {"entities": ""},
                      {"entities": None},
                      {"bounds": []},
                      {"camera": {"widht": 100}},
                      {"entities": [{"id": "a", "bogus": 1}]},
                      {"entities": [{"id": ""}]},
                      {"lights": [{"id": "x"}, {"id": "x"}]},
                      {"lights": [{"kind": "ambient",
                                   "intensitty": 1}]}):
            out = validate_scene(scene)
            self.assertFalse(out["ok"], scene)

    def test_plain_words_use_word_boundaries(self):
        self.assertFalse(parse_ask("render a brain").get("preset"))
        self.assertFalse(parse_ask("render a balloon").get("preset"))
        self.assertEqual(parse_ask("render bouncing balls")
                         ["preset"], "bouncing")
        self.assertEqual(parse_ask("simulate rain for 30 steps")
                         ["steps"], 30)

if __name__ == "__main__":
    unittest.main()
