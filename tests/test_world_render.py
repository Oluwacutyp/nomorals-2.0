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


def _living_status(tick=45, season="summer", rain=12.0):
    """Fixture in PR #42 living_world status+feed shape, exact keys."""
    return {
        "ok": True, "action": "status",
        "world": {
            "id": "lagos-2", "name": "Lagos-2", "seed": 7,
            "tick": tick, "day": tick % 30 + 1, "season": season,
            "climate": {"temp_c": 27.5, "rain_mm": rain,
                        "wind_kph": 14.0},
            "resources": {"food": 640.0, "water": 480.0,
                          "energy": 310.0, "materials": 190.0},
            "population": 112, "morale": 68.0,
            "entity_count": 4, "event_count": 3,
            "proof": "local-simulation",
        },
        "entities": [
            {"id": "anu", "kind": "person", "name": "Anu", "x": 50,
             "y": 50, "health": 100.0, "energy": 80.0,
             "mood": 68.0},
            {"id": "goat", "kind": "animal", "name": "Goat", "x": 20,
             "y": 70, "health": 90.0, "energy": 60.0, "mood": 55.0},
            {"id": "iroko", "kind": "plant", "name": "Iroko",
             "x": 80, "y": 30, "health": 100.0, "energy": 40.0,
             "mood": 68.0},
            {"id": "shrine", "kind": "place", "name": "Shrine",
             "x": 10, "y": 10, "health": 100.0, "energy": 10.0,
             "mood": 68.0},
        ],
        "events": [
            {"seq": 1, "tick": 0, "kind": "note",
             "text": "world Lagos-2 created (seed 7)"},
            {"seq": 2, "tick": 44, "kind": "festival",
             "text": "festival in Lagos-2 (summer, tick 44)"},
            {"seq": 3, "tick": 45, "kind": "tick",
             "text": "tick 45: summer, 27.5C, pop 112, morale 68.0"},
        ],
    }


class TestLivingBridge(unittest.TestCase):
    def test_bridge_converts_entities_resources_climate_journal(self):
        out = world_render(action="bridge",
                           snapshot=_living_status(),
                           format="ascii")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["proof"],
                         "local-deterministic-simulation")
        for glyph in ("P", "A", "T", "#", "f", "w", "e", "m", "!",
                      "|"):
            self.assertIn(glyph, out["render"])
        kinds = {e["kind"] for e in out["scene"]["entities"]}
        self.assertTrue({"person", "animal", "plant", "place",
                         "resource-food", "resource-water",
                         "resource-energy", "resource-materials",
                         "event-festival", "rain"} <= kinds)
        self.assertEqual(out["scene"]["camera"]["background"],
                         "#10233b")  # summer
        self.assertEqual(
            {light["id"] for light in out["scene"]["lights"]},
            {"ambient", "sun", "morale", "energy"})
        self.assertEqual(out["annotations"][0]["kind"], "state")
        self.assertIn("festival", [a["kind"]
                                   for a in out["annotations"]])
        receipt = out["bridge_receipt"]
        self.assertEqual(receipt["world_id"], "lagos-2")
        self.assertEqual(receipt["tick"], 45)
        self.assertEqual(receipt["source"], "payload")
        self.assertEqual(receipt["mapping"]["rain_drops"], 12)
        self.assertEqual(receipt["mapping"]["resource_pillars"], 4)
        self.assertEqual(len(receipt["snapshot_hash"]), 64)

    def test_bridge_formats_share_frame_and_replay(self):
        hashes = set()
        for fmt in ("ascii", "svg", "json"):
            out = world_render(action="bridge",
                               snapshot=_living_status(), format=fmt)
            self.assertTrue(out["ok"], out)
            hashes.add(out["bridge_receipt"]["frame_hash"])
            if fmt == "svg":
                self.assertIn('data-kind="person"', out["render"])
                self.assertIn('data-kind="event-festival"',
                              out["render"])
            if fmt == "json":
                person = next(e for e in out["render"]["entities"]
                              if e["id"] == "anu")
                self.assertIn("screen", person)
        self.assertEqual(len(hashes), 1)
        replay = world_render(
            action="bridge", snapshot=_living_status(),
            expected_frame_hash=hashes.pop())
        self.assertTrue(replay["replay_match"])
        tampered = _living_status()
        tampered["world"]["morale"] = 10.0
        other = world_render(action="bridge", snapshot=tampered)
        self.assertNotEqual(other["bridge_receipt"]["frame_hash"],
                            replay["bridge_receipt"]["frame_hash"])

    def test_bridge_accepts_bare_snapshot_and_json_string(self):
        import json as _json
        bare = dict(_living_status()["world"])
        out = world_render(action="bridge", snapshot=bare,
                           format="ascii")
        self.assertTrue(out["ok"], out)
        # No entities supplied: population is a named sampled field.
        self.assertEqual(
            out["bridge_receipt"]["mapping"]
            ["population_dots_sampled"], 64)
        self.assertEqual(
            out["bridge_receipt"]["mapping"]["population"], 112)
        as_text = world_render(
            action="bridge",
            snapshot=_json.dumps(_living_status()), format="ascii")
        self.assertTrue(as_text["ok"], as_text)

    def test_bridge_refusals_named_never_clamped(self):
        cases = []
        bad = _living_status(); bad["world"]["climate"]["temp_c"] = 99
        cases.append((bad, "temp_c"))
        bad = _living_status(); bad["world"]["season"] = "monsoon"
        cases.append((bad, "season"))
        bad = _living_status()
        bad["entities"] = bad["entities"] * 65  # 260 > cap, dupes too
        cases.append((bad, "at most 256"))
        bad = _living_status()
        bad["entities"][1]["id"] = "anu"
        cases.append((bad, "duplicate"))
        bad = _living_status(); bad["entities"][0]["x"] = 100
        cases.append((bad, "entities[0].x"))
        cases.append(({"ok": False, "error": "no world 'x'"},
                      "refusal"))
        cases.append(({"hello": "world"}, "no living world"))
        for payload, fragment in cases:
            out = world_render(action="bridge", snapshot=payload)
            self.assertFalse(out["ok"], payload)
            self.assertIn(fragment, out["error"])
        self.assertFalse(world_render(
            action="bridge", snapshot=_living_status(),
            scene=BALL_SCENE)["ok"])
        self.assertFalse(world_render(action="frames")["ok"])

    def test_bridge_unknown_kind_and_missing_xy_named(self):
        payload = _living_status()
        payload["entities"].append(
            {"id": "drone", "kind": "construct", "name": "Drone",
             "health": 50.0, "energy": 50.0, "mood": 50.0})
        payload["world"]["entity_count"] = 9
        out = world_render(action="bridge", snapshot=payload,
                           format="ascii")
        self.assertTrue(out["ok"], out)
        mapping = out["bridge_receipt"]["mapping"]
        self.assertEqual(mapping["unknown_kinds"], ["construct"])
        self.assertEqual(mapping["layout_fallback"], 1)
        self.assertEqual(mapping["entities_truncated"], 4)
        self.assertIn("?", out["render"])

    def test_frames_hash_chain_and_replay_verification(self):
        snaps = [_living_status(tick=45), _living_status(tick=46),
                 _living_status(tick=47, rain=0.0)]
        out = world_render(action="frames", snapshots=snaps,
                           format="ascii")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["frame_count"], 3)
        self.assertEqual([f["tick"] for f in out["frames"]],
                         [45, 46, 47])
        for prev, frame in zip(out["frames"], out["frames"][1:]):
            self.assertEqual(frame["prev_chain_hash"],
                             prev["chain_hash"])
        verify = world_render(action="frames", snapshots=snaps,
                              format="ascii",
                              expected_chain_hash=out["chain_hash"])
        self.assertTrue(verify["chain_match"])
        altered = [_living_status(tick=45),
                   _living_status(tick=46, rain=30.0),
                   _living_status(tick=47, rain=0.0)]
        broken = world_render(action="frames", snapshots=altered,
                              format="ascii",
                              expected_chain_hash=out["chain_hash"])
        self.assertFalse(broken["chain_match"])
        self.assertEqual(broken["frames"][0]["chain_hash"],
                         out["frames"][0]["chain_hash"])
        self.assertNotEqual(broken["frames"][1]["chain_hash"],
                            out["frames"][1]["chain_hash"])

    def test_frames_refuse_mixed_worlds_and_stale_ticks(self):
        mixed = [_living_status(tick=45), _living_status(tick=46)]
        mixed[1]["world"]["id"] = "other"
        out = world_render(action="frames", snapshots=mixed)
        self.assertFalse(out["ok"])
        self.assertIn("one world", out["error"])
        stale = [_living_status(tick=46), _living_status(tick=46)]
        out = world_render(action="frames", snapshots=stale)
        self.assertFalse(out["ok"])
        self.assertIn("does not advance", out["error"])
        too_many = [_living_status(tick=t) for t in range(65)]
        out = world_render(action="frames", snapshots=too_many)
        self.assertFalse(out["ok"])
        self.assertIn("at most 64", out["error"])

    def test_plain_words_living_world(self):
        parsed = parse_ask("render my living world as ascii")
        self.assertEqual(parsed["action"], "bridge")
        self.assertEqual(parsed["format"], "ascii")
        self.assertEqual(parsed["world"], "")
        parsed = parse_ask("bridge living world snapshot")
        self.assertEqual(parsed["action"], "bridge")
        parsed = parse_ask("render my living world called lagos-2 "
                           "as svg")
        self.assertEqual(parsed["world"], "lagos-2")
        # Without a payload, ask either fetches the organ (when in
        # tree) or refuses named; it never invents a world.
        out = world_render(action="ask",
                           text="render my living world as ascii")
        if not out["ok"]:
            self.assertIn("living", out["error"])

    def test_bridge_by_id_uses_module_when_present(self):
        import sys
        import types
        fake = types.ModuleType("nomorals.tools.living_world")

        def fake_living_world(action="status", world="", limit=20,
                              **_kw):
            if action == "status":
                payload = _living_status()
                return {"ok": True, "world": payload["world"],
                        "entities": payload["entities"]}
            return {"ok": True,
                    "events": list(reversed(
                        _living_status()["events"]))}

        fake.living_world = fake_living_world
        key = "nomorals.tools.living_world"
        prior = sys.modules.get(key)
        sys.modules[key] = fake
        try:
            out = world_render(action="bridge", world="lagos-2",
                               format="ascii")
        finally:
            if prior is None:
                del sys.modules[key]
            else:
                sys.modules[key] = prior
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["bridge_receipt"]["source"],
                         "living_world-module")
        self.assertEqual(
            out["bridge_receipt"]["living_world_module"], "present")
        self.assertIn("P", out["render"])

    def test_bridge_aggregate_work_budget_refuses(self):
        # Per-axis caps alone allowed 64x1000x256; the aggregate
        # entity-pair-step budget refuses named before simulating.
        crowded = _living_status()
        crowded["entities"] = [
            {"id": f"e{i}", "kind": "person", "x": i % 100,
             "y": (i * 7) % 100} for i in range(200)]
        crowded["world"]["entity_count"] = 200
        out = world_render(action="bridge", snapshot=crowded,
                           steps=100)
        self.assertFalse(out["ok"])
        self.assertIn("work budget", out["error"])
        snaps = []
        for tick in range(45, 53):
            snap = _living_status(tick=tick)
            snap["entities"] = crowded["entities"]
            snap["world"]["entity_count"] = 200
            snaps.append(snap)
        out = world_render(action="frames", snapshots=snaps,
                           steps=10)
        self.assertFalse(out["ok"])
        self.assertIn("work budget", out["error"])
        # Same crowded world at its own tick state stays in budget.
        out = world_render(action="bridge", snapshot=crowded,
                           steps=0, format="ascii")
        self.assertTrue(out["ok"], out)

    def test_bridge_generated_ids_never_collide_with_living(self):
        payload = _living_status()
        payload["entities"] = [
            {"id": eid, "kind": "person", "x": 10 + i, "y": 10}
            for i, eid in enumerate(
                ("resource-food", "event-1", "rain-0", "pop-0"))]
        out = world_render(action="bridge", snapshot=payload,
                           format="ascii")
        self.assertTrue(out["ok"], out)
        ids = [e["id"] for e in out["scene"]["entities"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("bridge-resource-food", ids)
        bad = _living_status()
        bad["entities"][0]["id"] = "bridge-resource-food"
        out = world_render(action="bridge", snapshot=bad)
        self.assertFalse(out["ok"])
        self.assertIn("reserved", out["error"])
        bad = _living_status()
        bad["events"][1]["seq"] = bad["events"][0]["seq"]
        out = world_render(action="bridge", snapshot=bad)
        self.assertFalse(out["ok"])
        self.assertIn("duplicate journal seq", out["error"])

    def test_bridge_by_id_malformed_organ_named_refusals(self):
        import sys
        import types

        def run(fake_fn):
            fake = types.ModuleType("nomorals.tools.living_world")
            fake.living_world = fake_fn
            key = "nomorals.tools.living_world"
            prior = sys.modules.get(key)
            sys.modules[key] = fake
            try:
                return world_render(action="bridge",
                                    world="lagos-2")
            finally:
                if prior is None:
                    del sys.modules[key]
                else:
                    sys.modules[key] = prior

        def raises(**_kw):
            raise RuntimeError("organ exploded")

        cases = [
            (raises, "fetch failed"),
            (lambda **_kw: "nope", "not an object"),
            (lambda **_kw: {"ok": True}, "no world object"),
            (lambda **_kw: {"ok": False, "error": "gone"},
             "status refused"),
        ]
        good = _living_status()

        def bad_feed(action="status", **_kw):
            if action == "status":
                return {"ok": True, "world": good["world"],
                        "entities": good["entities"]}
            return {"ok": True, "events": "not-a-list"}

        def refused_feed(action="status", **_kw):
            if action == "status":
                return {"ok": True, "world": good["world"],
                        "entities": good["entities"]}
            return {"ok": False, "error": "journal locked"}

        cases += [(bad_feed, "feed events is not a list"),
                  (refused_feed, "feed refused")]
        for fake_fn, fragment in cases:
            out = run(fake_fn)
            self.assertFalse(out["ok"], fragment)
            self.assertIn(fragment, out["error"])

    def test_bridge_validation_day_counts_seed(self):
        cases = []
        for field, value, fragment in (
                ("day", "<script>", "world.day"),
                ("day", 10 ** 30, "world.day"),
                ("event_count", "lots", "world.event_count"),
                ("event_count", -5, "world.event_count"),
                ("seed", 10 ** 30, "world.seed"),
                ("entity_count", 1, "below"),
                ("event_count", 1, "below")):
            bad = _living_status()
            bad["world"][field] = value
            cases.append((bad, fragment))
        for payload, fragment in cases:
            out = world_render(action="bridge", snapshot=payload)
            self.assertFalse(out["ok"], payload["world"])
            self.assertIn(fragment, out["error"])

    def test_bridge_journal_truncation_and_dict_size_cap(self):
        payload = _living_status()
        payload["world"]["event_count"] = 5000
        payload["events"] = payload["events"][:1]
        out = world_render(action="bridge", snapshot=payload,
                           format="ascii")
        self.assertTrue(out["ok"], out)
        mapping = out["bridge_receipt"]["mapping"]
        self.assertEqual(mapping["events_total"], 5000)
        self.assertEqual(mapping["events_supplied"], 1)
        self.assertEqual(mapping["events_truncated"], 4999)
        junk = _living_status()
        junk["junk"] = "x" * 500_000
        out = world_render(action="bridge", snapshot=junk)
        self.assertFalse(out["ok"])
        self.assertIn("serialized", out["error"])
        out = world_render(action="frames", snapshots=[junk])
        self.assertFalse(out["ok"])
        self.assertIn("serialized", out["error"])

    def test_endpoint_get_payload_refused_post_only(self):
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type("H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        for query in ({"action": "bridge", "snapshot": "{}"},
                      {"action": "frames", "snapshots": "[]"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only", caught.exception.message)
        status, _ctype, _body = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": "bridge", "format": "ascii",
                "snapshot": _living_status()}))
        self.assertEqual(status, 200)

    def test_describe_names_bridge_and_module_status(self):
        out = world_render(action="describe")
        self.assertIn("bridge", out["actions"])
        self.assertIn("frames", out["actions"])
        self.assertIn("bridge", out["contracts"])
        self.assertEqual(out["caps"]["frames"], 64)
        self.assertEqual(
            out["caps"]["bridge_work_pair_steps"], 2_000_000)
        self.assertIn(out["living_world_module"],
                      ("present", "absent-in-tree"))


if __name__ == "__main__":
    unittest.main()
