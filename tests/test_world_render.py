"""World-rendering kernel: contracts, physics, renders, replay."""

import base64
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from unittest import mock

from nomorals.tools import world_render as kernel

from nomorals.tools.world_render import (
    _candidate_pairs, _hash, build_preset, parse_ask,
    validate_scene, world_render)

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



class TestAnimationExport(unittest.TestCase):
    def test_animated_svg_deterministic_and_replayable(self):
        kwargs = dict(action="animate", preset="bouncing", seed=7,
                      frame_count=6, stride=10, fps=12)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["animation_format"], "animated_svg")
        self.assertIn('data-animation="world-render"',
                      out["export"])
        self.assertEqual(out["export"].count("<animate "), 6)
        self.assertNotIn("<set ", out["export"])
        again = world_render(
            **kwargs, expected_chain_hash=out["chain_hash"])
        self.assertEqual(again["export_sha256"],
                         out["export_sha256"])
        self.assertTrue(again["chain_match"])
        self.assertEqual(len(out["frames"]), 6)
        self.assertNotEqual(out["frames"][0]["frame_hash"],
                            out["frames"][-1]["frame_hash"])

    def test_ascii_filmstrip_and_manifest(self):
        ascii_out = world_render(
            action="animate", scene=BALL_SCENE, frame_count=3,
            stride=20, animation_format="ascii_filmstrip",
            cols=40, rows=12)
        self.assertTrue(ascii_out["ok"], ascii_out)
        self.assertIn("--- frame 2", ascii_out["export"])
        manifest = world_render(
            action="animate", scene=BALL_SCENE, frame_count=3,
            stride=20, animation_format="json_manifest")
        self.assertEqual(manifest["export"]["format"],
                         "world-render-animation-manifest/1")
        self.assertEqual(len(manifest["export"]["frames"]), 3)

    def test_snapshots_animation_uses_frames_chain(self):
        snapshots = [_living_status(tick=45),
                     _living_status(tick=46, rain=20.0)]
        out = world_render(
            action="animate", snapshots=snapshots,
            animation_format="animated_svg", fps=4)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["frame_count"], 2)
        self.assertIn("world-render-living", out["export"])
        framed = world_render(action="frames",
                              snapshots=snapshots, format="svg")
        self.assertEqual(out["chain_hash"], framed["chain_hash"])

    def test_animation_budgets_and_laws_refused_named(self):
        for kwargs, fragment in (
                ({"frame_count": 65}, "frame_count"),
                ({"fps": 0}, "fps"),
                ({"animation_format": "mov"}, "animation_format"),
                ({"frame_count": 64, "stride": 1000}, "work")):
            out = world_render(action="animate",
                               preset="skyline", **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertIn(fragment, out["error"])
        injected = dict(BALL_SCENE)
        injected["orbit_well"] = {"x": 0, "y": 0, "mu": 10}
        out = world_render(action="animate", scene=injected)
        self.assertFalse(out["ok"])
        self.assertIn("preset law", out["error"])
        orbit = world_render(action="animate", preset="orbit",
                             seed=3, frame_count=3, stride=5)
        self.assertTrue(orbit["ok"], orbit)
        self.assertIn("orbit_well", orbit["receipt"]["laws"])

    def test_plain_words_animate(self):
        parsed = parse_ask("animate bouncing balls 24 frames")
        self.assertEqual(parsed["action"], "animate")
        self.assertEqual(parsed["preset"], "bouncing")
        self.assertEqual(parsed["frame_count"], 24)
        out = world_render(
            action="ask",
            text="animate bouncing balls 4 frames as ascii")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["animation_format"],
                         "ascii_filmstrip")

    def test_animate_preset_laws_actually_move_frames(self):
        # The receipt's laws must be the laws that determined the
        # frames: final frame hash reconstructs exactly from the
        # simulate trajectory (which applies _laws) for both law
        # presets. Before the fix animate hashed the laws but
        # simulated plain gravity, so this equality failed.
        for preset, seed, stride, frames in (
                ("orbit", 3, 50, 3), ("pendulum", 2, 30, 4),
                ("bouncing", 0, 10, 13), ("garden", 1, 5, 5)):
            anim = world_render(
                action="animate", preset=preset, seed=seed,
                frame_count=frames, stride=stride,
                animation_format="json_manifest")
            self.assertTrue(anim["ok"], anim)
            if preset in ("orbit", "pendulum"):
                self.assertTrue(anim["receipt"]["laws"])
            total = stride * (frames - 1)
            sim = world_render(action="simulate", preset=preset,
                               seed=seed, steps=total)
            scene_hash = validate_scene(
                build_preset(preset, seed))["scene"]["scene_hash"]
            expected = _hash({
                "scene": scene_hash,
                "laws": anim["receipt"]["laws"], "steps": total,
                "entities": sim["state"]["entities"]})
            self.assertEqual(
                anim["frames"][-1]["frame_hash"], expected, preset)
            self.assertEqual(anim["frames"][-1]["contacts"],
                             sim["state"]["contacts"])

    def test_animate_work_budget_counts_pair_checks(self):
        # Incremental simulation: receipt work is the actual work.
        scene = {"entities": [
            {"id": f"e{i}", "transform": {"x": 10 + i * 30,
                                          "y": 100},
             "body": {"shape": "circle", "radius": 5}}
            for i in range(10)]}
        out = world_render(action="animate", scene=scene,
                           frame_count=64, stride=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["receipt"]["total_steps"], 630)
        self.assertEqual(out["receipt"]["work_entity_steps"], 6300)
        self.assertEqual(out["receipt"]["active_pairs"], 45)
        self.assertEqual(out["receipt"]["work_pair_checks"],
                         630 * 45)
        # The old in-budget worst case (256 dynamic entities,
        # 64 frames, stride 124 = 8.16B pair checks) is refused
        # named up front, not run.
        big = {"entities": [
            {"id": f"e{i}",
             "transform": {"x": 10 + (i % 16) * 40,
                           "y": 10 + (i // 16) * 30},
             "body": {"shape": "circle", "radius": 5}}
            for i in range(256)]}
        out = world_render(action="animate", scene=big,
                           frame_count=64, stride=124)
        self.assertFalse(out["ok"])
        self.assertIn("pair-checks", out["error"])
        # Static scenes pay no pair checks: skyline animates.
        out = world_render(action="animate", preset="skyline",
                           seed=1, frame_count=4, stride=5)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["receipt"]["work_pair_checks"], 0)

    def test_animate_budget_counts_pair_generation(self):
        # Stacked statics: broadphase must not generate the
        # 32,640 static-static pairs per step (that was an
        # unbudgeted 118s DoS with receipt pair-checks=0), and
        # the candidate budget must count pair generation for
        # dynamic-involved pairs, refused named up front.
        import time

        def stacked(dynamic):
            return {"entities": [
                {"id": f"e{i}",
                 "transform": {"x": 100, "y": 100},
                 "body": {"shape": "circle", "radius": 5,
                          "static": i >= dynamic}}
                for i in range(256)]}

        start = time.monotonic()
        out = world_render(action="animate", scene=stacked(0),
                           frame_count=64, stride=124,
                           animation_format="json_manifest")
        elapsed = time.monotonic() - start
        self.assertTrue(out["ok"], out)
        self.assertLess(elapsed, 30.0)
        receipt = out["receipt"]
        self.assertEqual(receipt["work_pair_checks"], 0)
        self.assertEqual(
            receipt["work_pair_generation_checks"], 0)
        self.assertEqual(receipt["work_candidate_checks"], 0)
        # 1 dynamic + 255 static stacked at max stride: pair
        # checks alone fit (255 x 7812), generation does not.
        start = time.monotonic()
        out = world_render(action="animate", scene=stacked(1),
                           frame_count=64, stride=124)
        self.assertLess(time.monotonic() - start, 2.0)
        self.assertFalse(out["ok"])
        self.assertIn("pair-generation", out["error"])
        # In-budget mixed stack: receipt generation bound is
        # steps x active pairs x shared-cell span (4).
        out = world_render(action="animate", scene=stacked(1),
                           frame_count=64, stride=10,
                           animation_format="json_manifest")
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["receipt"]["work_pair_generation_checks"],
            630 * 255 * 4)
        self.assertEqual(out["receipt"]["work_pair_checks"],
                         630 * 255)
        # Candidate generation itself emits no static-static
        # pairs and exactly the dynamic-involved ones.
        ents = validate_scene(stacked(1))["scene"]["entities"]
        self.assertEqual(len(_candidate_pairs(ents)), 255)
        ents = validate_scene(stacked(0))["scene"]["entities"]
        self.assertEqual(_candidate_pairs(ents), [])

    def test_animated_svg_exactly_one_frame_visible(self):
        import re

        def visible(svg, t):
            # Evaluate discrete SMIL opacity at time t (seconds).
            shown = []
            for idx, (values, key_times, dur, repeat, fill) in \
                    enumerate(re.findall(
                        r'<animate attributeName="opacity" '
                        r'calcMode="discrete" values="([^"]+)" '
                        r'keyTimes="([^"]+)" begin="0s" '
                        r'dur="([0-9.]+)s" repeatCount="([^"]+)"'
                        r'( fill="freeze")?/>', svg)):
                vals = [float(v) for v in values.split(";")]
                keys = [float(k) for k in key_times.split(";")]
                duration = float(dur)
                if repeat == "indefinite":
                    phase = (t % duration) / duration
                elif t >= duration:
                    if fill:
                        if vals[-1] == 1:
                            shown.append(idx)
                    continue
                else:
                    phase = t / duration
                value = vals[0]
                for key, val in zip(keys, vals):
                    if phase >= key:
                        value = val
                if value == 1:
                    shown.append(idx)
            return shown

        for loop in (True, False):
            out = world_render(action="animate", preset="bouncing",
                               seed=1, frame_count=4, stride=2,
                               fps=2, loop=loop)
            self.assertTrue(out["ok"], out)
            self.assertNotIn("<set ", out["export"])
            for slot in range(4):
                t = slot / 2 + 0.1
                self.assertEqual(visible(out["export"], t),
                                 [slot], (loop, t))
            if loop:
                self.assertEqual(visible(out["export"], 2.1), [0])
            else:
                # After the end only the last frame holds.
                self.assertEqual(visible(out["export"], 5.0), [3])
        # Snapshot-sequence SVG uses the same timing.
        snapshots = [_living_status(tick=45),
                     _living_status(tick=46, rain=20.0),
                     _living_status(tick=47, rain=0.0)]
        out = world_render(action="animate", snapshots=snapshots,
                           animation_format="animated_svg", fps=2,
                           loop=False)
        self.assertTrue(out["ok"], out)
        self.assertNotIn("<set ", out["export"])
        for slot in range(3):
            self.assertEqual(
                visible(out["export"], slot / 2 + 0.1), [slot])
        self.assertEqual(visible(out["export"], 5.0), [2])

    def test_animate_living_snapshot_and_world(self):
        out = world_render(action="animate",
                           snapshot=_living_status(),
                           frame_count=4, stride=5,
                           animation_format="ascii_filmstrip")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["frame_count"], 4)
        self.assertEqual(out["world_id"], "lagos-2")
        self.assertEqual(out["bridge_receipt"]["tick"], 45)
        self.assertIn("single living snapshot",
                      out["bridge_receipt"]["note"])
        self.assertEqual(
            out["receipt"]["living_world"]["snapshot_hash"],
            out["bridge_receipt"]["snapshot_hash"])
        parsed = parse_ask("animate my living world 24 frames")
        self.assertEqual(parsed["action"], "animate")
        self.assertEqual(parsed["frame_count"], 24)
        self.assertEqual(parsed["world"], "")
        parsed = parse_ask(
            "animate living world called lagos-2 8 frames as ascii")
        self.assertEqual(parsed["world"], "lagos-2")
        self.assertEqual(parsed["frame_count"], 8)
        # By-id animate fetches through the organ when present and
        # refuses named when absent; it never invents a world.
        import sys
        import types
        fake = types.ModuleType("nomorals.tools.living_world")

        def fake_living_world(action="status", world="", limit=20,
                              **_kw):
            if action == "status":
                payload = _living_status()
                return {"ok": True, "world": payload["world"],
                        "entities": payload["entities"]}
            return {"ok": True, "events": []}

        fake.living_world = fake_living_world
        key = "nomorals.tools.living_world"
        prior = sys.modules.get(key)
        sys.modules[key] = fake
        try:
            out = world_render(
                action="ask",
                text="animate living world called lagos-2 "
                     "4 frames as ascii")
        finally:
            if prior is None:
                del sys.modules[key]
            else:
                sys.modules[key] = prior
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["frame_count"], 4)
        self.assertEqual(out["source"], "living_world-module")
        out = world_render(action="animate", world="some-world")
        if not out["ok"]:
            self.assertIn("living", out["error"])

    def test_animate_inapplicable_params_refused_named(self):
        snapshots = [_living_status(tick=45),
                     _living_status(tick=46)]
        cases = [
            ({"snapshots": snapshots, "frame_count": 64},
             "frame_count/stride do not apply"),
            ({"snapshots": snapshots, "stride": 999},
             "frame_count/stride do not apply"),
            ({"scene": BALL_SCENE, "snapshot": _living_status()},
             "exactly one source"),
            ({"scene": BALL_SCENE, "world": "lagos-2"},
             "exactly one source"),
            ({"preset": "bouncing", "snapshot": _living_status()},
             "exactly one source"),
            ({"preset": "bouncing", "steps": 120},
             "steps=120 does not apply"),
            ({"preset": "bouncing", "expected_frame_hash": "abc"},
             "expected_chain_hash"),
        ]
        for kwargs, fragment in cases:
            out = world_render(action="animate", **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertIn(fragment, out["error"], kwargs)
        out = world_render(action="render", preset="bouncing",
                           frame_count=4)
        self.assertFalse(out["ok"])
        self.assertIn("only apply to action=animate", out["error"])

    def test_http_animate_strict_int_and_loop(self):
        import json as json_mod
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)

        class FakeHandler:
            command = "POST"

        class FakeRequest:
            def __init__(self, body):
                self.query = {}
                self.handler = FakeHandler()
                self._body = body

            def json(self):
                return self._body

        handler = DevonEndpoints.__new__(DevonEndpoints)
        base = {"action": "animate", "preset": "bouncing",
                "seed": 1, "frame_count": 2, "stride": 1}
        status, _ctype, payload = handler.h_devon_world_render(
            FakeRequest(dict(base)))
        self.assertEqual(status, 200)
        self.assertTrue(json_mod.loads(payload)["ok"])
        for body, fragment in (
                ({**base, "frame_count": 24.9}, "frame_count"),
                ({**base, "frame_count": True}, "frame_count"),
                ({**base, "loop": "banana"}, "loop"),
                ({**base, "loop": 2}, "loop")):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(body))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn(fragment, str(caught.exception))
        status, _ctype, payload = handler.h_devon_world_render(
            FakeRequest({**base, "loop": "false"}))
        self.assertEqual(status, 200)
        self.assertFalse(json_mod.loads(payload)["loop"])




def _gif_lzw_decode(data, min_code_size=8):
    """Independent GIF LZW decoder for roundtrip assertions."""
    clear, eoi = 1 << min_code_size, (1 << min_code_size) + 1
    codes = []
    bit_buffer = bit_count = 0
    # Codes widen as the dictionary grows; decode streaming so
    # the width tracks decoder state exactly.
    table = {i: bytes([i]) for i in range(clear)}
    next_code = eoi + 1
    code_size = min_code_size + 1
    prev = None
    out = bytearray()
    pos = 0
    while pos < len(data) or bit_count >= code_size:
        while bit_count < code_size and pos < len(data):
            bit_buffer |= data[pos] << bit_count
            bit_count += 8
            pos += 1
        if bit_count < code_size:
            break
        code = bit_buffer & ((1 << code_size) - 1)
        bit_buffer >>= code_size
        bit_count -= code_size
        codes.append(code)
        if code == clear:
            table = {i: bytes([i]) for i in range(clear)}
            next_code = eoi + 1
            code_size = min_code_size + 1
            prev = None
            continue
        if code == eoi:
            break
        if prev is None:
            entry = table[code]
            out += entry
            prev = entry
            continue
        if code in table:
            entry = table[code]
        elif code == next_code:
            entry = prev + prev[:1]
        else:
            raise AssertionError(f"bad LZW code {code}")
        out += entry
        if next_code < 4096:
            table[next_code] = prev + entry[:1]
            next_code += 1
            if next_code == (1 << code_size) \
                    and code_size < 12:
                code_size += 1
        prev = entry
    return bytes(out), codes


def _parse_gif(blob):
    assert blob[:6] == b"GIF89a", blob[:6]
    assert blob[-1:] == b"\x3b", "missing GIF trailer"
    width, height, packed = struct.unpack_from("<HHB", blob, 6)
    pos = 13
    palette = []
    if packed & 0x80:
        count = 2 ** ((packed & 0x07) + 1)
        for i in range(count):
            palette.append(tuple(blob[pos + i * 3:pos + i * 3 + 3]))
        pos += count * 3
    delays, frames, loop = [], [], None
    while pos < len(blob):
        marker = blob[pos]
        pos += 1
        if marker == 0x3B:
            break
        if marker == 0x21:  # extension
            label = blob[pos]
            pos += 1
            blocks = []
            while blob[pos]:
                size = blob[pos]
                blocks.append(blob[pos + 1:pos + 1 + size])
                pos += 1 + size
            pos += 1
            if label == 0xF9:
                delays.append(struct.unpack_from(
                    "<H", blocks[0], 1)[0])
            elif label == 0xFF and blocks[0] == b"NETSCAPE2.0":
                loop = struct.unpack_from("<H", blocks[1], 1)[0]
        elif marker == 0x2C:  # image descriptor
            _x, _y, w, h, ipacked = struct.unpack_from(
                "<HHHHB", blob, pos)
            pos += 9
            assert not ipacked & 0x80, "unexpected local palette"
            min_code = blob[pos]
            pos += 1
            data = bytearray()
            while blob[pos]:
                size = blob[pos]
                data += blob[pos + 1:pos + 1 + size]
                pos += 1 + size
            pos += 1
            indices, _codes = _gif_lzw_decode(bytes(data), min_code)
            assert len(indices) == w * h, (len(indices), w, h)
            frames.append(indices)
        else:
            raise AssertionError(f"bad GIF marker {marker:#x}")
    return {"width": width, "height": height, "palette": palette,
            "delays": delays, "frames": frames, "loop": loop}


class TestVideoGifExport(unittest.TestCase):
    def test_gif89a_binary_deterministic_lzw_roundtrip(self):
        kwargs = dict(action="animate", scene=BALL_SCENE,
                      animation_format="gif", frame_count=4,
                      stride=20, fps=10, pixel_width=160,
                      pixel_height=120)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["media_type"], "image/gif")
        self.assertEqual(out["dimensions"], [160, 120])
        self.assertEqual(out["frame_delay_cs"], 10)
        self.assertEqual(out["quantization"], "exact")
        blob = base64.b64decode(out["export_base64"])
        self.assertEqual(out["export"]["data_base64"],
                         out["export_base64"])
        self.assertEqual(len(blob), out["export_bytes"])
        self.assertEqual(hashlib.sha256(blob).hexdigest(),
                         out["export_sha256"])
        parsed = _parse_gif(blob)
        self.assertEqual((parsed["width"], parsed["height"]),
                         (160, 120))
        self.assertEqual(parsed["loop"], 0)  # NETSCAPE forever
        self.assertEqual(parsed["delays"], [10, 10, 10, 10])
        self.assertEqual(len(parsed["frames"]), 4)
        for indices, row in zip(parsed["frames"], out["frames"]):
            rgb = b"".join(bytes(parsed["palette"][i])
                           for i in indices)
            self.assertEqual(
                hashlib.sha256(rgb).hexdigest(),
                row["raster_sha256"])
        again = world_render(
            **kwargs, expected_chain_hash=out["chain_hash"])
        self.assertEqual(again["export_sha256"],
                         out["export_sha256"])
        self.assertTrue(again["chain_match"])

    def test_gif_loop_off_and_fps_delay_floor(self):
        out = world_render(
            action="animate", scene=BALL_SCENE,
            animation_format="gif", frame_count=2, stride=5,
            fps=60, loop=False, pixel_width=64, pixel_height=48)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["frame_delay_cs"], 2)
        parsed = _parse_gif(base64.b64decode(out["export_base64"]))
        self.assertIsNone(parsed["loop"])
        self.assertEqual(parsed["delays"], [2, 2])

    def test_png_sequence_video_manifest(self):
        kwargs = dict(action="animate", scene=BALL_SCENE,
                      animation_format="png_sequence",
                      frame_count=3, stride=20, fps=12,
                      pixel_width=128, pixel_height=96)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        manifest = out["export"]
        self.assertEqual(manifest["format"],
                         "world-render-video-manifest/1")
        self.assertEqual(manifest["kind"], "png_frame_sequence")
        self.assertEqual(manifest["mp4"]["status"],
                         "probed_at_export")
        self.assertEqual(manifest["webm"]["status"],
                         "probed_at_export")
        self.assertEqual(out["dimensions"], [128, 96])
        total = 0
        for frame, row in zip(manifest["frames"], out["frames"]):
            png = base64.b64decode(frame["data_base64"])
            total += len(png)
            self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(frame["filename"],
                             f"frame_{frame['index']:03d}.png")
            self.assertEqual(hashlib.sha256(png).hexdigest(),
                             frame["sha256"])
            self.assertEqual(frame["sha256"], row["png_sha256"])
            # IHDR then IDAT: signature(8) len(4) type(4) data(13)
            self.assertEqual(png[12:16], b"IHDR")
            w, h, depth, color_type = struct.unpack_from(
                ">IIBB", png, 16)
            self.assertEqual((w, h, depth, color_type),
                             (128, 96, 8, 2))
            pos, idat = 8, bytearray()
            while pos < len(png):
                size = struct.unpack_from(">I", png, pos)[0]
                kind = png[pos + 4:pos + 8]
                if kind == b"IDAT":
                    idat += png[pos + 8:pos + 8 + size]
                pos += 12 + size
            raw = zlib.decompress(bytes(idat))
            self.assertEqual(len(raw), 96 * (1 + 128 * 3))
            self.assertTrue(all(
                raw[r * (1 + 128 * 3)] == 0 for r in range(96)))
        self.assertEqual(total, out["export_bytes"])
        again = world_render(**kwargs)
        self.assertEqual(again["export_sha256"],
                         out["export_sha256"])
        self.assertEqual(again["manifest_sha256"],
                         out["manifest_sha256"])

    def test_binary_budgets_refused_named(self):
        for kwargs, fragment in (
                ({"pixel_width": 641}, "pixel_width"),
                ({"pixel_height": 15}, "pixel_height"),
                ({"frame_count": 64, "pixel_width": 640,
                  "pixel_height": 480}, "pixel budget"),
                ({"fps": 61}, "fps")):
            out = world_render(action="animate",
                               preset="bouncing",
                               animation_format="gif", **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertIn(fragment, out["error"])
        with mock.patch.object(kernel, "MAX_ANIMATION_BYTES", 100):
            for fmt in ("gif", "png_sequence"):
                out = world_render(
                    action="animate", scene=BALL_SCENE,
                    animation_format=fmt, frame_count=2,
                    pixel_width=64, pixel_height=48)
                self.assertFalse(out["ok"], fmt)
                self.assertIn("byte cap", out["error"])
        with mock.patch.object(kernel, "MAX_RASTER_WORK", 10):
            out = world_render(
                action="animate", scene=BALL_SCENE,
                animation_format="gif", frame_count=2,
                pixel_width=64, pixel_height=48)
            self.assertFalse(out["ok"])
            self.assertIn("raster work", out["error"])

    def test_plain_words_and_snapshots_gif(self):
        parsed = parse_ask("export bouncing balls as gif")
        self.assertEqual(parsed["action"], "animate")
        self.assertEqual(parsed["animation_format"], "gif")
        self.assertEqual(parsed["preset"], "bouncing")
        out = world_render(
            action="ask",
            text="export bouncing balls as gif 3 frames 96x72")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["animation_format"], "gif")
        self.assertEqual(out["dimensions"], [96, 72])
        self.assertEqual(out["frame_count"], 3)
        video = parse_ask("export skyline as video 4 frames")
        self.assertEqual(video["animation_format"],
                         "png_sequence")
        snapshots = [_living_status(tick=45),
                     _living_status(tick=46, rain=20.0)]
        gif = world_render(
            action="animate", snapshots=snapshots,
            animation_format="gif", fps=4,
            pixel_width=96, pixel_height=72)
        self.assertTrue(gif["ok"], gif)
        framed = world_render(action="frames",
                              snapshots=snapshots, format="svg")
        self.assertEqual(gif["chain_hash"], framed["chain_hash"])
        parsed_gif = _parse_gif(
            base64.b64decode(gif["export_base64"]))
        self.assertEqual(len(parsed_gif["frames"]), 2)
        self.assertEqual(parsed_gif["delays"], [25, 25])



def _riff_walk(blob, start, end):
    """Yield (kind, data_start, size) for chunks in a range."""
    pos = start
    while pos + 8 <= end:
        kind = blob[pos:pos + 4]
        size = struct.unpack_from("<I", blob, pos + 4)[0]
        yield kind, pos + 8, size
        pos += 8 + size + (size % 2)
    assert pos == end, (pos, end)


def _parse_avi(blob):
    assert blob[:4] == b"RIFF" and blob[8:12] == b"AVI "
    assert struct.unpack_from("<I", blob, 4)[0] == len(blob) - 8
    # LIST chunks share the LIST kind; walk manually.
    lists = []
    pos = 12
    while pos + 8 <= len(blob):
        kind = blob[pos:pos + 4]
        size = struct.unpack_from("<I", blob, pos + 4)[0]
        lists.append((kind, blob[pos + 8:pos + 12], pos + 8,
                      size))
        pos += 8 + size + (size % 2)
    assert pos == len(blob)
    hdrl = next(x for x in lists if x[1] == b"hdrl")
    movi = next(x for x in lists if x[1] == b"movi")
    idx1 = next(x for x in lists if x[0] == b"idx1")
    headers = list(_riff_walk(
        blob, hdrl[2] + 4, hdrl[2] + hdrl[3]))
    avih_at = next(at for k, at, _ in headers if k == b"avih")
    avih = struct.unpack_from("<14I", blob, avih_at)
    strls = [(at, size) for k, at, size in headers
             if k == b"LIST"]
    streams = []
    for at, size in strls:
        assert blob[at:at + 4] == b"strl"
        parts = {k: (a, sz) for k, a, sz
                 in _riff_walk(blob, at + 4, at + size)}
        strh = struct.unpack_from(
            "<4s4sIHH8I4h", blob, parts[b"strh"][0])
        streams.append((strh, blob[parts[b"strf"][0]:
                                   parts[b"strf"][0]
                                   + parts[b"strf"][1]]))
    chunks = list(_riff_walk(
        blob, movi[2] + 4, movi[2] + movi[3]))
    index = [struct.unpack_from("<4sIII", blob, idx1[2] + n)
             for n in range(0, idx1[3], 16)]
    return {"avih": avih, "streams": streams,
            "chunks": chunks, "index": index,
            "movi_fourcc_at": movi[2]}


class TestAudioMuxExport(unittest.TestCase):
    def test_wav_soundtrack_deterministic_and_synced(self):
        import io
        import wave as wave_mod
        kwargs = dict(action="animate", scene=BALL_SCENE,
                      animation_format="wav", frame_count=12,
                      stride=10, fps=12,
                      audio_sample_rate=22050)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["media_type"], "audio/wav")
        blob = base64.b64decode(out["export_base64"])
        self.assertEqual(hashlib.sha256(blob).hexdigest(),
                         out["export_sha256"])
        with wave_mod.open(io.BytesIO(blob), "rb") as wav:
            self.assertEqual(wav.getnchannels(), 2)
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertEqual(wav.getframerate(), 22050)
            self.assertEqual(wav.getnframes(), 22050)
            pcm = wav.readframes(22050)
        self.assertEqual(hashlib.sha256(pcm).hexdigest(),
                         out["audio"]["pcm_sha256"])
        self.assertGreater(out["audio"]["peak"], 0.1)
        self.assertGreater(out["audio"]["rms"], 0.01)
        self.assertTrue(out["audio"]["events"])
        manifest = out["mux_manifest"]
        self.assertEqual(manifest["format"],
                         "world-render-mux-manifest/1")
        self.assertEqual(manifest["chain_hash"],
                         out["chain_hash"])
        self.assertEqual(manifest["audio"]["sha256"],
                         out["audio_sha256"])
        self.assertEqual(
            manifest["sync"]["frame_sample_offsets"],
            [round(i * 22050 / 12) for i in range(13)])
        self.assertEqual(
            manifest["sync"]["duration_delta_samples"], 0)
        self.assertEqual(manifest["mp4"]["status"],
                         "probed_at_export")
        self.assertEqual(manifest["webm"]["status"],
                         "probed_at_export")
        for frame, row in zip(manifest["frames"],
                              out["frames"]):
            self.assertEqual(frame["chain_hash"],
                             row["chain_hash"])
            self.assertEqual(frame["audio_sample_offset"],
                             row["audio_sample_offset"])
        again = world_render(
            **kwargs, expected_chain_hash=out["chain_hash"])
        self.assertEqual(again["export_sha256"],
                         out["export_sha256"])
        self.assertTrue(again["chain_match"])

    def test_avi_mux_container_parses_and_decodes(self):
        kwargs = dict(action="animate", scene=BALL_SCENE,
                      animation_format="avi", frame_count=6,
                      stride=20, fps=10, pixel_width=96,
                      pixel_height=72,
                      audio_sample_rate=16000)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["media_type"],
                         "video/x-msvideo")
        blob = base64.b64decode(out["export_base64"])
        self.assertEqual(len(blob), out["export_bytes"])
        parsed = _parse_avi(blob)
        avih = parsed["avih"]
        self.assertEqual(avih[0], 100000)  # usec per frame
        self.assertEqual(avih[4], 6)       # total frames
        self.assertEqual(avih[6], 2)       # streams
        self.assertEqual((avih[8], avih[9]), (96, 72))
        (v_strh, v_strf), (a_strh, a_strf) = parsed["streams"]
        self.assertEqual(v_strh[0], b"vids")
        self.assertEqual((v_strh[6], v_strh[7]), (1, 10))
        self.assertEqual(v_strh[9], 6)
        dib = struct.unpack("<IiiHHIIiiII", v_strf)
        self.assertEqual(dib[1:5], (96, 72, 1, 24))
        self.assertEqual(dib[5], 0)  # BI_RGB uncompressed
        self.assertEqual(a_strh[0], b"auds")
        self.assertEqual(a_strh[9], 9600)  # samples
        wave_fmt = struct.unpack("<HHIIHHH", a_strf)
        self.assertEqual(wave_fmt[:6],
                         (1, 2, 16000, 64000, 4, 16))
        kinds = [k for k, _, _ in parsed["chunks"]]
        self.assertEqual(kinds, [b"00db", b"01wb"] * 6)
        # idx1 offsets resolve to the exact movi chunks.
        for (kind, flags, offset, size), chunk in zip(
                parsed["index"], parsed["chunks"]):
            self.assertEqual(kind, chunk[0])
            self.assertEqual(size, chunk[2])
            self.assertEqual(
                parsed["movi_fourcc_at"] + offset + 8,
                chunk[1])
            self.assertEqual(flags,
                             0x10 if kind == b"00db" else 0)
        # DIB frames decode (bottom-up BGR) to raster hashes.
        stride = ((96 * 3 + 3) // 4) * 4
        video = [blob[at:at + size] for k, at, size
                 in parsed["chunks"] if k == b"00db"]
        for frame, row in zip(video, out["frames"]):
            rgb = bytearray()
            for yy in range(71, -1, -1):
                line = frame[yy * stride:yy * stride + 288]
                px = bytearray(len(line))
                px[0::3] = line[2::3]
                px[1::3] = line[1::3]
                px[2::3] = line[0::3]
                rgb += px
            self.assertEqual(
                hashlib.sha256(bytes(rgb)).hexdigest(),
                row["raster_sha256"])
        # Muxed PCM is exactly the wav soundtrack's PCM.
        pcm = b"".join(blob[at:at + size]
                       for k, at, size in parsed["chunks"]
                       if k == b"01wb")
        self.assertEqual(hashlib.sha256(pcm).hexdigest(),
                         out["audio"]["pcm_sha256"])
        wav_out = world_render(**{**kwargs,
                                  "animation_format": "wav"})
        self.assertEqual(wav_out["audio"]["pcm_sha256"],
                         out["audio"]["pcm_sha256"])
        self.assertEqual(out["mux_manifest"]["video"]
                         ["sha256"], out["export_sha256"])
        again = world_render(**kwargs)
        self.assertEqual(again["export_sha256"],
                         out["export_sha256"])

    def test_gif_and_png_attach_wav_mux_manifest(self):
        for fmt in ("gif", "png_sequence"):
            out = world_render(
                action="animate", scene=BALL_SCENE,
                animation_format=fmt, frame_count=4,
                stride=20, fps=10, pixel_width=96,
                pixel_height=72, audio=True,
                audio_sample_rate=11025)
            self.assertTrue(out["ok"], (fmt, out))
            wav = base64.b64decode(out["audio_base64"])
            self.assertEqual(wav[:4], b"RIFF")
            self.assertEqual(wav[8:12], b"WAVE")
            self.assertEqual(
                hashlib.sha256(wav).hexdigest(),
                out["audio_sha256"])
            manifest = out["mux_manifest"]
            self.assertEqual(manifest["chain_hash"],
                             out["chain_hash"])
            self.assertEqual(manifest["audio"]["samples"],
                             round(4 * 11025 / 10))
            self.assertEqual(out["export"]["mux_manifest"]
                             ["manifest_sha256"],
                             out["mux_sha256"])
            if fmt == "gif":
                gif = base64.b64decode(out["export_base64"])
                self.assertEqual(out["export_bytes"],
                                 len(gif) + len(wav))
            else:
                self.assertEqual(
                    out["export"]["audio"]["sha256"],
                    out["audio_sha256"])

    def test_audio_budgets_and_refusals_named(self):
        for kwargs, fragment in (
                ({"audio_sample_rate": 12345},
                 "audio_sample_rate"),
                ({"animation_format": "animated_svg",
                  "audio": True}, "audio mux requires"),
                ({"animation_format": "avi",
                  "pixel_width": 640, "pixel_height": 480,
                  "frame_count": 24}, "avi export"),
                ({"animation_format": "wav", "frame_count": 64,
                  "fps": 1, "audio_sample_rate": 48000},
                 "sample budget"),
                ({"animation_format": "wav", "frame_count": 24,
                  "fps": 2, "audio_sample_rate": 44100},
                 "byte cap"),
                ({"audio": "yes"}, "audio must be a boolean")):
            out = world_render(action="animate",
                               preset="bouncing",
                               **{"animation_format": "wav",
                                  **kwargs})
            self.assertFalse(out["ok"], kwargs)
            self.assertIn(fragment, out["error"])
        with mock.patch.object(kernel, "MAX_AUDIO_SAMPLES",
                               100):
            out = world_render(action="animate",
                               preset="bouncing",
                               animation_format="wav",
                               frame_count=12, fps=12)
            self.assertFalse(out["ok"])
            self.assertIn("sample budget", out["error"])
        with mock.patch.object(kernel, "MAX_AUDIO_EVENTS", 1):
            out = world_render(action="animate",
                               preset="bouncing",
                               animation_format="wav",
                               frame_count=12, fps=12)
            self.assertFalse(out["ok"])
            self.assertIn("event budget", out["error"])

    def test_plain_words_audio_and_avi(self):
        parsed = parse_ask("export bouncing balls with sound")
        self.assertEqual(parsed["animation_format"], "avi")
        self.assertTrue(parsed["audio"])
        parsed = parse_ask(
            "export bouncing balls as gif with sound")
        self.assertEqual(parsed["animation_format"], "gif")
        self.assertTrue(parsed["audio"])
        parsed = parse_ask("export skyline soundtrack as wav")
        self.assertEqual(parsed["animation_format"], "wav")
        out = world_render(
            action="ask",
            text="export bouncing balls as avi 4 frames")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["animation_format"], "avi")
        self.assertEqual(out["dimensions"], [128, 96])
        blob = base64.b64decode(out["export_base64"])
        self.assertEqual(blob[8:12], b"AVI ")
        described = world_render(action="describe")
        self.assertIn("avi", described["animation_formats"])
        self.assertIn("wav", described["animation_formats"])
        self.assertIn("audio", described["contracts"])
        self.assertIn("avi",
                      described["mp4"]["alternatives"])

    def test_snapshots_avi_wav_share_frames_chain(self):
        snapshots = [_living_status(tick=45),
                     _living_status(tick=46, rain=20.0)]
        framed = world_render(action="frames",
                              snapshots=snapshots,
                              format="svg")
        for fmt, kw in (("avi", {"pixel_width": 96,
                                 "pixel_height": 72}),
                        ("wav", {})):
            out = world_render(
                action="animate", snapshots=snapshots,
                animation_format=fmt, fps=4, **kw)
            self.assertTrue(out["ok"], (fmt, out))
            self.assertEqual(out["chain_hash"],
                             framed["chain_hash"])
            self.assertEqual(
                out["mux_manifest"]["chain_hash"],
                framed["chain_hash"])
            self.assertEqual(out["audio"]["samples"],
                             round(2 * 22050 / 4))



class _FakeEncoderRunner:
    """Labelled fixture for the ffmpeg provision seam.

    Answers version/encoder probes from a fixed capability set,
    writes fixture container bytes on encode, and answers
    ffprobe/decode from the recorded encode argv. Every receipt
    produced through it must say fixture, never live encode.
    """

    def __init__(self, encoders=("libvpx-vp9", "libopus",
                                 "libx264", "aac"),
                 timeout_encode=False, bad_dims=False):
        self.encoders = encoders
        self.timeout_encode = timeout_encode
        self.bad_dims = bad_dims
        self.calls = []
        self.encode_argv = None
        self.encode_input_bytes = 0

    def __call__(self, argv, timeout_s, input_bytes=None):
        self.calls.append(list(argv))
        program = os.path.basename(argv[0])
        if argv[1:] == ["-version"]:
            return {"returncode": 0, "timed_out": False,
                    "stdout": f"{program} version 9.9-fixture\n"
                              .encode(), "stderr": ""}
        if "-encoders" in argv:
            lines = ["Encoders:", " ------"]
            for name in self.encoders:
                kind = "A" if name in ("libopus", "aac") \
                    else "V"
                lines.append(f" {kind}..... {name} fixture")
            return {"returncode": 0, "timed_out": False,
                    "stdout": "\n".join(lines).encode(),
                    "stderr": ""}
        if program == "ffprobe":
            enc = self.encode_argv
            width, height = (int(v) for v in
                             enc[enc.index("-s") + 1]
                             .split("x"))
            if self.bad_dims:
                width += 2
            venc = enc[enc.index("-c:v") + 1]
            aenc = enc[enc.index("-c:a") + 1]
            vcodec = {"libvpx-vp9": "vp9",
                      "libx264": "h264"}[venc]
            acodec = {"libopus": "opus", "aac": "aac"}[aenc]
            container = "matroska,webm" if vcodec == "vp9" \
                else "mov,mp4,m4a,3gp,3g2,mj2"
            frames = self.encode_input_bytes // (width * height
                                                 * 3) \
                if not self.bad_dims else 6
            fps = int(enc[enc.index("-r") + 1])
            payload = {
                "streams": [
                    {"codec_type": "video",
                     "codec_name": vcodec,
                     "width": width, "height": height},
                    {"codec_type": "audio",
                     "codec_name": acodec}],
                "format": {"format_name": container,
                           "duration": str(frames / fps)}}
            return {"returncode": 0, "timed_out": False,
                    "stdout": json.dumps(payload).encode(),
                    "stderr": ""}
        if "null" in argv:
            return {"returncode": 0, "timed_out": False,
                    "stdout": b"", "stderr": ""}
        # Encode: record argv, write fixture container bytes.
        self.encode_argv = list(argv)
        self.encode_input_bytes = len(input_bytes or b"")
        if self.timeout_encode:
            return {"returncode": None, "timed_out": True,
                    "stdout": b"",
                    "stderr": "timed out (fixture)"}
        out_path = argv[-1]
        magic = b"\x1aE\xdf\xa3" if out_path.endswith(".webm") \
            else b"\x00\x00\x00\x18ftypisom"
        with open(out_path, "wb") as handle:
            handle.write(magic + b"fixture-container-bytes")
        return {"returncode": 0, "timed_out": False,
                "stdout": b"", "stderr": ""}


def _ffmpeg_provisioned(fmt):
    spec = kernel.PROVISION_FORMATS[fmt]
    if not shutil.which("ffmpeg") or not shutil.which(
            "ffprobe"):
        return False
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"],
        capture_output=True, text=True, timeout=10)
    listed = {line.split()[1] for line
              in out.stdout.splitlines()
              if len(line.split()) >= 2
              and len(line.split()[0]) == 6}
    return {spec["video_encoder"],
            spec["audio_encoder"]} <= listed


class TestWebmMp4Provision(unittest.TestCase):
    def _export(self, fmt, **kw):
        kwargs = dict(action="animate", scene=BALL_SCENE,
                      animation_format=fmt, frame_count=6,
                      stride=20, fps=6, pixel_width=96,
                      pixel_height=72)
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_missing_binaries_provision_required_named(self):
        with mock.patch.object(kernel.shutil, "which",
                               return_value=None):
            for fmt in ("webm", "mp4"):
                out = self._export(fmt)
                self.assertFalse(out["ok"], fmt)
                self.assertEqual(out["error_kind"],
                                 "provision_required")
                self.assertIn("binary:ffmpeg", out["error"])
                self.assertIn("binary:ffprobe", out["error"])
                self.assertIn("install ffmpeg", out["error"])
                self.assertIn("avi", out["error"])
                self.assertIn("gif", out["error"])
                self.assertNotIn("export", out)
                self.assertNotIn("export_base64", out)
                missing = out["provision_required"]["missing"]
                self.assertIn("binary:ffmpeg", missing)
        with mock.patch.object(kernel.shutil, "which",
                               return_value=None):
            plain = world_render(
                action="ask",
                text="export bouncing balls as webm")
            self.assertFalse(plain["ok"])
            self.assertEqual(plain["error_kind"],
                             "provision_required")

    def test_missing_codec_named_other_format_exports(self):
        fake = _FakeEncoderRunner(
            encoders=("libopus", "libx264", "aac"))
        with mock.patch.object(kernel, "_ENCODER_RUNNER",
                               fake):
            out = self._export("webm")
            self.assertFalse(out["ok"])
            self.assertEqual(out["error_kind"],
                             "provision_required")
            self.assertIn("encoder:libvpx-vp9", out["error"])
            self.assertNotIn("export_base64", out)
            ok = self._export("mp4")
            self.assertTrue(ok["ok"], ok)
            self.assertIn("fixture",
                          ok["encoder_receipt"]["proof"])
            self.assertEqual(
                ok["encoder_probe"]["runner"],
                "injected-fixture")

    def test_fixture_encode_binds_hashes_and_cleans_temp(self):
        for fmt, magic in (("webm", b"\x1aE\xdf\xa3"),
                           ("mp4", b"ftyp")):
            fake = _FakeEncoderRunner()
            with mock.patch.object(kernel, "_ENCODER_RUNNER",
                                   fake):
                out = self._export(fmt)
            self.assertTrue(out["ok"], (fmt, out))
            blob = base64.b64decode(out["export_base64"])
            self.assertTrue(
                blob.startswith(magic) if fmt == "webm"
                else blob[4:8] == magic)
            self.assertEqual(
                hashlib.sha256(blob).hexdigest(),
                out["export_sha256"])
            receipt = out["encoder_receipt"]
            self.assertEqual(receipt["sha256"],
                             out["export_sha256"])
            self.assertEqual(receipt["input_wav_sha256"],
                             out["audio_sha256"])
            self.assertIn("fixture", receipt["proof"])
            self.assertIn("not a live encode",
                          receipt["proof"])
            manifest = out["mux_manifest"]
            self.assertEqual(manifest["export_sha256"],
                             out["export_sha256"])
            self.assertEqual(manifest["chain_hash"],
                             out["chain_hash"])
            self.assertEqual(manifest[fmt]["status"],
                             "exported_probe_verified")
            self.assertEqual(
                manifest["encoder_receipt"]["sha256"],
                out["export_sha256"])
            for row, mrow in zip(out["frames"],
                                 manifest["frames"]):
                self.assertEqual(mrow["chain_hash"],
                                 row["chain_hash"])
                self.assertEqual(mrow["raster_sha256"],
                                 row["raster_sha256"])
            # Argv allowlist: only ffmpeg/ffprobe, no shell
            # metacharacters anywhere.
            for argv in fake.calls:
                self.assertIn(os.path.basename(argv[0]),
                              ("ffmpeg", "ffprobe"))
                for token in argv:
                    self.assertRegex(
                        token, r"^[A-Za-z0-9_@%+=:,./+\-]+$")
            # Temp dir cleaned up after encode.
            self.assertFalse(os.path.exists(
                os.path.dirname(fake.encode_argv[-1])))

    def test_encode_budgets_and_failures_refused_named(self):
        fake = _FakeEncoderRunner()
        with mock.patch.object(kernel, "_ENCODER_RUNNER",
                               fake):
            odd = self._export("webm", pixel_width=95)
            self.assertFalse(odd["ok"])
            self.assertIn("even pixel dimensions",
                          odd["error"])
            with mock.patch.object(
                    kernel, "MAX_ENCODE_INPUT_BYTES", 100):
                big = self._export("mp4")
                self.assertFalse(big["ok"])
                self.assertIn("encode input budget",
                              big["error"])
            with mock.patch.object(
                    kernel, "MAX_ANIMATION_BYTES", 8):
                capped = self._export("mp4")
                self.assertFalse(capped["ok"])
                self.assertIn("byte cap", capped["error"])
                self.assertNotIn("export_base64", capped)
        slow = _FakeEncoderRunner(timeout_encode=True)
        with mock.patch.object(kernel, "_ENCODER_RUNNER",
                               slow):
            out = self._export("webm")
            self.assertFalse(out["ok"])
            self.assertEqual(out["error_kind"],
                             "encode_timeout")
            self.assertIn("encode-time budget", out["error"])
            self.assertNotIn("export_base64", out)
        lying = _FakeEncoderRunner(bad_dims=True)
        with mock.patch.object(kernel, "_ENCODER_RUNNER",
                               lying):
            out = self._export("mp4")
            self.assertFalse(out["ok"])
            self.assertEqual(
                out["error_kind"],
                "encode_verification_failed")
            self.assertIn("dimensions", out["error"])
            self.assertNotIn("export_base64", out)

    def test_plain_words_and_describe_provision(self):
        for text, fmt in (
                ("export bouncing balls as webm", "webm"),
                ("export bouncing balls as mp4", "mp4")):
            parsed = parse_ask(text)
            self.assertEqual(parsed["action"], "animate")
            self.assertEqual(parsed["animation_format"], fmt)
            self.assertEqual(parsed["pixel_width"], 160)
            self.assertEqual(parsed["pixel_height"], 120)
        described = world_render(action="describe")
        for fmt in ("webm", "mp4"):
            self.assertIn(fmt, described["animation_formats"])
            self.assertEqual(described[fmt]["status"],
                             "probed_at_export")
            self.assertIn("ffmpeg",
                          described[fmt]["requires"])
            self.assertIn("avi",
                          described[fmt]["alternatives"])
        self.assertIn("provision", described["contracts"])
        self.assertEqual(
            described["caps"]["encode_timeout_s"],
            kernel.MAX_ENCODE_TIMEOUT_S)

    def test_real_ffmpeg_encode_when_provisioned(self):
        for fmt, magic in (("webm", b"\x1aE\xdf\xa3"),
                           ("mp4", b"ftyp")):
            if not _ffmpeg_provisioned(fmt):
                # Honest provision_required, never a fake.
                out = self._export(fmt)
                self.assertFalse(out["ok"], fmt)
                self.assertEqual(out["error_kind"],
                                 "provision_required")
                continue
            out = self._export(fmt)
            self.assertTrue(out["ok"], (fmt, out))
            blob = base64.b64decode(out["export_base64"])
            self.assertTrue(
                blob.startswith(magic) if fmt == "webm"
                else blob[4:8] == magic)
            receipt = out["encoder_receipt"]
            self.assertEqual(
                receipt["proof"],
                "ffmpeg-encode+ffprobe-verified")
            self.assertIn("ffmpeg version",
                          receipt["ffmpeg_version"])
            self.assertAlmostEqual(
                receipt["probed_duration_s"], 1.0, delta=0.35)
            # Independent ffprobe cross-check of the bytes.
            with tempfile.NamedTemporaryFile(
                    suffix=f".{fmt}") as handle:
                handle.write(blob)
                handle.flush()
                probe = subprocess.run(
                    ["ffprobe", "-v", "error",
                     "-show_streams", "-of", "json",
                     handle.name], capture_output=True,
                    text=True, timeout=15)
            streams = json.loads(probe.stdout)["streams"]
            kinds = {(s["codec_type"], s["codec_name"])
                     for s in streams}
            spec = kernel.PROVISION_FORMATS[fmt]
            self.assertIn(("video", spec["video_codec"]),
                          kinds)
            self.assertIn(("audio", spec["audio_codec"]),
                          kinds)
            again = self._export(fmt)
            self.assertEqual(again["export_sha256"],
                             out["export_sha256"])
            self.assertEqual(again["chain_hash"],
                             out["chain_hash"])


class TestGalleryPublishPacket(unittest.TestCase):
    def _gallery(self, **kw):
        kwargs = dict(action="gallery", scene=BALL_SCENE,
                      frame_count=6, stride=20, fps=6,
                      pixel_width=96, pixel_height=72,
                      thumbnail_width=48, thumbnail_height=36,
                      publish_title="drop gallery")
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_gallery_all_formats_one_chain_poster_thumbnail(self):
        out = self._gallery()
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            [e["format"] for e in out["entries"]],
            ["gif", "webm", "mp4", "avi", "png_sequence"])
        exported = [e for e in out["entries"] if e["exported"]]
        # gif/avi/png are stdlib and always export; webm/mp4
        # export only with the ffmpeg provision, else named.
        for fmt in ("gif", "avi", "png_sequence"):
            self.assertIn(fmt, out["exported_formats"])
        for entry in out["entries"]:
            if entry["exported"]:
                self.assertEqual(entry["chain_hash"],
                                 out["chain_hash"])
                self.assertEqual(len(entry["sha256"]), 64)
                if entry["format"] != "png_sequence":
                    blob = base64.b64decode(
                        entry["data_base64"])
                    self.assertEqual(
                        hashlib.sha256(blob).hexdigest(),
                        entry["sha256"])
            else:
                self.assertIn(entry["format"],
                              ("webm", "mp4"))
                self.assertEqual(entry["status"],
                                 "provision_required")
                self.assertIn("provision_required", entry)
        self.assertEqual(
            out["total_export_bytes"],
            sum(e["bytes"] for e in exported))
        poster = out["poster"]
        self.assertEqual(poster["index"], 3)
        blob = base64.b64decode(poster["data_base64"])
        self.assertTrue(blob.startswith(b"\x89PNG"))
        self.assertEqual(hashlib.sha256(blob).hexdigest(),
                         poster["sha256"])
        thumb = out["thumbnail"]
        self.assertEqual((thumb["width"], thumb["height"]),
                         (48, 36))
        tblob = base64.b64decode(thumb["data_base64"])
        self.assertTrue(tblob.startswith(b"\x89PNG"))
        self.assertEqual(hashlib.sha256(tblob).hexdigest(),
                         thumb["sha256"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        packet = out["publish_packet"]
        self.assertFalse(packet["deployed"])
        self.assertFalse(packet["published"])
        self.assertEqual(packet["publish_status"],
                         "not_published")
        self.assertEqual(packet["gallery_manifest_hash"],
                         out["manifest_hash"])
        self.assertEqual(packet["poster_sha256"],
                         poster["sha256"])
        self.assertTrue(packet["host_action_required"])
        verified = world_render(
            action="gallery_verify", publish_packet=packet,
            gallery_manifest=out["gallery_manifest"])
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_gallery_unprovisioned_named_not_fatal(self):
        with mock.patch.object(kernel.shutil, "which",
                               return_value=None):
            out = self._gallery()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["unavailable_formats"],
                         ["webm", "mp4"])
        self.assertEqual(out["exported_formats"],
                         ["gif", "avi", "png_sequence"])
        for entry in out["entries"]:
            if entry["format"] in ("webm", "mp4"):
                self.assertEqual(entry["status"],
                                 "provision_required")
                self.assertNotIn("data_base64", entry)
                self.assertIn("binary:ffmpeg",
                              entry["provision_required"]
                              ["missing"])
        packet = out["publish_packet"]
        self.assertEqual(packet["unavailable_formats"],
                         ["webm", "mp4"])
        verified = world_render(
            action="gallery_verify", publish_packet=packet,
            gallery_manifest=out["gallery_manifest"])
        self.assertTrue(verified["valid"], verified)

    def test_gallery_subset_poster_and_refusals(self):
        out = self._gallery(gallery_formats=["png", "gif"],
                            poster_index=0)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["exported_formats"],
                         ["png_sequence", "gif"])
        self.assertEqual(out["poster"]["index"], 0)
        for kw, fragment in (
                ({"gallery_formats": ["gif", "gif"]},
                 "duplicate"),
                ({"gallery_formats": ["mov"]}, "must be one of"),
                ({"gallery_formats": []}, "at least one"),
                ({"poster_index": 6}, "poster_index"),
                ({"thumbnail_width": 128}, "upscale"),
                ({"thumbnail_width": 8}, "thumbnail_width")):
            refused = self._gallery(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn(fragment, refused["error"])
        # Deterministic: same gallery, same manifest/packet.
        again = self._gallery(gallery_formats=["png", "gif"],
                              poster_index=0)
        self.assertEqual(out["manifest_hash"],
                         again["manifest_hash"])
        self.assertEqual(out["packet_hash"],
                         again["packet_hash"])

    def test_gallery_verify_tamper_and_claims(self):
        out = self._gallery(gallery_formats=["gif", "avi"])
        packet = json.loads(json.dumps(out["publish_packet"]))
        packet["entries"][0]["sha256"] = "0" * 64
        verified = world_render(
            action="gallery_verify", publish_packet=packet,
            gallery_manifest=out["gallery_manifest"])
        self.assertFalse(verified["valid"])
        self.assertIn("packet_hash_mismatch",
                      verified["findings"])
        self.assertFalse(verified["published"])
        claimed = json.loads(json.dumps(
            out["publish_packet"]))
        claimed["published"] = True
        claimed["deployed"] = True
        # Even a re-hashed claim is unverified host proof.
        core = {k: v for k, v in claimed.items()
                if k != "packet_hash"}
        claimed["packet_hash"] = kernel._hash(core)
        verified = world_render(
            action="gallery_verify", publish_packet=claimed)
        self.assertFalse(verified["valid"])
        self.assertTrue(any(
            "published_claim_unverified" in f
            for f in verified["findings"]))
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        manifest = json.loads(json.dumps(
            out["gallery_manifest"]))
        manifest["entries"][0]["sha256"] = "1" * 64
        verified = world_render(
            action="gallery_verify",
            publish_packet=out["publish_packet"],
            gallery_manifest=manifest)
        self.assertFalse(verified["valid"])
        self.assertIn("gallery_manifest_hash_mismatch",
                      verified["findings"])

    def test_gallery_plain_words_describe_register(self):
        for text in ("export bouncing balls gallery",
                     "publish packet for bouncing balls"):
            parsed = parse_ask(text)
            self.assertEqual(parsed["action"], "gallery", text)
            self.assertEqual(parsed["preset"], "bouncing")
            self.assertEqual(parsed["pixel_width"], 160)
        out = world_render(
            action="ask",
            text="export bouncing balls gallery 4 frames")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "gallery")
        self.assertIn("gif", out["exported_formats"])
        self.assertFalse(out["published"])
        described = world_render(action="describe")
        self.assertIn("gallery", described["actions"])
        self.assertIn("gallery", described["contracts"])
        self.assertIn("publish_packet",
                      described["contracts"])
        self.assertEqual(described["caps"]["gallery_bytes"],
                         kernel.MAX_GALLERY_BYTES)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("gallery_verify", endpoint)
        self.assertIn(
            'gallery_formats=params.get("gallery_formats")',
            endpoint)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in ("gallery", "gallery_verify"):
            self.assertIn(action,
                          captured["action_capabilities"])
        self.assertIn("gallery_formats",
                      captured["parameters"])
        self.assertIn("render.publish_packet",
                      captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action="gallery", preset="bouncing",
            frame_count=4, stride=10, fps=6,
            pixel_width=96, pixel_height=72,
            gallery_formats="gif,avi",
            thumbnail_width=48, thumbnail_height=36)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["exported_formats"],
                         ["gif", "avi"])
        self.assertFalse(out["deployed"])


class TestGalleryPublishAudit(unittest.TestCase):
    def _gallery(self, **kw):
        kwargs = dict(action="gallery", scene=BALL_SCENE,
                      frame_count=6, stride=20, fps=6,
                      pixel_width=96, pixel_height=72,
                      thumbnail_width=48, thumbnail_height=36,
                      publish_title="drop <b>gallery</b> |x|")
        kwargs.update(kw)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        return out

    def _audit(self, out, packet=None, manifest=None):
        return world_render(
            action="gallery_audit",
            publish_packet=packet if packet is not None
            else out["publish_packet"],
            gallery_manifest=manifest if manifest is not None
            else out["gallery_manifest"])

    @staticmethod
    def _codes(audit):
        return [row["code"] for row in audit["findings"]]

    def test_audit_clean_receipt_verify_reaudit(self):
        out = self._gallery()
        audit = self._audit(out)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["valid"], audit["findings"])
        self.assertEqual(audit["verdict"], "clean")
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        # Every exported payload + poster + thumbnail rehashed.
        self.assertGreaterEqual(audit["payloads_rehashed"], 5)
        receipt = audit["audit_receipt"]
        self.assertEqual(receipt["kind"],
                         "world-gallery-audit/1")
        core = {k: v for k, v in receipt.items()
                if k != "audit_hash"}
        self.assertEqual(kernel._hash(core),
                         receipt["audit_hash"])
        # Title rides only escaped in digest/receipt.
        self.assertIn("&lt;b&gt;", audit["digest"])
        self.assertNotIn("<b>", audit["digest"])
        self.assertIn("\\|x\\|", audit["digest"])
        verified = world_render(
            action="gallery_audit_verify",
            audit_receipt=receipt,
            publish_packet=out["publish_packet"],
            gallery_manifest=out["gallery_manifest"])
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["reaudit_hash"],
                         audit["audit_hash"])
        self.assertFalse(verified["published"])
        # Deterministic: same pair, same audit hash.
        self.assertEqual(self._audit(out)["audit_hash"],
                         audit["audit_hash"])
        # Tampered receipt (verdict flipped, rehashed) fails
        # verdict recomputation.
        forged = json.loads(json.dumps(receipt))
        forged["verdict"] = "critical"
        forged["valid"] = False
        core = {k: v for k, v in forged.items()
                if k != "audit_hash"}
        forged["audit_hash"] = kernel._hash(core)
        verified = world_render(
            action="gallery_audit_verify",
            audit_receipt=forged)
        self.assertFalse(verified["valid"])
        self.assertIn("verdict_mismatch",
                      verified["findings"])

    def test_audit_unprovisioned_honest_and_claimed_encoded(self):
        with mock.patch.object(kernel.shutil, "which",
                               return_value=None):
            out = self._gallery()
        audit = self._audit(out)
        self.assertTrue(audit["valid"], audit["findings"])
        self.assertEqual(audit["unavailable_formats"],
                         ["webm", "mp4"])
        honest = [r for r in audit["findings"]
                  if r["code"] == "provision_required_honest"]
        self.assertEqual(len(honest), 2)
        self.assertTrue(all(r["severity"] == "info"
                            for r in honest))
        # Claiming the unprovisioned webm encoded is critical.
        manifest = json.loads(json.dumps(
            out["gallery_manifest"]))
        webm = next(e for e in manifest["entries"]
                    if e["format"] == "webm")
        gif = next(e for e in manifest["entries"]
                   if e["format"] == "gif")
        webm["exported"] = True
        webm["data_base64"] = gif["data_base64"]
        webm["sha256"] = gif["sha256"]
        audit = self._audit(out, manifest=manifest)
        self.assertFalse(audit["valid"])
        self.assertEqual(audit["verdict"], "critical")
        self.assertIn("provision_claimed_encoded",
                      self._codes(audit))
        # Exported webm/mp4 without encoder receipt: proof
        # missing, never claimed encoded on trust (only when
        # the provision actually encoded them here).
        out = self._gallery()
        manifest = json.loads(json.dumps(
            out["gallery_manifest"]))
        stripped = 0
        for entry in manifest["entries"]:
            if entry["format"] in ("webm", "mp4") \
                    and entry["exported"]:
                entry.pop("encoder_receipt", None)
                entry.pop("proof", None)
                stripped += 1
        if stripped:
            audit = self._audit(out, manifest=manifest)
            self.assertIn("provision_proof_missing",
                          self._codes(audit))
            self.assertFalse(audit["valid"])

    def test_audit_forged_deployed_published_critical(self):
        out = self._gallery(gallery_formats=["gif", "avi"])
        packet = json.loads(json.dumps(out["publish_packet"]))
        packet["deployed"] = True
        packet["published"] = True
        packet["publish_status"] = "live"
        # Even a re-hashed forgery is critical, never fact.
        core = {k: v for k, v in packet.items()
                if k != "packet_hash"}
        packet["packet_hash"] = kernel._hash(core)
        audit = self._audit(out, packet=packet)
        self.assertEqual(audit["verdict"], "critical")
        self.assertFalse(audit["valid"])
        for code in ("deployed_claim_forged",
                     "published_claim_forged",
                     "publish_status_claim_forged"):
            row = next(r for r in audit["findings"]
                       if r["code"] == code)
            self.assertEqual(row["severity"], "critical")
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertIn("deployed=false", audit["digest"])

    def test_audit_tamper_matrix(self):
        out = self._gallery(
            gallery_formats=["gif", "avi", "png"])

        def mutated(fn):
            manifest = json.loads(json.dumps(
                out["gallery_manifest"]))
            fn(manifest)
            return self._audit(out, manifest=manifest)

        # Payload swapped under an unchanged manifest hash:
        # gallery_verify cannot see this, audit rehash does.
        audit = mutated(lambda m: m["entries"][0].update(
            data_base64=m["entries"][1]["data_base64"]))
        self.assertIn("entry_payload_hash_mismatch",
                      self._codes(audit))
        self.assertIn("container_signature_mismatch",
                      self._codes(audit))
        audit = mutated(lambda m: m["entries"][0].update(
            width=999))
        self.assertIn("dimension_mismatch",
                      self._codes(audit))
        self.assertIn("manifest_hash_mismatch",
                      self._codes(audit))
        audit = mutated(lambda m: m["entries"][0].update(
            duration_s=99.0))
        self.assertIn("duration_mismatch",
                      self._codes(audit))
        audit = mutated(lambda m: m["entries"][0].update(
            media_type="video/mp4"))
        self.assertIn("media_type_mismatch",
                      self._codes(audit))
        audit = mutated(lambda m: m.update(
            total_export_bytes=1))
        self.assertIn("total_bytes_mismatch",
                      self._codes(audit))
        audit = mutated(lambda m: m["entries"].append(
            dict(m["entries"][0])))
        self.assertIn("duplicate_format", self._codes(audit))
        audit = mutated(lambda m: m["entries"][0].update(
            format="mov"))
        self.assertIn("unknown_format", self._codes(audit))
        # Unavailable format unnamed in the packet.
        packet = json.loads(json.dumps(out["publish_packet"]))
        packet["unavailable_formats"] = ["webm"]
        audit = self._audit(out, packet=packet)
        self.assertIn("unavailable_formats_mismatch",
                      self._codes(audit))
        # Closed vocabulary: every finding code/severity is
        # from the fixed table.
        for row in audit["findings"]:
            self.assertEqual(
                kernel.AUDIT_FINDING_SEVERITY[row["code"]],
                row["severity"])

    def test_audit_poster_thumbnail_binding(self):
        out = self._gallery(gallery_formats=["gif", "png"])

        def mutated(fn):
            manifest = json.loads(json.dumps(
                out["gallery_manifest"]))
            fn(manifest)
            return self._audit(out, manifest=manifest)

        audit = mutated(lambda m: m["poster"].update(
            sha256="0" * 64))
        self.assertIn("poster_hash_mismatch",
                      self._codes(audit))
        self.assertIn("poster_binding_mismatch",
                      self._codes(audit))
        audit = mutated(lambda m: m["poster"].update(
            index=99))
        self.assertIn("poster_index_out_of_range",
                      self._codes(audit))
        # Thumbnail payload swapped for the poster: hash and
        # re-derivation both refuse it.
        audit = mutated(lambda m: m["thumbnail"].update(
            data_base64=m["poster"]["data_base64"]))
        self.assertIn("thumbnail_hash_mismatch",
                      self._codes(audit))
        self.assertIn("thumbnail_derivation_mismatch",
                      self._codes(audit))
        audit = mutated(lambda m: m["thumbnail"].update(
            width=9999))
        self.assertIn("thumbnail_upscale_claim",
                      self._codes(audit))
        packet = json.loads(json.dumps(out["publish_packet"]))
        packet["poster_sha256"] = "f" * 64
        audit = self._audit(out, packet=packet)
        self.assertIn("poster_binding_mismatch",
                      self._codes(audit))

    def test_audit_secret_path_refusal_and_inapplicable(self):
        out = self._gallery(gallery_formats=["gif"])
        packet = json.loads(json.dumps(out["publish_packet"]))
        packet["title"] = "token=supersecretvalue /home/x/y"
        audit = self._audit(out, packet=packet)
        self.assertFalse(audit["ok"])
        self.assertIn("never echoes", audit["error"])
        self.assertNotIn("supersecretvalue", audit["error"])
        self.assertNotIn("/home/x", audit["error"])
        manifest = json.loads(json.dumps(
            out["gallery_manifest"]))
        manifest["note"] = "/home/anu/private.txt"
        audit = self._audit(out, manifest=manifest)
        self.assertFalse(audit["ok"])
        self.assertNotIn("/home/anu", audit["error"])
        # Packet alone cannot be audited; manifest required.
        audit = world_render(
            action="gallery_audit",
            publish_packet=out["publish_packet"])
        self.assertFalse(audit["ok"])
        self.assertIn("gallery_manifest is required",
                      audit["error"])
        # Inapplicable params refused named, never ignored.
        for kw in (dict(action="gallery",
                        preset="bouncing",
                        audit_receipt="{}"),
                   dict(action="render", preset="bouncing",
                        publish_packet=out["publish_packet"]),
                   dict(action="gallery_audit",
                        publish_packet=out["publish_packet"],
                        gallery_manifest=out[
                            "gallery_manifest"],
                        frame_count=4)):
            refused = world_render(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused, never",
                          refused["error"])

    def test_audit_plain_words_describe_register_endpoint(self):
        for text in ("audit publish packet",
                     "audit bouncing balls gallery",
                     "audit the gallery packet"):
            self.assertEqual(parse_ask(text)["action"],
                             "gallery_audit", text)
        # Word-boundary: gallery export words still export.
        self.assertEqual(
            parse_ask("export bouncing balls gallery")
            ["action"], "gallery")
        out = self._gallery(gallery_formats=["gif", "avi"])
        asked = world_render(
            action="ask", text="audit publish packet",
            publish_packet=out["publish_packet"],
            gallery_manifest=out["gallery_manifest"])
        self.assertTrue(asked["valid"], asked)
        described = world_render(action="describe")
        for action in ("gallery_audit",
                       "gallery_audit_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn("gallery_audit",
                      described["contracts"])
        self.assertEqual(described["caps"]["audit_chars"],
                         kernel.MAX_AUDIT_CHARS)
        self.assertIn(
            "deployed_claim_forged",
            described["caps"]["audit_finding_codes"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("gallery_audit", endpoint)
        self.assertIn(
            'audit_receipt=params.get("audit_receipt")',
            endpoint)
        # Endpoint parity: POST audit 200, GET payload
        # POST-only refused, GET audit without payload is a
        # pure-read named refusal (no mutation surface).
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": "gallery_audit",
                    "publish_packet": out["publish_packet"],
                    "gallery_manifest":
                        out["gallery_manifest"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for query in ({"action": "gallery_audit",
                       "publish_packet": "{}"},
                      {"action": "gallery_audit_verify",
                       "audit_receipt": "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "gallery_audit"}))
        self.assertEqual(caught.exception.status, 400)
        # Register parity: MEM_READ audit actions, receipt
        # output, tool function audits from JSON strings.
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in ("gallery_audit",
                       "gallery_audit_verify"):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn("audit_receipt",
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_receipt",
            captured["metadata"]["graph"]["outputs"])
        audited = captured["func"](
            action="gallery_audit",
            publish_packet=json.dumps(out["publish_packet"]),
            gallery_manifest=json.dumps(
                out["gallery_manifest"]))
        self.assertTrue(audited["valid"], audited)
        self.assertFalse(audited["published"])



class TestGalleryAuditWatch(unittest.TestCase):
    def _gallery(self, **kw):
        kwargs = dict(action="gallery", scene=BALL_SCENE,
                      frame_count=6, stride=20, fps=6,
                      pixel_width=96, pixel_height=72,
                      thumbnail_width=48, thumbnail_height=36,
                      gallery_formats=["gif", "avi"],
                      publish_title="drop <b>gallery</b> |x|")
        kwargs.update(kw)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        return out

    def _watch(self, out, previous=None, packet=None,
               manifest=None):
        return world_render(
            action="gallery_audit_watch",
            previous_audit_receipt=previous,
            publish_packet=packet if packet is not None
            else out["publish_packet"],
            gallery_manifest=manifest if manifest is not None
            else out["gallery_manifest"])

    def test_watch_baseline_no_change_verify_rederives(self):
        out = self._gallery()
        base = self._watch(out)
        self.assertTrue(base["ok"], base)
        self.assertEqual(base["events"], ["baseline"])
        self.assertEqual(base["primary_event"], "baseline")
        self.assertFalse(base["alert"])
        self.assertIsNone(base["previous_audit_hash"])
        self.assertFalse(base["deployed"])
        self.assertFalse(base["published"])
        receipt = base["watch_receipt"]
        self.assertEqual(receipt["kind"],
                         "world-gallery-audit-watch/1")
        core = {k: v for k, v in receipt.items()
                if k != "watch_hash"}
        self.assertEqual(kernel._hash(core),
                         receipt["watch_hash"])
        self.assertIn("&lt;b&gt;", base["digest"])
        self.assertNotIn("<b>", base["digest"])
        # Chain from the watch receipt itself (caller-owned,
        # no server state): same pair is no_change.
        again = self._watch(out, previous=receipt)
        self.assertEqual(again["events"], ["no_change"])
        self.assertEqual(again["previous_audit_hash"],
                         base["current_audit_hash"])
        # Chain from the bare audit receipt agrees exactly.
        direct = self._watch(out,
                             previous=base["audit_receipt"])
        self.assertEqual(direct["watch_hash"],
                         again["watch_hash"])
        # Verify alone re-derives; verify with previous +
        # packet + manifest re-runs the whole watch.
        for kw in (dict(watch_receipt=again["watch_receipt"]),
                   dict(watch_receipt=again["watch_receipt"],
                        previous_audit_receipt=base[
                            "audit_receipt"],
                        publish_packet=out["publish_packet"],
                        gallery_manifest=out[
                            "gallery_manifest"])):
            verified = world_render(
                action="gallery_audit_watch_verify", **kw)
            self.assertTrue(verified["valid"], verified)
            self.assertFalse(verified["published"])
        self.assertEqual(verified["rewatch_hash"],
                         again["watch_hash"])

    def test_watch_new_finding_and_forged_publish_attempt(self):
        out = self._gallery()
        base = self._watch(out)
        # Payload tamper under the same manifest: new
        # high findings, alert, no forged event.
        manifest = json.loads(json.dumps(
            out["gallery_manifest"]))
        manifest["entries"][0]["data_base64"] = manifest[
            "entries"][1]["data_base64"]
        watched = self._watch(
            out, previous=base["audit_receipt"],
            manifest=manifest)
        self.assertIn("new_finding", watched["events"])
        self.assertNotIn("forged_publish_attempt",
                         watched["events"])
        self.assertTrue(watched["alert"])
        codes = [r["code"] for r in watched["new_findings"]]
        self.assertIn("entry_payload_hash_mismatch", codes)
        # Re-hashed forged published claim is its own event,
        # primary over new_finding, never echoed as fact.
        packet = json.loads(json.dumps(out["publish_packet"]))
        packet["published"] = True
        packet["publish_status"] = "live"
        core = {k: v for k, v in packet.items()
                if k != "packet_hash"}
        packet["packet_hash"] = kernel._hash(core)
        watched = self._watch(
            out, previous=base["audit_receipt"],
            packet=packet)
        self.assertEqual(watched["primary_event"],
                         "forged_publish_attempt")
        self.assertIn("new_finding", watched["events"])
        self.assertTrue(watched["alert"])
        self.assertEqual(watched["current_verdict"],
                         "critical")
        self.assertFalse(watched["published"])
        self.assertIn("published=false", watched["digest"])
        # Baseline over an already-forged packet surfaces it
        # too; it is never a silent baseline.
        watched = self._watch(out, packet=packet)
        self.assertIn("baseline", watched["events"])
        self.assertEqual(watched["primary_event"],
                         "forged_publish_attempt")

    def test_watch_finding_resolved_and_recovered(self):
        out = self._gallery()
        packet = json.loads(json.dumps(out["publish_packet"]))
        packet["deployed"] = True
        core = {k: v for k, v in packet.items()
                if k != "packet_hash"}
        packet["packet_hash"] = kernel._hash(core)
        forged = self._watch(out, packet=packet)
        self.assertEqual(forged["current_verdict"],
                         "critical")
        watched = self._watch(
            out, previous=forged["audit_receipt"])
        self.assertIn("recovered", watched["events"])
        self.assertIn("finding_resolved", watched["events"])
        self.assertEqual(watched["primary_event"],
                         "recovered")
        self.assertFalse(watched["alert"])
        codes = [r["code"]
                 for r in watched["resolved_findings"]]
        self.assertIn("deployed_claim_forged", codes)
        self.assertEqual(watched["previous_verdict"],
                         "critical")
        self.assertEqual(watched["current_verdict"], "clean")

    def test_watch_provision_drift(self):
        # Unprovisioned webm/mp4 are honest info findings;
        # a later gallery where the unavailable set changed
        # is provision_drift, named, never faked encoded.
        with mock.patch.object(kernel.shutil, "which",
                               return_value=None):
            out = self._gallery(
                gallery_formats=["gif", "webm", "mp4"])
        base = self._watch(out)
        self.assertEqual(base["audit_receipt"][
            "unavailable_formats"], ["webm", "mp4"])
        self.assertTrue(base["valid"])
        later = self._gallery(gallery_formats=["gif", "avi"])
        watched = self._watch(
            later, previous=base["audit_receipt"])
        self.assertIn("provision_drift", watched["events"])
        self.assertEqual(watched["watch_receipt"][
            "previous_unavailable_formats"], ["webm", "mp4"])
        self.assertEqual(watched["audit_receipt"][
            "unavailable_formats"], [])
        # Same unavailable set again: no drift.
        watched = self._watch(
            out, previous=base["audit_receipt"])
        self.assertEqual(watched["events"], ["no_change"])

    def test_watch_unverified_previous_and_tamper_refused(self):
        out = self._gallery()
        base = self._watch(out)
        # Tampered previous receipt: hash verification
        # refuses the diff, named, never trusted.
        forged = json.loads(json.dumps(
            base["audit_receipt"]))
        forged["verdict"] = "critical"
        watched = self._watch(out, previous=forged)
        self.assertFalse(watched["ok"])
        self.assertIn("failed hash verification",
                      watched["error"])
        # Re-hashed but inconsistent previous also refused.
        core = {k: v for k, v in forged.items()
                if k != "audit_hash"}
        forged["audit_hash"] = kernel._hash(core)
        watched = self._watch(out, previous=forged)
        self.assertFalse(watched["ok"])
        self.assertIn("unverified receipt", watched["error"])
        # Wrong-kind previous refused named.
        watched = self._watch(out, previous={"kind": "x"})
        self.assertFalse(watched["ok"])
        self.assertIn("previous_audit_receipt must be",
                      watched["error"])
        # Tampered watch receipt fails verify; a re-hashed
        # event forgery fails vocabulary/precedence checks.
        receipt = json.loads(json.dumps(
            base["watch_receipt"]))
        receipt["events"] = ["no_change"]
        verified = world_render(
            action="gallery_audit_watch_verify",
            watch_receipt=receipt)
        self.assertFalse(verified["valid"])
        self.assertIn("watch_hash_mismatch",
                      verified["findings"])
        receipt["primary_event"] = "no_change"
        core = {k: v for k, v in receipt.items()
                if k != "watch_hash"}
        receipt["watch_hash"] = kernel._hash(core)
        verified = world_render(
            action="gallery_audit_watch_verify",
            watch_receipt=receipt)
        self.assertFalse(verified["valid"])
        self.assertIn("baseline_previous_mismatch",
                      verified["findings"])
        # Inapplicable params refused named, never ignored.
        for kw in (dict(action="gallery_audit",
                        publish_packet=out["publish_packet"],
                        gallery_manifest=out[
                            "gallery_manifest"],
                        previous_audit_receipt=base[
                            "audit_receipt"]),
                   dict(action="gallery_audit_watch",
                        publish_packet=out["publish_packet"],
                        gallery_manifest=out[
                            "gallery_manifest"],
                        audit_receipt=base["audit_receipt"]),
                   dict(action="render", preset="bouncing",
                        watch_receipt=base["watch_receipt"]),
                   dict(action="gallery_audit_watch",
                        publish_packet=out["publish_packet"],
                        gallery_manifest=out[
                            "gallery_manifest"],
                        frame_count=4)):
            refused = world_render(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused, never",
                          refused["error"])

    def test_watch_plain_words_describe_register_endpoint(self):
        for text in ("watch publish packet audit",
                     "watch the gallery audit",
                     "monitor publish packet"):
            self.assertEqual(parse_ask(text)["action"],
                             "gallery_audit_watch", text)
        # Word-boundary: audit/export words keep their own
        # actions; watch needs an audit/gallery subject.
        self.assertEqual(parse_ask("audit publish packet")
                         ["action"], "gallery_audit")
        self.assertEqual(
            parse_ask("export bouncing balls gallery")
            ["action"], "gallery")
        out = self._gallery()
        asked = world_render(
            action="ask", text="watch publish packet audit",
            publish_packet=out["publish_packet"],
            gallery_manifest=out["gallery_manifest"])
        self.assertEqual(asked["events"], ["baseline"])
        described = world_render(action="describe")
        for action in ("gallery_audit_watch",
                       "gallery_audit_watch_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn("gallery_audit_watch",
                      described["contracts"])
        self.assertEqual(
            described["caps"]["audit_watch_events"],
            list(kernel.AUDIT_WATCH_EVENTS))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("gallery_audit_watch", endpoint)
        self.assertIn("previous_audit_receipt=params.get(",
                      endpoint)
        self.assertIn('watch_receipt=params.get("watch_'
                      'receipt")', endpoint)
        # Endpoint parity: POST watch + watch_verify 200,
        # GET payloads POST-only refused.
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": "gallery_audit_watch",
                    "publish_packet": out["publish_packet"],
                    "gallery_manifest": out[
                        "gallery_manifest"]}))
        self.assertEqual(status, 200)
        watched = json.loads(payload)
        self.assertEqual(watched["events"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": "gallery_audit_watch_verify",
                    "watch_receipt": watched[
                        "watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for query in ({"action": "gallery_audit_watch",
                       "previous_audit_receipt": "{}"},
                      {"action": "gallery_audit_watch_verify",
                       "watch_receipt": "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        # Register parity: MEM_READ watch actions, receipt
        # output, tool function watches from JSON strings.
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in ("gallery_audit_watch",
                       "gallery_audit_watch_verify"):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        for param in ("previous_audit_receipt",
                      "watch_receipt"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        watched = captured["func"](
            action="gallery_audit_watch",
            publish_packet=json.dumps(out["publish_packet"]),
            gallery_manifest=json.dumps(
                out["gallery_manifest"]))
        self.assertEqual(watched["events"], ["baseline"])
        self.assertFalse(watched["published"])


class TestGalleryAuditWatchDelivery(unittest.TestCase):
    def _gallery(self, **kw):
        kwargs = dict(action="gallery", scene=BALL_SCENE,
                      frame_count=6, stride=20, fps=6,
                      pixel_width=96, pixel_height=72,
                      thumbnail_width=48, thumbnail_height=36,
                      gallery_formats=["gif", "avi"],
                      publish_title="drop gallery")
        kwargs.update(kw)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        return out

    def _watch(self, out, previous=None, packet=None,
               manifest=None):
        watched = world_render(
            action="gallery_audit_watch",
            previous_audit_receipt=previous,
            publish_packet=packet if packet is not None
            else out["publish_packet"],
            gallery_manifest=manifest if manifest is not None
            else out["gallery_manifest"])
        self.assertTrue(watched["ok"], watched)
        return watched

    def _deliver(self, watched, **kw):
        kwargs = dict(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"})
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_planned_rung_down_strict_authorize(self):
        watched = self._watch(self._gallery())
        # Not authorized: planned only, sender never called.
        calls = []
        out = self._deliver(
            watched, delivery_sender=calls.append)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "planned")
        self.assertEqual(out["reason"], "not_authorized")
        self.assertEqual(calls, [])
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        receipt = out["delivery_receipt"]
        self.assertEqual(
            receipt["kind"],
            "world-gallery-audit-watch-delivery/1")
        verified = world_render(
            action="gallery_audit_watch_delivery_verify",
            delivery_receipt=receipt)
        self.assertTrue(verified["valid"], verified)
        # Authorized but no sender injected (tool/endpoint
        # surface): rung_down named, no send claimed.
        out = self._deliver(watched, delivery_authorize=True)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"], "no_sender_injected")
        # Truthy authorize refuses named, never coerced.
        for bad in ("yes", 1, [True]):
            refused = self._deliver(
                watched, delivery_authorize=bad,
                delivery_sender=calls.append)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("strict boolean", refused["error"])
        self.assertEqual(calls, [])

    def test_acked_injected_sender_fixture_never_live(self):
        watched = self._watch(self._gallery())
        envelopes = []

        def sender(envelope):
            envelopes.append(envelope)
            return {"status": "ack", "ack_ref": "msg-1"}

        out = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=sender, delivery_now=1000)
        self.assertEqual(out["status"], "acked", out)
        self.assertEqual(len(envelopes), 1)
        self.assertEqual(envelopes[0]["channel"], "chat")
        self.assertEqual(envelopes[0]["target_ref"],
                         "ops-room")
        self.assertTrue(envelopes[0]["ack_is_not_fixed"])
        # Raw target never rides in the receipt; ack is the
        # sender's claim, ack != fixed, live stays False.
        self.assertNotIn("ops-room",
                         json.dumps(out["delivery_receipt"]))
        self.assertNotIn("msg-1",
                         json.dumps(out["delivery_receipt"]))
        self.assertIn("ack != fixed", out["proof"])
        self.assertFalse(out["live"])
        verified = world_render(
            action="gallery_audit_watch_delivery_verify",
            delivery_receipt=out["delivery_receipt"])
        self.assertTrue(verified["valid"], verified)
        # Tampered delivery receipt fails verify named.
        forged = json.loads(json.dumps(
            out["delivery_receipt"]))
        forged["status"] = "acked"
        forged["live"] = True
        verified = world_render(
            action="gallery_audit_watch_delivery_verify",
            delivery_receipt=forged)
        self.assertFalse(verified["valid"])
        self.assertIn("live_claim_forged",
                      verified["findings"])
        # Fixture sender ack is never live.
        out = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=sender,
            delivery_spec={"channel": "log",
                           "target_ref": "fixture-sink",
                           "fixture": True})
        self.assertEqual(out["status"], "acked")
        self.assertEqual(out["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])

    def test_dedupe_cooldown_and_forged_exemption(self):
        gallery = self._gallery()
        base = self._watch(gallery)
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "ack"}

        first = self._deliver(
            base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=1000)
        self.assertEqual(first["status"], "acked")
        # Same watch+spec inside cooldown: suppressed,
        # sender not called again.
        again = self._deliver(
            base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=1100,
            prior_delivery=first["delivery_receipt"])
        self.assertEqual(again["status"], "suppressed")
        self.assertEqual(again["reason"], "dedupe_cooldown")
        self.assertEqual(len(calls), 1)
        # After cooldown it delivers again.
        later = self._deliver(
            base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=100000,
            prior_delivery=first["delivery_receipt"])
        self.assertEqual(later["status"], "acked")
        self.assertEqual(len(calls), 2)
        # Forged claim alarms every poll (PR #159 fold):
        # dedupe/cooldown never suppresses it.
        packet = json.loads(json.dumps(
            gallery["publish_packet"]))
        packet["published"] = True
        packet["publish_status"] = "live"
        core = {k: v for k, v in packet.items()
                if k != "packet_hash"}
        packet["packet_hash"] = kernel._hash(core)
        forged = self._watch(
            gallery, previous=base["audit_receipt"],
            packet=packet)
        self.assertEqual(forged["primary_event"],
                         "forged_publish_attempt")
        one = self._deliver(
            forged, delivery_authorize=True,
            delivery_sender=sender, delivery_now=2000)
        self.assertEqual(one["status"], "acked")
        self.assertTrue(
            one["classification"]["forged_claim"])
        two = self._deliver(
            forged, delivery_authorize=True,
            delivery_sender=sender, delivery_now=2010,
            prior_delivery=one["delivery_receipt"])
        self.assertEqual(two["status"], "acked")
        self.assertTrue(
            two["delivery_receipt"]["forged_dedupe_exempt"])

    def test_bounded_retry_dead_letter_partial(self):
        watched = self._watch(self._gallery())
        calls = []

        def flaky(envelope):
            calls.append(envelope)
            if len(calls) < 3:
                return {"status": "nack", "retryable": True}
            return {"status": "ack"}

        out = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=flaky)
        self.assertEqual(out["status"], "acked")
        self.assertEqual(len(out["attempts"]), 3)
        chain = [row["attempt_hash"]
                 for row in out["attempts"]]
        self.assertEqual(
            out["attempts"][1]["prev_attempt_hash"],
            chain[0])
        verified = world_render(
            action="gallery_audit_watch_delivery_verify",
            delivery_receipt=out["delivery_receipt"])
        self.assertTrue(verified["valid"], verified)
        # Bounded retry exhausted: dead_letter named.
        out = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "fail", "retryable": True},
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall",
                           "max_attempts": 2})
        self.assertEqual(out["status"], "dead_letter")
        self.assertEqual(len(out["attempts"]), 2)
        # Sender raising is a failed attempt, then
        # dead-letter; never an exception leak or a claim.
        def boom(envelope):
            raise RuntimeError("sender down")

        out = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=boom,
            delivery_spec={"channel": "webhook",
                           "target_ref": "hook-1",
                           "max_attempts": 1})
        self.assertEqual(out["status"], "dead_letter")
        self.assertNotIn("sender down", json.dumps(out))
        # Mixed targets: partial named, per-target statuses.
        def mixed(envelope):
            if envelope["channel"] == "chat":
                return {"status": "ack"}
            return {"status": "nack", "retryable": False}

        out = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=mixed,
            delivery_spec={"targets": [
                {"channel": "chat", "target_ref": "ops"},
                {"channel": "email",
                 "target_ref": "ops@example.com"}]})
        self.assertEqual(out["status"], "partial")
        statuses = {row["channel"]: row["status"]
                    for row in out["delivery_receipt"][
                        "target_statuses"]}
        self.assertEqual(statuses["chat"], "acked")
        self.assertEqual(statuses["email"], "dead_letter")
        verified = world_render(
            action="gallery_audit_watch_delivery_verify",
            delivery_receipt=out["delivery_receipt"])
        self.assertTrue(verified["valid"], verified)

    def test_rung_down_unverifiable_severity_provision(self):
        gallery = self._gallery()
        base = self._watch(gallery)
        calls = []
        tampered = json.loads(json.dumps(
            base["watch_receipt"]))
        tampered["events"] = ["recovered"]
        out = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=tampered, delivery_authorize=True,
            delivery_sender=calls.append,
            delivery_spec={"channel": "chat",
                           "target_ref": "ops"})
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(
            out["reason"], "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        # Severity gate: no_change (info) under the sealed
        # default low gate is suppressed named.
        again = self._watch(
            gallery, previous=base["audit_receipt"])
        self.assertEqual(again["events"], ["no_change"])
        out = self._deliver(
            again, delivery_authorize=True,
            delivery_sender=calls.append)
        self.assertEqual(out["status"], "suppressed")
        self.assertEqual(out["reason"], "below_min_severity")
        self.assertEqual(calls, [])
        # Provision regression directionality (PR #159
        # fold): exported avi vanishes -> regression, high.
        with mock.patch.object(kernel.shutil, "which",
                               return_value=None):
            later = self._gallery(
                gallery_formats=["gif", "webm"])
        watched = self._watch(
            later, previous=base["audit_receipt"])
        self.assertIn("provision_drift", watched["events"])
        out = self._deliver(watched)
        self.assertEqual(
            out["classification"]["provision"],
            "provision_regression")
        self.assertIn(
            "avi",
            out["classification"]["regressed_formats"])
        self.assertEqual(
            out["classification"]["severity"], "high")

    def test_spec_refusals_secret_path_inapplicable(self):
        watched = self._watch(self._gallery())
        for spec, fragment in (
                ({"channel": "sms", "target_ref": "x"},
                 "allowlist"),
                ({"channel": "chat", "target_ref": "x",
                  "max_attempts": 99}, "max_attempts"),
                ({"channel": "chat", "target_ref": "x",
                  "cooldown_seconds": -1}, "cooldown"),
                ({"channel": "chat", "target_ref": "x",
                  "label": "y" * 81}, "label"),
                ({"channel": "chat", "target_ref": "x",
                  "bogus": 1}, "unknown field")):
            refused = self._deliver(
                watched, delivery_spec=spec)
            self.assertFalse(refused["ok"], spec)
            self.assertIn(fragment, refused["error"])
        # Secret/path input refused without echo.
        secret = "token=supersecretvalue"
        refused = self._deliver(
            watched, delivery_spec={
                "channel": "chat", "target_ref": secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue",
                         refused["error"])
        refused = self._deliver(
            watched, delivery_spec={
                "channel": "chat", "target_ref": "ops",
                "label": "api_key here"})
        self.assertFalse(refused["ok"])
        self.assertIn("never echoed", refused["error"])
        # Inapplicable delivery params refused named.
        for kw in (dict(action="gallery_audit_watch",
                        publish_packet={},
                        delivery_spec={"channel": "chat",
                                       "target_ref": "x"}),
                   dict(action="render", preset="bouncing",
                        delivery_receipt={}),
                   dict(action="gallery_audit_watch_deliver",
                        watch_receipt=watched[
                            "watch_receipt"],
                        delivery_sender=lambda env: None,
                        frame_count=4)):
            refused = world_render(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused, never",
                          refused["error"])

    def test_plain_describe_register_endpoint(self):
        for text in ("deliver gallery audit watch",
                     "deliver the watch audit"):
            self.assertEqual(
                parse_ask(text)["action"],
                "gallery_audit_watch_deliver", text)
        self.assertEqual(
            parse_ask("verify deliver gallery audit watch")[
                "action"],
            "gallery_audit_watch_delivery_verify")
        self.assertEqual(
            parse_ask("watch publish packet audit")["action"],
            "gallery_audit_watch")
        described = world_render(action="describe")
        for action in ("gallery_audit_watch_deliver",
                       "gallery_audit_watch_delivery_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn("gallery_audit_watch_delivery",
                      described["contracts"])
        self.assertEqual(
            described["caps"][
                "audit_watch_delivery_channels"],
            list(kernel.GALLERY_WATCH_DELIVERY_CHANNELS))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("gallery_audit_watch_deliver",
                      endpoint)
        self.assertIn("delivery_spec=params.get(", endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        watched = self._watch(self._gallery())
        # POST deliver plans only (no sender injected).
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": "gallery_audit_watch_deliver",
                    "watch_receipt": watched[
                        "watch_receipt"],
                    "delivery_authorize": True,
                    "delivery_spec": {
                        "channel": "chat",
                        "target_ref": "ops"}}))
        self.assertEqual(status, 200)
        delivered = json.loads(payload)
        self.assertEqual(delivered["status"], "rung_down")
        self.assertEqual(delivered["reason"],
                         "no_sender_injected")
        self.assertFalse(delivered["published"])
        # POST verify re-derives; GET verify is pure-read
        # rung_down; GET deliver/payloads refused POST-only.
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_verify",
                    "delivery_receipt": delivered[
                        "delivery_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action":
                        "gallery_audit_watch_delivery_"
                        "verify"}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in ({"action":
                       "gallery_audit_watch_deliver"},
                      {"action":
                       "gallery_audit_watch_delivery_verify",
                       "delivery_receipt": "{}"},
                      {"action":
                       "gallery_audit_watch_deliver",
                       "delivery_authorize": "true"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        # Truthy authorize over POST refuses strict.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": "gallery_audit_watch_deliver",
                    "watch_receipt": watched[
                        "watch_receipt"],
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("strict", caught.exception.message)
        # Register parity: MEM_READ, params, graph output,
        # tool function plans from JSON strings.
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in ("gallery_audit_watch_deliver",
                       "gallery_audit_watch_delivery_verify"):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        for param in ("delivery_spec", "delivery_authorize",
                      "prior_delivery", "delivery_receipt"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_receipt",
            captured["metadata"]["graph"]["outputs"])
        planned = captured["func"](
            action="gallery_audit_watch_deliver",
            watch_receipt=json.dumps(watched["watch_receipt"]),
            delivery_spec=json.dumps(
                {"channel": "log", "target_ref": "sink"}))
        self.assertEqual(planned["status"], "planned")
        self.assertFalse(planned["published"])


class TestGalleryDeliveryAudit(unittest.TestCase):
    """Delivery audit successor: read-only re-derivation over
    caller-owned delivery receipts."""

    def _gallery(self, **kw):
        kwargs = dict(action="gallery", scene=BALL_SCENE,
                      frame_count=6, stride=20, fps=6,
                      pixel_width=96, pixel_height=72,
                      thumbnail_width=48, thumbnail_height=36,
                      gallery_formats=["gif", "avi"],
                      publish_title="drop gallery")
        kwargs.update(kw)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        return out

    def _watch(self, out, previous=None, packet=None):
        watched = world_render(
            action="gallery_audit_watch",
            previous_audit_receipt=previous,
            publish_packet=packet if packet is not None
            else out["publish_packet"],
            gallery_manifest=out["gallery_manifest"])
        self.assertTrue(watched["ok"], watched)
        return watched

    def _deliver(self, watched, **kw):
        kwargs = dict(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _audit(self, receipts, **kw):
        return world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=receipts, **kw)

    @staticmethod
    def _codes(out):
        return [row["code"] for row in out["findings"]]

    @staticmethod
    def _rehash(receipt):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != "delivery_hash"}
        receipt["delivery_hash"] = kernel._hash(core)
        return receipt

    def test_clean_acked_partial_dead_letter_and_verify(self):
        watched = self._watch(self._gallery())
        acked = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "ack", "ack_ref": "msg-1"},
            delivery_now=1000)
        self.assertEqual(acked["status"], "acked")
        out = self._audit(
            [acked["delivery_receipt"]],
            watch_receipt=watched["watch_receipt"])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertTrue(out["valid"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["attempts_checked"], 1)
        self.assertEqual(
            len(out["expected_envelopes"][0]
                ["envelope_hashes"]), 1)
        self.assertNotIn(
            "ops-room", json.dumps(out))
        self.assertFalse(out["live"])
        self.assertFalse(out["published"])
        receipt = out["delivery_audit_receipt"]
        self.assertEqual(
            receipt["kind"],
            "world-gallery-audit-watch-delivery-audit/1")
        verified = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "verify",
            delivery_audit_receipt=receipt,
            delivery_receipts=[acked["delivery_receipt"]],
            watch_receipt=watched["watch_receipt"])
        self.assertTrue(verified["valid"], verified)
        # Partial + dead-letter completeness re-derives clean.
        def mixed(env):
            if env["channel"] == "chat":
                return {"status": "ack"}
            return {"status": "nack", "retryable": False}
        partial = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=mixed, delivery_now=2000,
            delivery_spec={"targets": [
                {"channel": "chat", "target_ref": "ops"},
                {"channel": "email",
                 "target_ref": "ops@example.com"}]})
        self.assertEqual(partial["status"], "partial")
        dead = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "fail", "retryable": True},
            delivery_now=3000,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall",
                           "max_attempts": 2})
        self.assertEqual(dead["status"], "dead_letter")
        out = self._audit([partial["delivery_receipt"],
                           dead["delivery_receipt"]])
        # Second receipt does not bind the first as prior:
        # chain break is the only finding, statuses clean.
        self.assertEqual(
            self._codes(out), ["prior_chain_break"], out)
        out = self._audit([partial["delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        out = self._audit([dead["delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        self.assertEqual(out["attempts_checked"], 2)
        # Planned / rung_down / suppressed receipts audit
        # clean too (no attempts, named reasons).
        planned = self._deliver(watched, delivery_now=4000)
        self.assertEqual(planned["status"], "planned")
        out = self._audit([planned["delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        rung = self._deliver(
            watched, delivery_authorize=True,
            delivery_now=5000)
        self.assertEqual(rung["status"], "rung_down")
        out = self._audit([rung["delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        # Empty audit / verify: rung_down, never clean.
        out = self._audit([])
        self.assertEqual(out["verdict"], "rung_down")
        self.assertFalse(out["valid"])
        verified = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "verify")
        self.assertEqual(verified["status"], "rung_down")
        self.assertFalse(verified["valid"])

    def test_hash_chain_envelope_tamper_findings(self):
        watched = self._watch(self._gallery())
        calls = []

        def flaky(env):
            calls.append(env)
            if len(calls) < 3:
                return {"status": "nack", "retryable": True}
            return {"status": "ack"}

        acked = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=1000)
        self.assertEqual(len(acked["attempts"]), 3)
        out = self._audit([acked["delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        # Tampered attempt outcome without rehash: chain +
        # delivery hash break named.
        forged = json.loads(json.dumps(
            acked["delivery_receipt"]))
        forged["attempts"][0]["outcome"] = "acked"
        out = self._audit([forged])
        self.assertIn("attempt_hash_mismatch",
                      self._codes(out))
        self.assertIn("delivery_hash_mismatch",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        # Rehashed status lie: acked claimed over a final
        # nack is status-inconsistent, completeness fails.
        forged = json.loads(json.dumps(
            acked["delivery_receipt"]))
        forged["attempts"] = forged["attempts"][:1]
        forged["attempt_chain_hash"] = \
            forged["attempts"][0]["attempt_hash"]
        forged["target_statuses"] = [{
            "target_index": 0, "channel": "chat",
            "status": "acked"}]
        out = self._audit([self._rehash(forged)])
        self.assertIn("status_inconsistent",
                      self._codes(out))
        self.assertIn("target_status_inconsistent",
                      self._codes(out))
        self.assertIn("retry_missing", self._codes(out))
        # Envelope drift: attempt channel disagrees with the
        # sealed spec target.
        forged = json.loads(json.dumps(
            acked["delivery_receipt"]))
        forged["attempts"][0]["channel"] = "pager"
        row = forged["attempts"][0]
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        row["attempt_hash"] = kernel._hash(row_core)
        for nxt in forged["attempts"][1:]:
            nxt["prev_attempt_hash"] = \
                forged["attempts"][
                    forged["attempts"].index(nxt) - 1][
                    "attempt_hash"]
            nxt_core = {k: v for k, v in nxt.items()
                        if k != "attempt_hash"}
            nxt["attempt_hash"] = kernel._hash(nxt_core)
        forged["attempt_chain_hash"] = \
            forged["attempts"][-1]["attempt_hash"]
        out = self._audit([self._rehash(forged)])
        self.assertIn("envelope_mismatch",
                      self._codes(out))
        # Spec seal tamper named.
        forged = json.loads(json.dumps(
            acked["delivery_receipt"]))
        forged["spec"]["cooldown_seconds"] = 0
        out = self._audit([self._rehash(forged)])
        self.assertIn("spec_seal_mismatch",
                      self._codes(out))
        # Dedupe key tamper named.
        forged = json.loads(json.dumps(
            acked["delivery_receipt"]))
        forged["dedupe_key"] = "0" * 64
        out = self._audit([self._rehash(forged)])
        self.assertIn("dedupe_key_mismatch",
                      self._codes(out))

    def test_dedupe_cooldown_forged_exempt(self):
        gallery = self._gallery()
        base = self._watch(gallery)
        sender = lambda env: {"status": "ack"}  # noqa: E731
        first = self._deliver(
            base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=1000)
        suppressed = self._deliver(
            base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=1100,
            prior_delivery=first["delivery_receipt"])
        self.assertEqual(suppressed["status"], "suppressed")
        out = self._audit(
            [first["delivery_receipt"],
             suppressed["delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        # A second acked inside cooldown (prior not bound,
        # same dedupe) is a dedupe/cooldown violation.
        repeat = self._deliver(
            base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=1200)
        out = self._audit(
            [first["delivery_receipt"],
             repeat["delivery_receipt"]])
        self.assertIn("dedupe_cooldown_violation",
                      self._codes(out))
        # Forged claim: exempt, alarms every poll, sequence
        # audits clean; suppressing it would be critical.
        packet = json.loads(json.dumps(
            gallery["publish_packet"]))
        packet["published"] = True
        packet["publish_status"] = "live"
        core = {k: v for k, v in packet.items()
                if k != "packet_hash"}
        packet["packet_hash"] = kernel._hash(core)
        forged_watch = self._watch(
            gallery, previous=base["audit_receipt"],
            packet=packet)
        one = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=2000)
        two = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=2010,
            prior_delivery=one["delivery_receipt"])
        self.assertEqual(two["status"], "acked")
        out = self._audit(
            [one["delivery_receipt"],
             two["delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        silenced = json.loads(json.dumps(
            two["delivery_receipt"]))
        silenced["status"] = "suppressed"
        silenced["reason"] = "dedupe_cooldown"
        silenced["attempts"] = []
        silenced.pop("attempt_chain_hash", None)
        silenced.pop("target_statuses", None)
        silenced.pop("forged_dedupe_exempt", None)
        out = self._audit([self._rehash(silenced)])
        self.assertIn("forged_claim_suppressed",
                      self._codes(out))
        self.assertEqual(out["verdict"], "critical")

    def test_fixture_live_ack_fixed_deployed_critical(self):
        watched = self._watch(self._gallery())
        fixture = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "fixture-sink",
                           "fixture": True})
        self.assertEqual(fixture["status"], "acked")
        out = self._audit([fixture["delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        for mutate, code in (
                (lambda r: r.update(live=True),
                 "fixture_as_live"),
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(
                    publish_status="live"),
                 "publish_status_claim_forged"),
                (lambda r: r.update(fixed=True),
                 "ack_as_fixed_claim")):
            forged = json.loads(json.dumps(
                fixture["delivery_receipt"]))
            mutate(forged)
            out = self._audit([self._rehash(forged)])
            self.assertIn(code, self._codes(out), code)
            self.assertEqual(out["verdict"], "critical")
            self.assertFalse(out["valid"])
            severities = {row["code"]: row["severity"]
                          for row in out["findings"]}
            self.assertEqual(severities[code], "critical")
        # Closed vocabulary: every finding code is pinned.
        for code in self._codes(out):
            self.assertIn(
                code,
                kernel.DELIVERY_AUDIT_FINDING_SEVERITY)

    def test_secret_path_refusal_no_echo_inapplicable(self):
        watched = self._watch(self._gallery())
        acked = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"})
        secret = "token=supersecretvalue123"
        forged = json.loads(json.dumps(
            acked["delivery_receipt"]))
        forged["spec"]["label"] = secret
        refused = self._audit([self._rehash(forged)])
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue",
                         refused["error"])
        self.assertIn("never echoes", refused["error"])
        forged = json.loads(json.dumps(
            acked["delivery_receipt"]))
        forged["proof"] = "/home/ops/private/path"
        refused = self._audit([self._rehash(forged)])
        self.assertFalse(refused["ok"])
        self.assertNotIn("/home/ops", refused["error"])
        # Over-cap sequence refused named, never truncated.
        refused = self._audit(
            [acked["delivery_receipt"]] * 51)
        self.assertFalse(refused["ok"])
        self.assertIn("50", refused["error"])
        # Inapplicable params refused named.
        for kw in (dict(action="render", preset="bouncing",
                        delivery_receipts=[]),
                   dict(action="gallery_audit_watch_"
                               "delivery_audit",
                        delivery_receipts=[],
                        delivery_audit_receipt={}),
                   dict(action="gallery_audit_watch_"
                               "delivery_audit",
                        delivery_receipts=[],
                        delivery_spec={"channel": "chat",
                                       "target_ref": "x"})):
            refused = world_render(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused, never",
                          refused["error"])

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery delivery receipts")[
                "action"],
            "gallery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask("audit watch delivery receipts")[
                "action"],
            "gallery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery receipts")[
                "action"],
            "gallery_audit_watch_delivery_audit_verify")
        # Existing phrases keep their actions.
        self.assertEqual(
            parse_ask("verify deliver gallery audit watch")[
                "action"],
            "gallery_audit_watch_delivery_verify")
        self.assertEqual(
            parse_ask("deliver gallery audit watch")[
                "action"],
            "gallery_audit_watch_deliver")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit",
                "gallery_audit_watch_delivery_audit_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit",
            described["contracts"])
        self.assertEqual(
            described["caps"]["delivery_audit_receipts"], 50)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("delivery_receipts=params.get(",
                      endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        watched = self._watch(self._gallery())
        planned = self._deliver(watched)
        # POST audit over receipts; POST verify re-derives.
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_audit",
                    "delivery_receipts": [
                        planned["delivery_receipt"]],
                    "watch_receipt":
                        watched["watch_receipt"]}))
        self.assertEqual(status, 200)
        audited = json.loads(payload)
        self.assertEqual(audited["verdict"], "clean")
        self.assertFalse(audited["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": "gallery_audit_watch_"
                              "delivery_audit_verify",
                    "delivery_audit_receipt":
                        audited["delivery_audit_receipt"],
                    "delivery_receipts": [
                        planned["delivery_receipt"]],
                    "watch_receipt":
                        watched["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET audit/verify are pure-read rung_down; payloads
        # on GET refused POST-only, never query.
        for action in (
                "gallery_audit_watch_delivery_audit",
                "gallery_audit_watch_delivery_audit_verify"):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["published"])
        for query in (
                {"action":
                 "gallery_audit_watch_delivery_audit",
                 "delivery_receipts": "[]"},
                {"action": "gallery_audit_watch_"
                           "delivery_audit_verify",
                 "delivery_audit_receipt": "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        # Register parity: MEM_READ, params, graph output,
        # tool function audits from JSON strings.
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (
                "gallery_audit_watch_delivery_audit",
                "gallery_audit_watch_delivery_audit_verify"):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        for param in ("delivery_receipts",
                      "delivery_audit_receipt"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "receipt",
            captured["metadata"]["graph"]["outputs"])
        audited = captured["func"](
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=json.dumps(
                [planned["delivery_receipt"]]))
        self.assertEqual(audited["verdict"], "clean")
        self.assertFalse(audited["published"])


class TestGalleryDeliveryAuditWatch(unittest.TestCase):
    """Delivery audit watch successor: receipt-only diff
    over successive delivery audits under sealed
    thresholds."""

    def _gallery(self, **kw):
        kwargs = dict(action="gallery", scene=BALL_SCENE,
                      frame_count=6, stride=20, fps=6,
                      pixel_width=96, pixel_height=72,
                      thumbnail_width=48, thumbnail_height=36,
                      gallery_formats=["gif", "avi"],
                      publish_title="drop gallery")
        kwargs.update(kw)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        return out

    def _deliver(self, watched, **kw):
        kwargs = dict(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _setup(self):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        self.assertTrue(watched["ok"], watched)
        return gallery, watched

    def _audit_receipt(self, receipts):
        out = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=receipts)
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_receipt"]

    def _acked_audit(self, watched, now=1000):
        acked = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=now)
        self.assertEqual(acked["status"], "acked")
        return acked, self._audit_receipt(
            [acked["delivery_receipt"]])

    def _watch_audit(self, **kw):
        return world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch", **kw)

    def _verify(self, receipt, **kw):
        return world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_verify",
            delivery_audit_watch_receipt=receipt, **kw)

    def test_baseline_no_change_verify_chain(self):
        _gallery, watched = self._setup()
        acked, audit = self._acked_audit(watched)
        self.assertEqual(audit["verdict"], "clean")
        out = self._watch_audit(
            delivery_audit_receipt=audit,
            delivery_audit_watch_label="nightly")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["primary_event"], "baseline")
        self.assertFalse(out["alert"])
        self.assertTrue(out["valid"])
        self.assertEqual(out["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            out["snapshot"]["dead_letter_count"], 0)
        self.assertEqual(
            out["delivery_audit_watch_receipt"]["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch/1")
        self.assertFalse(out["live"])
        self.assertFalse(out["published"])
        self.assertNotIn("ops-room", json.dumps(out))
        # Verify re-derives; re-watch with previous+current
        # inputs reproduces the hash.
        verified = self._verify(
            out["delivery_audit_watch_receipt"])
        self.assertTrue(verified["valid"], verified)
        verified = self._verify(
            out["delivery_audit_watch_receipt"],
            delivery_audit_receipt=audit)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(
            verified["rewatch_hash"],
            out["delivery_audit_watch_hash"])
        # Same audit again, chained on the watch receipt:
        # no_change, spec unchanged.
        again = self._watch_audit(
            previous_delivery_audit_receipt=
            out["delivery_audit_watch_receipt"],
            delivery_receipts=[acked["delivery_receipt"]],
            delivery_audit_watch_label="nightly")
        self.assertEqual(again["event_names"], ["no_change"])
        self.assertFalse(again["spec_changed"])
        self.assertFalse(again["alert"])
        # Fresh-receipts re-audit path equals receipt path.
        fresh = self._watch_audit(
            delivery_receipts=[acked["delivery_receipt"]],
            delivery_audit_watch_label="nightly")
        self.assertEqual(
            fresh["delivery_audit_watch_hash"],
            out["delivery_audit_watch_hash"])

    def test_new_resolved_recovered_and_gating(self):
        _gallery, watched = self._setup()
        acked, clean = self._acked_audit(watched)
        forged = json.loads(json.dumps(
            acked["delivery_receipt"]))
        forged["status"] = "planned"
        bad = self._audit_receipt([forged])
        self.assertEqual(bad["verdict"], "failed")
        out = self._watch_audit(
            previous_delivery_audit_receipt=clean,
            delivery_audit_receipt=bad)
        self.assertIn("new_finding", out["event_names"])
        self.assertTrue(out["alert"])
        codes = [row["code"] for row in out["new_findings"]]
        self.assertIn("delivery_hash_mismatch", codes)
        for row in out["new_findings"]:
            self.assertIn(
                row["code"],
                kernel.DELIVERY_AUDIT_FINDING_SEVERITY)
        # Gated to critical only: the high findings are
        # below severity, named, and the poll is no_change
        # apart from dead-letter/ack movement thresholds
        # set out of reach.
        gated = self._watch_audit(
            previous_delivery_audit_receipt=clean,
            delivery_audit_receipt=bad,
            delivery_audit_watch_finding_severities=
            ["critical"],
            delivery_audit_watch_dead_letter_growth=50,
            delivery_audit_watch_ack_rate_drop=1.0)
        self.assertEqual(gated["event_names"], ["no_change"])
        below = gated["events"][0]["below_severity_new"]
        self.assertTrue(below)
        # Back to clean: resolved + recovered.
        back = self._watch_audit(
            previous_delivery_audit_receipt=
            out["delivery_audit_watch_receipt"],
            delivery_audit_receipt=clean)
        self.assertIn("finding_resolved",
                      back["event_names"])
        self.assertIn("recovered", back["event_names"])
        self.assertTrue(back["valid"])
        verified = self._verify(
            back["delivery_audit_watch_receipt"],
            previous_delivery_audit_receipt=
            out["delivery_audit_watch_receipt"],
            delivery_audit_receipt=clean)
        self.assertTrue(verified["valid"], verified)

    def test_dead_letter_ack_rate_sealed_thresholds(self):
        _gallery, watched = self._setup()
        _acked, clean = self._acked_audit(watched)
        dead = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "fail", "retryable": True},
            delivery_now=2000,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall",
                           "max_attempts": 2})
        self.assertEqual(dead["status"], "dead_letter")
        dead_audit = self._audit_receipt(
            [dead["delivery_receipt"]])
        out = self._watch_audit(
            previous_delivery_audit_receipt=clean,
            delivery_audit_receipt=dead_audit)
        self.assertIn("dead_letter_growth",
                      out["event_names"])
        self.assertIn("ack_rate_drop", out["event_names"])
        self.assertEqual(out["primary_event"],
                         "dead_letter_growth")
        self.assertEqual(out["severity"], "high")
        ack_event = next(
            row for row in out["events"]
            if row["event"] == "ack_rate_drop")
        self.assertEqual(ack_event["was"], 1.0)
        self.assertEqual(ack_event["now"], 0.0)
        self.assertIn("drop", ack_event["triggers"])
        # Sealed thresholds out of reach: quiet poll, and
        # changing the label names spec_changed on chain.
        quiet = self._watch_audit(
            previous_delivery_audit_receipt=
            out["delivery_audit_watch_receipt"],
            delivery_audit_receipt=dead_audit,
            delivery_audit_watch_label="tuned",
            delivery_audit_watch_dead_letter_growth=50,
            delivery_audit_watch_ack_rate_drop=1.0)
        self.assertTrue(quiet["spec_changed"])
        # Ack-rate floor trigger alone.
        mixed_prev = self._audit_receipt(
            [_acked["delivery_receipt"],
             dead["delivery_receipt"]])
        self.assertEqual(
            kernel._delivery_audit_watch_snapshot(
                mixed_prev)["ack_rate"], 0.5)
        floored = self._watch_audit(
            previous_delivery_audit_receipt=mixed_prev,
            delivery_audit_receipt=dead_audit,
            delivery_audit_watch_ack_rate_floor=0.5,
            delivery_audit_watch_ack_rate_drop=1.0,
            delivery_audit_watch_dead_letter_growth=50)
        ack_event = next(
            row for row in floored["events"]
            if row["event"] == "ack_rate_drop")
        self.assertEqual(ack_event["triggers"], ["floor"])
        # Spec seal: tampered threshold breaks verify.
        receipt = json.loads(json.dumps(
            out["delivery_audit_watch_receipt"]))
        receipt["spec"]["ack_rate_drop"] = 0.99
        core = {k: v for k, v in receipt.items()
                if k != "delivery_audit_watch_hash"}
        receipt["delivery_audit_watch_hash"] = \
            kernel._hash(core)
        verified = self._verify(receipt)
        self.assertFalse(verified["valid"])
        self.assertIn("spec_seal_mismatch",
                      verified["findings"])
        # Tampered events do not re-derive.
        receipt = json.loads(json.dumps(
            out["delivery_audit_watch_receipt"]))
        receipt["event_names"] = ["no_change"]
        core = {k: v for k, v in receipt.items()
                if k != "delivery_audit_watch_hash"}
        receipt["delivery_audit_watch_hash"] = \
            kernel._hash(core)
        verified = self._verify(receipt)
        self.assertFalse(verified["valid"])
        self.assertIn("event_names_mismatch",
                      verified["findings"])

    def test_fixture_rung_down_recovered_previous(self):
        _gallery, watched = self._setup()
        fixture = self._deliver(
            watched, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "fixture-sink",
                           "fixture": True})
        forged = json.loads(json.dumps(
            fixture["delivery_receipt"]))
        forged["live"] = True
        core = {k: v for k, v in forged.items()
                if k != "delivery_hash"}
        forged["delivery_hash"] = kernel._hash(core)
        bad = self._audit_receipt([forged])
        self.assertEqual(bad["verdict"], "critical")
        out = self._watch_audit(
            delivery_audit_receipt=bad)
        self.assertEqual(out["primary_event"],
                         "fixture_as_live")
        self.assertEqual(out["severity"], "critical")
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        self.assertFalse(out["live"])
        # No current audit: rung_down carrying the last
        # comparable snapshot, never clean.
        rung = self._watch_audit(
            previous_delivery_audit_receipt=
            out["delivery_audit_watch_receipt"])
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertEqual(rung["status"], "rung_down")
        self.assertFalse(rung["valid"])
        self.assertEqual(
            rung["snapshot"]["delivery_audit_hash"],
            bad["delivery_audit_hash"])
        verified = self._verify(
            rung["delivery_audit_watch_receipt"])
        self.assertTrue(verified["valid"], verified)
        # Hash-inconsistent current audit: rung_down, the
        # comparison is not claimed.
        tampered = json.loads(json.dumps(bad))
        tampered["verdict"] = "clean"
        rung2 = self._watch_audit(
            previous_delivery_audit_receipt=bad,
            delivery_audit_receipt=tampered)
        self.assertEqual(rung2["event_names"], ["rung_down"])
        self.assertEqual(
            rung2["events"][0]["reason"],
            "current_audit_hash_inconsistent")
        self.assertFalse(
            rung2["events"][0]["comparison_claimed"])
        # Clean after rung_down with no carried baseline:
        # recovered.
        empty_rung = self._watch_audit()
        self.assertEqual(empty_rung["event_names"],
                         ["rung_down"])
        _acked, clean = self._acked_audit(watched)
        back = self._watch_audit(
            previous_delivery_audit_receipt=
            empty_rung["delivery_audit_watch_receipt"],
            delivery_audit_receipt=clean)
        self.assertEqual(back["event_names"], ["recovered"])
        # Tampered previous refuses named, never diffs.
        tampered_prev = json.loads(json.dumps(clean))
        tampered_prev["verdict"] = "critical"
        refused = self._watch_audit(
            previous_delivery_audit_receipt=tampered_prev,
            delivery_audit_receipt=clean)
        self.assertFalse(refused["ok"])
        self.assertIn("unverified", refused["error"])
        # Empty verify is rung_down, never valid.
        verified = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_verify")
        self.assertEqual(verified["status"], "rung_down")
        self.assertFalse(verified["valid"])

    def test_secret_threshold_refusals_inapplicable(self):
        _gallery, watched = self._setup()
        _acked, clean = self._acked_audit(watched)
        secret = "token=supersecretvalue"
        refused = self._watch_audit(
            delivery_audit_receipt=clean,
            delivery_audit_watch_label=secret)
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue",
                         refused["error"])
        self.assertIn("never echoed", refused["error"])
        for kw in (
                dict(delivery_audit_watch_ack_rate_floor=
                     True),
                dict(delivery_audit_watch_ack_rate_floor=
                     1.5),
                dict(delivery_audit_watch_ack_rate_drop=-0.1),
                dict(delivery_audit_watch_dead_letter_growth=0),
                dict(delivery_audit_watch_dead_letter_growth=51),
                dict(delivery_audit_watch_dead_letter_growth=True),
                dict(delivery_audit_watch_finding_severities=
                     ["high", "high"]),
                dict(delivery_audit_watch_finding_severities=
                     ["urgent"]),
                dict(delivery_audit_watch_label="x" * 81)):
            refused = self._watch_audit(
                delivery_audit_receipt=clean, **kw)
            self.assertFalse(refused["ok"], kw)
        # Current receipt + fresh receipts conflict named.
        refused = self._watch_audit(
            delivery_audit_receipt=clean,
            delivery_receipts=[])
        self.assertFalse(refused["ok"])
        self.assertIn("not both", refused["error"])
        # Inapplicable params refused named.
        for kw in (
                dict(action="render", preset="bouncing",
                     delivery_audit_watch_ack_rate_drop=0.5),
                dict(action="gallery_audit_watch_delivery_"
                            "audit_watch",
                     delivery_audit_watch_receipt={}),
                dict(action="gallery_audit_watch_delivery_"
                            "audit",
                     delivery_receipts=[],
                     previous_delivery_audit_receipt={})):
            refused = world_render(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused, never",
                          refused["error"])
        # Verify thresholds without rerun inputs refuse.
        out = self._watch_audit(
            delivery_audit_receipt=clean)
        refused = self._verify(
            out["delivery_audit_watch_receipt"],
            delivery_audit_watch_ack_rate_drop=0.5)
        self.assertFalse(refused["ok"])
        self.assertIn("rerun", refused["error"])

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("watch gallery delivery audit")[
                "action"],
            "gallery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask("watch delivery audit receipts")[
                "action"],
            "gallery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit")[
                "action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "verify")
        # Existing phrases keep their actions.
        self.assertEqual(
            parse_ask("audit gallery delivery receipts")[
                "action"],
            "gallery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask("watch publish packet audit")[
                "action"], "gallery_audit_watch")
        self.assertEqual(
            parse_ask("deliver gallery audit watch")[
                "action"], "gallery_audit_watch_deliver")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit_watch",
                "gallery_audit_watch_delivery_audit_watch_"
                "verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_events"],
            list(kernel.DELIVERY_AUDIT_WATCH_EVENTS))
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "previous_delivery_audit_receipt=params.get(",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        _gallery, watched = self._setup()
        _acked, clean = self._acked_audit(watched)
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch",
                    "delivery_audit_receipt": clean,
                    "delivery_audit_watch_ack_rate_floor":
                        0.5,
                    "delivery_audit_watch_dead_letter_"
                    "growth": 2}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_verify",
                    "delivery_audit_watch_receipt":
                        out["delivery_audit_watch_receipt"],
                    "delivery_audit_receipt": clean}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET watch/verify pure-read rung_down; payloads
        # and thresholds on GET refused POST-only.
        for action in (
                "gallery_audit_watch_delivery_audit_watch",
                "gallery_audit_watch_delivery_audit_watch_"
                "verify"):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["published"])
        for query in (
                {"action":
                 "gallery_audit_watch_delivery_audit_watch",
                 "previous_delivery_audit_receipt": "{}"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_verify",
                 "delivery_audit_watch_receipt": "{}"},
                {"action":
                 "gallery_audit_watch_delivery_audit_watch",
                 "delivery_audit_watch_ack_rate_drop":
                 "0.5"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        # Boolean rate over POST refuses strict.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch",
                    "delivery_audit_receipt": clean,
                    "delivery_audit_watch_ack_rate_drop":
                        True}))
        self.assertEqual(caught.exception.status, 400)
        # Register parity: MEM_READ, params, graph output,
        # tool function watches from JSON strings.
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (
                "gallery_audit_watch_delivery_audit_watch",
                "gallery_audit_watch_delivery_audit_watch_"
                "verify"):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        for param in ("previous_delivery_audit_receipt",
                      "delivery_audit_watch_receipt",
                      "delivery_audit_watch_ack_rate_drop"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=json.dumps(clean),
            delivery_audit_watch_ack_rate_floor=0.5)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Audit-watch delivery successor: deliver the
    hash-verified delivery-audit-watch receipt through an
    injected sender only."""

    def _gallery(self, **kw):
        kwargs = dict(action="gallery", scene=BALL_SCENE,
                      frame_count=6, stride=20, fps=6,
                      pixel_width=96, pixel_height=72,
                      thumbnail_width=48, thumbnail_height=36,
                      gallery_formats=["gif", "avi"],
                      publish_title="drop gallery")
        kwargs.update(kw)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        return out

    def _watch_receipt(self, fixture_live=False):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        self.assertTrue(watched["ok"], watched)
        spec = {"channel": "chat", "target_ref": "ops-room",
                "label": "gallery watch"}
        if fixture_live:
            spec["fixture"] = True
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        self.assertEqual(acked["status"], "acked")
        receipt = acked["delivery_receipt"]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[receipt])
        self.assertTrue(audit["ok"], audit)
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_receipt"]

    def _deliver(self, watch, **kw):
        kwargs = dict(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=watch,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        return world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_verify",
            delivery_audit_watch_delivery_receipt=receipt,
            **kw)

    def test_planned_acked_verify_cross_bound(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=2000)
        self.assertTrue(planned["ok"], planned)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["reason"], "not_authorized")
        self.assertEqual(
            planned["classification"]["events"], ["baseline"])
        self.assertEqual(
            planned["classification"]["severity"], "low")
        self.assertNotIn(
            "oncall-primary", json.dumps(planned))
        receipt = planned[
            "delivery_audit_watch_delivery_receipt"]
        self.assertEqual(
            receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery/1")
        self.assertFalse(receipt["live"])
        self.assertFalse(receipt["deployed"])
        self.assertFalse(receipt["published"])
        verified = self._verify(receipt)
        self.assertTrue(verified["valid"], verified)
        verified = self._verify(
            receipt, delivery_audit_watch_receipt=watch)
        self.assertTrue(verified["valid"], verified)
        # Authorized + injected sender: acked, envelope
        # carries the raw target only to the sender.
        seen = []

        def sender(env):
            seen.append(env)
            return {"status": "ack", "ack_ref": "msg-1"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=2000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "oncall-primary")
        self.assertEqual(seen[0]["primary_event"],
                         "baseline")
        self.assertTrue(seen[0]["ack_is_not_fixed"])
        self.assertFalse(seen[0]["deployed"])
        self.assertNotIn("oncall-primary", json.dumps(acked))
        self.assertNotIn("msg-1", json.dumps(acked))
        verified = self._verify(
            acked["delivery_audit_watch_delivery_receipt"],
            delivery_audit_watch_receipt=watch)
        self.assertTrue(verified["valid"], verified)
        # Wrapped + JSON-text forms ride the same seam.
        wrapped = self._deliver(
            {"delivery_audit_watch_receipt": watch},
            delivery_now=2000)
        self.assertEqual(wrapped["status"], "planned")
        as_text = self._deliver(json.dumps(watch),
                                delivery_now=2000)
        self.assertEqual(as_text["status"], "planned")

    def test_tampered_watch_rung_down_prior_carried(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        prior = acked["delivery_audit_watch_delivery_receipt"]
        tampered = json.loads(json.dumps(watch))
        tampered["primary_event"] = "no_change"
        calls = []
        out = self._deliver(
            tampered, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env),
            prior_delivery=prior, delivery_now=3000)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        receipt = out["delivery_audit_watch_delivery_receipt"]
        self.assertEqual(
            receipt["carried_prior_delivery_hash"],
            prior["delivery_audit_watch_delivery_hash"])
        self.assertIsNone(receipt["classification"])
        self.assertTrue(self._verify(receipt)["valid"])
        # Missing watch receipt is rung_down, never clean.
        missing = self._deliver(None)
        self.assertEqual(missing["status"], "rung_down")
        # Missing delivery receipt verify is rung_down.
        verified = self._verify(None)
        self.assertEqual(verified["status"], "rung_down")
        self.assertFalse(verified["valid"])
        self.assertFalse(verified["published"])
        # Tampered prior refuses named, never dedupes.
        bad_prior = json.loads(json.dumps(prior))
        bad_prior["status"] = "planned"
        refused = self._deliver(watch,
                                prior_delivery=bad_prior)
        self.assertFalse(refused["ok"])
        self.assertIn("prior_delivery", refused["error"])

    def test_strict_authorize_spec_and_secret_refusal(self):
        watch = self._watch_receipt()
        for authorize in ("yes", 1, []):
            out = self._deliver(
                watch, delivery_authorize=authorize)
            self.assertFalse(out["ok"])
            self.assertIn("strict boolean", out["error"])
        out = self._deliver(
            watch, delivery_spec={
                "channel": "sms", "target_ref": "x"})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        for spec in (
                {"channel": "log", "target_ref": "x",
                 "max_attempts": 6},
                {"channel": "log", "target_ref": "x",
                 "max_attempts": True},
                {"channel": "log", "target_ref": "x",
                 "cooldown_seconds": 86_401},
                {"channel": "log", "target_ref": "x",
                 "min_severity": "urgent"},
                {"channel": "log", "target_ref": "x",
                 "fixture": "yes"},
                {"channel": "log", "target_ref": "x",
                 "surprise": 1},
                {"targets": [
                    {"channel": "log",
                     "target_ref": "x"}] * 9}):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"], spec)
        # Secret/path input refuses with no echo.
        for spec, needle in (
                ({"channel": "webhook",
                  "target_ref": "token=hunter2secret"},
                 "hunter2secret"),
                ({"channel": "log", "target_ref": "x",
                  "label": "/etc/passwd"}, "/etc/passwd")):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"])
            self.assertNotIn(needle, json.dumps(out))
        poisoned = json.loads(json.dumps(watch))
        poisoned["api_key"] = "hunter2secret"
        out = self._deliver(poisoned)
        self.assertFalse(out["ok"])
        self.assertNotIn("hunter2secret", json.dumps(out))
        # Non-callable sender refuses named.
        out = self._deliver(watch, delivery_sender="send!")
        self.assertFalse(out["ok"])
        self.assertIn("no built-in send", out["error"])

    def test_severity_gate_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        gated = self._deliver(
            watch, delivery_spec={
                "channel": "log", "target_ref": "audit-log",
                "min_severity": "high"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"})
        self.assertEqual(gated["status"], "suppressed")
        self.assertEqual(gated["reason"],
                         "below_min_severity")
        self.assertTrue(self._verify(
            gated["delivery_audit_watch_delivery_receipt"]
        )["valid"])
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        prior = acked["delivery_audit_watch_delivery_receipt"]
        calls = []
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env),
            prior_delivery=prior, delivery_now=2100)
        self.assertEqual(suppressed["status"], "suppressed")
        self.assertEqual(suppressed["reason"],
                         "dedupe_cooldown")
        self.assertEqual(calls, [])
        # Cooldown expiry (default 3600s) delivers again;
        # spec change is named.
        again = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=prior, delivery_now=6000)
        self.assertEqual(again["status"], "acked")
        self.assertFalse(again["spec_changed"])
        changed = self._deliver(
            watch, delivery_spec={
                "channel": "email",
                "target_ref": "ops@example.invalid",
                "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=prior, delivery_now=6000)
        self.assertEqual(changed["status"], "acked")
        self.assertTrue(changed["spec_changed"])
        # Standing fixture_as_live forged claim alarms
        # every poll: dedupe-exempt even inside cooldown.
        forged_watch = self._watch_receipt(
            fixture_live=True)
        self.assertIn("fixture_as_live",
                      forged_watch["event_names"])
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        self.assertEqual(first["status"], "acked")
        self.assertTrue(
            first["classification"]["forged_claim"])
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[
                "delivery_audit_watch_delivery_receipt"],
            delivery_now=2010)
        self.assertEqual(second["status"], "acked")
        receipt = second[
            "delivery_audit_watch_delivery_receipt"]
        self.assertTrue(receipt["forged_dedupe_exempt"])
        self.assertTrue(self._verify(
            receipt,
            delivery_audit_watch_receipt=forged_watch
        )["valid"])

    def test_retry_partial_dead_letter_fixture_no_sender(self):
        watch = self._watch_receipt()
        # Authorized but no sender: rung_down named (the
        # tool/endpoint surface plans only).
        out = self._deliver(watch, delivery_authorize=True)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"], "no_sender_injected")
        # Nack (retryable) then ack inside bounded retry.
        replies = iter([
            {"status": "nack", "retryable": True},
            {"status": "ack"}])
        out = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: next(replies))
        self.assertEqual(out["status"], "acked")
        self.assertEqual(len(out["attempts"]), 2)
        self.assertEqual(
            out["attempts"][1]["prev_attempt_hash"],
            out["attempts"][0]["attempt_hash"])
        # Multi-target partial: one ack, one dead-letter.
        def sender(env):
            if env["channel"] == "chat":
                return {"status": "ack"}
            return {"status": "nack", "retryable": False}

        out = self._deliver(
            watch, delivery_spec={
                "targets": [
                    {"channel": "chat",
                     "target_ref": "ops-room"},
                    {"channel": "pager",
                     "target_ref": "oncall-primary"}],
                "min_severity": "info"},
            delivery_authorize=True, delivery_sender=sender)
        self.assertEqual(out["status"], "partial")
        receipt = out["delivery_audit_watch_delivery_receipt"]
        self.assertEqual(
            [row["status"]
             for row in receipt["target_statuses"]],
            ["acked", "dead_letter"])
        self.assertTrue(self._verify(receipt)["valid"])
        # Retry exhaustion and sender exception both
        # dead-letter named, never rounded up.
        out = self._deliver(
            watch, delivery_spec={
                "channel": "log", "target_ref": "audit-log",
                "min_severity": "info", "max_attempts": 2},
            delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "fail", "retryable": True})
        self.assertEqual(out["status"], "dead_letter")
        self.assertEqual(len(out["attempts"]), 2)

        def boom(env):
            raise RuntimeError("sender down")

        out = self._deliver(
            watch, delivery_spec={
                "channel": "log", "target_ref": "audit-log",
                "min_severity": "info", "max_attempts": 1},
            delivery_authorize=True, delivery_sender=boom)
        self.assertEqual(out["status"], "dead_letter")
        # Fixture sender ack is never live.
        out = self._deliver(
            watch, delivery_spec={
                "channel": "log", "target_ref": "audit-log",
                "min_severity": "info", "fixture": True},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"})
        self.assertEqual(out["status"], "acked")
        self.assertEqual(out["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        self.assertTrue(self._verify(
            out["delivery_audit_watch_delivery_receipt"]
        )["valid"])

    def test_verify_rederives_and_refuses_forgery(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = acked[
            "delivery_audit_watch_delivery_receipt"]

        def rehash(row):
            core = {k: v for k, v in row.items()
                    if k != "delivery_audit_watch_"
                            "delivery_hash"}
            row["delivery_audit_watch_delivery_hash"] = \
                _hash(core)
            return row

        tampered = json.loads(json.dumps(receipt))
        tampered["status"] = "planned"
        verified = self._verify(tampered)
        self.assertFalse(verified["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_hash_mismatch",
            verified["findings"])
        # Rehashed forgeries still fail re-derivation.
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(fixed=True),
                 "unknown_field_present"),
                (lambda r: r["classification"].update(
                    severity="critical"),
                 "severity_mismatch"),
                (lambda r: r.update(status="dead_letter"),
                 "status_inconsistent_with_attempts"),
                (lambda r: r["spec"].update(
                    min_severity="critical"),
                 "spec_seal_mismatch")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            forged = rehash(forged)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
        # Cross-binding a different watch receipt fails.
        other = self._watch_receipt(fixture_live=True)
        verified = self._verify(
            receipt, delivery_audit_watch_receipt=other)
        self.assertFalse(verified["valid"])
        self.assertIn("watch_hash_mismatch",
                      verified["findings"])

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "deliver")
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_verify")
        # Existing phrases keep their actions.
        self.assertEqual(
            parse_ask("deliver gallery audit watch")[
                "action"], "gallery_audit_watch_deliver")
        self.assertEqual(
            parse_ask("watch gallery delivery audit")[
                "action"],
            "gallery_audit_watch_delivery_audit_watch")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit_watch_"
                "deliver",
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery", described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_channels"],
            ["webhook", "email", "chat", "log", "pager"])
        # Inapplicable params refuse named.
        watch = self._watch_receipt()
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_watch_delivery_receipt={})
        self.assertFalse(out["ok"])
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_verify",
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log"})
        self.assertFalse(out["ok"])
        # Plain words plan only (no sender injected).
        out = world_render(
            action="ask",
            text="deliver gallery delivery audit watch",
            delivery_audit_watch_receipt=watch,
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "min_severity": "info"})
        self.assertEqual(out["status"], "planned")
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_receipt=",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        # POST deliver plans only; POST verify re-derives.
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_deliver",
                    "delivery_audit_watch_receipt": watch,
                    "delivery_spec": {
                        "channel": "log",
                        "target_ref": "audit-log",
                        "min_severity": "info"},
                    "delivery_authorize": True}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "no_sender_injected")
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_verify",
                    "delivery_audit_watch_delivery_"
                    "receipt": out[
                        "delivery_audit_watch_delivery_"
                        "receipt"],
                    "delivery_audit_watch_receipt": watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET verify pure-read rung_down; GET deliver and
        # payloads on GET refused POST-only.
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_verify"}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in (
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_deliver"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_verify",
                 "delivery_audit_watch_delivery_"
                 "receipt": "{}"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_deliver",
                 "delivery_audit_watch_receipt": "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        # Truthy authorize over POST refuses strict.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_deliver",
                    "delivery_audit_watch_receipt": watch,
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        # Register parity: MEM_READ, params, graph output,
        # tool function plans from JSON strings.
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (
                "gallery_audit_watch_delivery_audit_watch_"
                "deliver",
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_verify"):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn(
            "delivery_audit_watch_delivery_receipt",
            captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=json.dumps(watch),
            delivery_spec=json.dumps({
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info"}),
            delivery_authorize=True)
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["published"])




class TestGalleryDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Audit-watch delivery audit successor: read-only
    re-derivation over caller-owned audit-watch delivery
    receipts (PR202)."""

    def _gallery(self, **kw):
        kwargs = dict(action="gallery", scene=BALL_SCENE,
                      frame_count=6, stride=20, fps=6,
                      pixel_width=96, pixel_height=72,
                      thumbnail_width=48, thumbnail_height=36,
                      gallery_formats=["gif", "avi"],
                      publish_title="drop gallery")
        kwargs.update(kw)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        return out

    def _watch_receipt(self, fixture_live=False):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        self.assertTrue(watched["ok"], watched)
        spec = {"channel": "chat", "target_ref": "ops-room",
                "label": "gallery watch"}
        if fixture_live:
            spec["fixture"] = True
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        self.assertEqual(acked["status"], "acked")
        receipt = acked["delivery_receipt"]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[receipt])
        self.assertTrue(audit["ok"], audit)
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_receipt"]

    def _deliver(self, watch, **kw):
        kwargs = dict(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=watch,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _audit(self, receipts, **kw):
        return world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=receipts,
            **kw)

    def _verify(self, receipt, **kw):
        return world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_verify",
            delivery_audit_watch_delivery_audit_receipt=
            receipt, **kw)

    @staticmethod
    def _codes(out):
        return [row["code"] for row in out["findings"]]

    @staticmethod
    def _rehash(receipt):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != "delivery_audit_watch_delivery_"
                        "hash"}
        receipt["delivery_audit_watch_delivery_hash"] = \
            kernel._hash(core)
        return receipt

    def test_clean_acked_partial_dead_letter_verify(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "ack", "ack_ref": "msg-1"},
            delivery_now=2000)
        self.assertEqual(acked["status"], "acked")
        receipt = acked[
            "delivery_audit_watch_delivery_receipt"]
        out = self._audit(
            [receipt], delivery_audit_watch_receipt=watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertTrue(out["valid"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["attempts_checked"], 1)
        self.assertEqual(
            len(out["expected_envelopes"][0]
                ["envelope_hashes"]), 1)
        self.assertNotIn("oncall-primary", json.dumps(out))
        self.assertNotIn("msg-1", json.dumps(out))
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        audit_receipt = out[
            "delivery_audit_watch_delivery_audit_receipt"]
        self.assertEqual(
            audit_receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit/1")
        verified = self._verify(
            audit_receipt,
            delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_receipt=watch)
        self.assertTrue(verified["valid"], verified)
        # Wrapped + JSON-text forms audit the same.
        wrapped = self._audit(acked)
        self.assertEqual(wrapped["verdict"], "clean")
        as_text = self._audit(json.dumps([receipt]))
        self.assertEqual(as_text["verdict"], "clean")
        # Partial + dead-letter completeness re-derives.
        def mixed(env):
            if env["channel"] == "chat":
                return {"status": "ack"}
            return {"status": "nack", "retryable": False}

        partial = self._deliver(
            watch, delivery_spec={
                "targets": [
                    {"channel": "chat",
                     "target_ref": "ops-room"},
                    {"channel": "pager",
                     "target_ref": "oncall-primary"}],
                "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=mixed, delivery_now=3000)
        self.assertEqual(partial["status"], "partial")
        out = self._audit(
            [partial["delivery_audit_watch_delivery_"
                     "receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        dead = self._deliver(
            watch, delivery_spec={
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info", "max_attempts": 2},
            delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "fail", "retryable": True},
            delivery_now=4000)
        self.assertEqual(dead["status"], "dead_letter")
        out = self._audit(
            [dead["delivery_audit_watch_delivery_"
                  "receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        self.assertEqual(out["attempts_checked"], 2)
        # Planned / rung_down / suppressed audit clean,
        # and a suppressed repeat binds its prior.
        planned = self._deliver(watch, delivery_now=5000)
        self.assertEqual(planned["status"], "planned")
        out = self._audit(
            [planned["delivery_audit_watch_delivery_"
                     "receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        rung = self._deliver(
            watch, delivery_authorize=True,
            delivery_now=6000)
        self.assertEqual(rung["status"], "rung_down")
        out = self._audit(
            [rung["delivery_audit_watch_delivery_"
                  "receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=receipt, delivery_now=2100)
        self.assertEqual(suppressed["status"],
                         "suppressed")
        out = self._audit(
            [receipt,
             suppressed["delivery_audit_watch_delivery_"
                        "receipt"]],
            delivery_audit_watch_receipt=watch)
        self.assertEqual(out["verdict"], "clean", out)
        # Empty audit / verify: rung_down, never clean.
        out = self._audit([])
        self.assertEqual(out["verdict"], "rung_down")
        self.assertFalse(out["valid"])
        self.assertFalse(out["published"])
        verified = self._verify(None)
        self.assertEqual(verified["status"], "rung_down")
        self.assertFalse(verified["valid"])

    def test_hash_chain_envelope_tamper_findings(self):
        watch = self._watch_receipt()
        calls = []

        def flaky(env):
            calls.append(env)
            if len(calls) < 3:
                return {"status": "nack",
                        "retryable": True}
            return {"status": "ack"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=2000)
        self.assertEqual(len(acked["attempts"]), 3)
        receipt = acked[
            "delivery_audit_watch_delivery_receipt"]
        out = self._audit([receipt])
        self.assertEqual(out["verdict"], "clean", out)
        # Tampered attempt outcome without rehash: chain
        # + delivery hash breaks named.
        forged = json.loads(json.dumps(receipt))
        forged["attempts"][0]["outcome"] = "acked"
        out = self._audit([forged])
        self.assertIn("attempt_hash_mismatch",
                      self._codes(out))
        self.assertIn("delivery_hash_mismatch",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        # Rehashed truncation: acked claimed over a final
        # retryable nack fails completeness re-derivation.
        forged = json.loads(json.dumps(receipt))
        forged["attempts"] = forged["attempts"][:1]
        forged["attempt_chain_hash"] = \
            forged["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehash(forged)])
        self.assertIn("status_inconsistent",
                      self._codes(out))
        self.assertIn("target_status_inconsistent",
                      self._codes(out))
        self.assertIn("retry_missing", self._codes(out))
        self.assertIn("dead_letter_without_exhaustion",
                      self._codes(out))
        # Rehashed envelope drift: attempt channel no
        # longer matches the sealed spec envelope.
        forged = json.loads(json.dumps(receipt))
        row = forged["attempts"][0]
        row["channel"] = "email"
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        row["attempt_hash"] = kernel._hash(row_core)
        out = self._audit([self._rehash(forged)])
        self.assertIn("envelope_mismatch",
                      self._codes(out))
        # Spec seal + dedupe key re-derivation.
        forged = json.loads(json.dumps(receipt))
        forged["spec"]["min_severity"] = "critical"
        out = self._audit([self._rehash(forged)])
        self.assertIn("spec_seal_mismatch",
                      self._codes(out))
        forged = json.loads(json.dumps(receipt))
        forged["dedupe_key"] = "0" * 64
        out = self._audit([self._rehash(forged)])
        self.assertIn("dedupe_key_mismatch",
                      self._codes(out))
        # Classification drift: primary/severity lies.
        forged = json.loads(json.dumps(receipt))
        forged["classification"]["severity"] = "critical"
        out = self._audit([self._rehash(forged)])
        self.assertIn("severity_mismatch",
                      self._codes(out))
        forged = json.loads(json.dumps(receipt))
        forged["classification"]["events"] = ["bogus"]
        out = self._audit([self._rehash(forged)])
        self.assertIn("event_outside_vocabulary",
                      self._codes(out))

    def test_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = acked[
            "delivery_audit_watch_delivery_receipt"]
        # Same dedupe_key delivered again inside cooldown
        # (no prior binding): violation named.
        repeat = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2010)
        out = self._audit(
            [receipt,
             repeat["delivery_audit_watch_delivery_"
                    "receipt"]])
        self.assertIn("dedupe_cooldown_violation",
                      self._codes(out))
        self.assertIn("prior_chain_break",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        # Standing fixture_as_live forged claim alarms
        # every poll: repeat inside cooldown audits clean.
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[
                "delivery_audit_watch_delivery_receipt"],
            delivery_now=2010)
        self.assertEqual(second["status"], "acked")
        out = self._audit(
            [first["delivery_audit_watch_delivery_"
                   "receipt"],
             second["delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=forged_watch)
        self.assertEqual(out["verdict"], "clean", out)
        # Suppressing the forged claim is critical.
        forged = json.loads(json.dumps(
            second["delivery_audit_watch_delivery_"
                   "receipt"]))
        forged["status"] = "suppressed"
        forged["reason"] = "dedupe_cooldown"
        forged["attempts"] = []
        forged.pop("attempt_chain_hash", None)
        forged.pop("target_statuses", None)
        out = self._audit([self._rehash(forged)])
        self.assertIn("forged_claim_suppressed",
                      self._codes(out))
        self.assertEqual(out["verdict"], "critical")

    def test_fixture_live_ack_fixed_deployed_critical(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, delivery_spec={
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info", "fixture": True},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        self.assertEqual(fixture["status"], "acked")
        receipt = fixture[
            "delivery_audit_watch_delivery_receipt"]
        out = self._audit([receipt])
        self.assertEqual(out["verdict"], "clean", out)
        for mutate, code in (
                (lambda r: r.update(live=True),
                 "fixture_as_live"),
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(
                    publish_status="published"),
                 "publish_status_claim_forged"),
                (lambda r: r.update(fixed=True),
                 "ack_as_fixed_claim"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            out = self._audit([self._rehash(forged)])
            self.assertIn(code, self._codes(out), code)
            self.assertEqual(out["verdict"], "critical")
            severities = {row["code"]: row["severity"]
                          for row in out["findings"]}
            self.assertEqual(severities[code],
                             "critical")
        # Closed vocabulary: every finding code pinned.
        for code in self._codes(out):
            self.assertIn(
                code,
                kernel.DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY)

    def test_secret_path_refusal_no_echo_inapplicable(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = acked[
            "delivery_audit_watch_delivery_receipt"]
        poisoned = json.loads(json.dumps(receipt))
        poisoned["api_key"] = "hunter2secret"
        refused = self._audit([poisoned])
        self.assertFalse(refused["ok"])
        self.assertIn("never echoes", refused["error"])
        self.assertNotIn("hunter2secret",
                         json.dumps(refused))
        poisoned = json.loads(json.dumps(receipt))
        poisoned["spec"]["label"] = "/etc/passwd"
        refused = self._audit([poisoned])
        self.assertFalse(refused["ok"])
        self.assertNotIn("/etc/passwd",
                         json.dumps(refused))
        # Over-cap sequence refuses named, never truncated.
        refused = self._audit([receipt] * 51)
        self.assertFalse(refused["ok"])
        self.assertIn("50", refused["error"])
        # Tampered prior anchor refuses named.
        bad_prior = json.loads(json.dumps(receipt))
        bad_prior["status"] = "planned"
        refused = self._audit([receipt],
                              prior_delivery=bad_prior)
        self.assertFalse(refused["ok"])
        self.assertIn("prior_delivery", refused["error"])
        # Unverifiable supplied watch cross-binding.
        tampered_watch = json.loads(json.dumps(watch))
        tampered_watch["primary_event"] = "no_change"
        out = self._audit(
            [receipt],
            delivery_audit_watch_receipt=tampered_watch)
        self.assertIn("watch_receipt_unverifiable",
                      self._codes(out))
        # Inapplicable params refuse named.
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_watch_delivery_receipts=[])
        self.assertFalse(out["ok"])
        self.assertIn("refused, never", out["error"])
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_audit_receipt=
            {})
        self.assertFalse(out["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = acked[
            "delivery_audit_watch_delivery_receipt"]
        audited = self._audit(
            [receipt], delivery_audit_watch_receipt=watch)
        audit_receipt = audited[
            "delivery_audit_watch_delivery_audit_receipt"]
        self.assertTrue(self._verify(audit_receipt)
                        ["valid"])

        def rehash_audit(row):
            row = json.loads(json.dumps(row))
            core = {k: v for k, v in row.items()
                    if k != "delivery_audit_watch_"
                            "delivery_audit_hash"}
            row["delivery_audit_watch_delivery_audit_"
                "hash"] = kernel._hash(core)
            return row

        tampered = json.loads(json.dumps(audit_receipt))
        tampered["verdict"] = "critical"
        verified = self._verify(tampered)
        self.assertFalse(verified["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_audit_"
            "hash_mismatch", verified["findings"])
        # Rehashed forgeries still fail re-derivation:
        # unkeyed sha256 is consistency, not authenticity.
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(verdict="critical"),
                 "verdict_mismatch"),
                (lambda r: r.update(findings=[{
                    "code": "bogus", "severity": "low",
                    "receipt_index": 0, "detail": "x"}]),
                 "finding_outside_vocabulary")):
            forged = json.loads(json.dumps(audit_receipt))
            mutate(forged)
            verified = self._verify(rehash_audit(forged))
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
        # Re-audit with different receipts mismatches.
        other = self._deliver(watch, delivery_now=9000)
        verified = self._verify(
            audit_receipt,
            delivery_audit_watch_delivery_receipts=[
                other["delivery_audit_watch_delivery_"
                      "receipt"]],
            delivery_audit_watch_receipt=watch)
        self.assertFalse(verified["valid"])
        self.assertIn("reaudit_hash_mismatch",
                      verified["findings"])

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery receipts")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit")
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery audit receipts")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_verify")
        # Existing phrases keep their actions.
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "deliver")
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_verify")
        self.assertEqual(
            parse_ask("audit gallery delivery receipts")
            ["action"],
            "gallery_audit_watch_delivery_audit")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit",
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit", described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_"
                "receipts"], 50)
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "delivery_audit_watch_delivery_audit_"
                "finding_codes"])
        # Plain words audit only (no sender called).
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = acked[
            "delivery_audit_watch_delivery_receipt"]
        out = world_render(
            action="ask",
            text="audit gallery delivery audit watch "
                 "delivery receipts",
            delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_receipt=watch)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_receipts=",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        # POST audit + verify re-derive; delivery stays
        # POST-only plans-only on this surface.
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit",
                    "delivery_audit_watch_delivery_"
                    "receipts": [receipt],
                    "delivery_audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        audited = json.loads(payload)
        self.assertEqual(audited["verdict"], "clean")
        self.assertFalse(audited["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "verify",
                    "delivery_audit_watch_delivery_"
                    "audit_receipt": audited[
                        "delivery_audit_watch_delivery_"
                        "audit_receipt"],
                    "delivery_audit_watch_delivery_"
                    "receipts": [receipt],
                    "delivery_audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET audit/verify pure-read rung_down; GET
        # deliver and payloads on GET refused POST-only.
        for action in (
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit",
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_verify"):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["published"])
        for query in (
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_deliver"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit",
                 "delivery_audit_watch_delivery_"
                 "receipts": "[]"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_verify",
                 "delivery_audit_watch_delivery_"
                 "audit_receipt": "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        # Register parity: MEM_READ, params, graph
        # output, tool function audits from JSON strings.
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit",
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_verify"):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (
                "delivery_audit_watch_delivery_receipts",
                "delivery_audit_watch_delivery_audit_"
                "receipt"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=
            json.dumps([receipt]),
            delivery_audit_watch_receipt=
            json.dumps(watch))
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit-watch delivery audit watch successor: sealed-
    threshold diff over audit-watch delivery-audit receipts
    (PR207), receipt-only."""

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _daw_receipt(self):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_receipt"]

    def _deliver(self, watch, sender, now=2000,
                 prior=None, **spec):
        base = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        base.update(spec)
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=watch,
            delivery_spec=base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=now,
            prior_delivery=prior)
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_delivery_receipt"]

    def _audit_receipt(self, receipts, watch=None):
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=receipts,
            delivery_audit_watch_receipt=watch)
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_delivery_"
                   "audit_receipt"]

    def _clean_audit(self, watch=None):
        watch = watch or self._daw_receipt()
        receipt = self._deliver(
            watch, lambda env: {"status": "ack"})
        return self._audit_receipt([receipt], watch), receipt, watch

    def _watch(self, previous=None, current=None,
               receipts=None, **kw):
        kwargs = dict(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            **{"previous_delivery_audit_watch_"
               "delivery_audit_receipt": previous},
            delivery_audit_watch_delivery_audit_receipt=
            current,
            delivery_audit_watch_delivery_receipts=receipts)
        for short, long in (
                ("label", "label"),
                ("floor", "ack_rate_floor"),
                ("drop", "ack_rate_drop"),
                ("dead", "dead_letter_growth"),
                ("severities", "finding_severities")):
            if short in kw:
                kwargs["delivery_audit_watch_delivery_"
                       "audit_watch_" + long] = kw.pop(short)
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_verify",
            **{"delivery_audit_watch_delivery_"
               "audit_watch_receipt": receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    @staticmethod
    def _rehash(receipt, hash_key):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != hash_key}
        receipt[hash_key] = kernel._hash(core)
        return receipt

    def test_baseline_no_change_verify_chain(self):
        audit, receipt, daw = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["primary_event"], "baseline")
        self.assertFalse(out["alert"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        watch = out["delivery_audit_watch_delivery_"
                    "audit_watch_receipt"]
        self.assertEqual(
            watch["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch/1")
        self.assertEqual(
            out["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            out["snapshot"]["dead_letter_count"], 0)
        verified = self._verify(watch)
        self.assertTrue(verified["valid"], verified)
        rew = self._verify(
            watch,
            delivery_audit_watch_delivery_audit_receipt=
            audit,
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(rew["valid"], rew)
        self.assertEqual(
            rew["rewatch_hash"],
            out["delivery_audit_watch_delivery_audit_"
                "watch_hash"])
        # Chain: previous watch receipt, same current.
        chained = self._watch(previous=watch, current=audit,
                              label="nightly")
        self.assertEqual(chained["event_names"],
                         ["no_change"])
        self.assertFalse(chained["spec_changed"])
        changed = self._watch(previous=watch, current=audit,
                              label="other")
        self.assertTrue(changed["spec_changed"])
        # Previous as bare audit receipt also baselines diff.
        from_audit = self._watch(previous=audit,
                                 current=audit)
        self.assertEqual(from_audit["event_names"],
                         ["no_change"])
        # Fresh receipts re-audited path, cross-bound.
        fresh = self._watch(
            receipts=[receipt],
            delivery_audit_watch_receipt=daw)
        self.assertEqual(fresh["event_names"], ["baseline"])
        self.assertEqual(
            fresh["snapshot"]
            ["delivery_audit_watch_delivery_audit_hash"],
            audit["delivery_audit_watch_delivery_"
                  "audit_hash"])

    def test_new_resolved_recovered_and_gating(self):
        audit, receipt, daw = self._clean_audit()
        forged = json.loads(json.dumps(receipt))
        forged["deployed"] = True
        forged = self._rehash(
            forged, "delivery_audit_watch_delivery_hash")
        bad_audit = self._audit_receipt([forged])
        self.assertEqual(bad_audit["verdict"], "critical")
        out = self._watch(previous=audit, current=bad_audit)
        self.assertIn("new_finding", out["event_names"])
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        new = [row for row in out["events"]
               if row["event"] == "new_finding"][0]
        self.assertIn(
            "deployed_claim_forged",
            [row["code"] for row in new["findings"]])
        # Gated below critical: named below severity only.
        gated = self._watch(previous=audit,
                            current=bad_audit,
                            severities=["medium"])
        self.assertEqual(gated["event_names"], ["no_change"])
        self.assertTrue(
            gated["events"][0]["below_severity_new"])
        # Resolved + recovered back to clean.
        back = self._watch(
            previous=out["delivery_audit_watch_delivery_"
                         "audit_watch_receipt"],
            current=audit)
        self.assertIn("finding_resolved",
                      back["event_names"])
        self.assertIn("recovered", back["event_names"])
        self.assertTrue(back["valid"])

    def test_dead_letter_ack_rate_sealed_thresholds(self):
        daw = self._daw_receipt()
        acked = self._deliver(
            daw, lambda env: {"status": "ack"}, now=2000)
        dead = self._deliver(
            daw, lambda env: {"status": "fail",
                              "retryable": True},
            now=3000, prior=acked, channel="log",
            target_ref="audit-log", max_attempts=2)
        self.assertEqual(dead["status"], "dead_letter")
        prev = self._audit_receipt([acked])
        current = self._audit_receipt([dead])
        out = self._watch(previous=prev, current=current)
        self.assertIn("dead_letter_growth",
                      out["event_names"])
        self.assertIn("ack_rate_drop", out["event_names"])
        self.assertEqual(out["primary_event"],
                         "dead_letter_growth")
        self.assertTrue(out["alert"])
        # Sealed thresholds above the delta: no_change.
        mixed = self._audit_receipt([acked, dead])
        calm = self._watch(previous=mixed, current=current,
                           dead=2, drop=0.9)
        self.assertEqual(calm["event_names"], ["no_change"],
                         calm)
        # Ack-rate floor trigger alone fires.
        floored = self._watch(previous=mixed,
                              current=current,
                              dead=2, drop=0.9, floor=0.5)
        self.assertIn("ack_rate_drop",
                      floored["event_names"])
        drop_row = [row for row in floored["events"]
                    if row["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop_row["triggers"], ["floor"])
        # Threshold refusals: never clamped/coerced.
        for kw in ({"floor": 1.5}, {"drop": True},
                   {"dead": 0}, {"dead": 51},
                   {"severities": ["bogus"]},
                   {"severities": "critical,critical"},
                   {"label": "x" * 81}):
            refused = self._watch(current=current, **kw)
            self.assertFalse(refused["ok"], kw)

    def test_fixture_rung_down_recovered_previous(self):
        daw = self._daw_receipt()
        fixture = self._deliver(
            daw, lambda env: {"status": "ack"}, now=2000,
            channel="log", target_ref="audit-log",
            fixture=True)
        forged = json.loads(json.dumps(fixture))
        forged["live"] = True
        forged = self._rehash(
            forged, "delivery_audit_watch_delivery_hash")
        bad_audit = self._audit_receipt([forged])
        self.assertIn(
            "fixture_as_live",
            [row["code"] for row in bad_audit["findings"]])
        out = self._watch(current=bad_audit)
        self.assertEqual(out["primary_event"],
                         "fixture_as_live")
        self.assertEqual(out["severity"], "critical")
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        self.assertFalse(out["live"])
        # Rung down: no current, snapshot carried.
        clean, _receipt, _daw = self._clean_audit(daw)
        base = self._watch(current=clean)
        rung = self._watch(
            previous=base["delivery_audit_watch_delivery_"
                          "audit_watch_receipt"])
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertEqual(rung["status"], "rung_down")
        self.assertFalse(rung["valid"])
        self.assertEqual(rung["snapshot"],
                         base["snapshot"])
        verified = self._verify(
            rung["delivery_audit_watch_delivery_"
                 "audit_watch_receipt"])
        self.assertTrue(verified["valid"], verified)
        # Recovered after rung_down with clean current.
        back = self._watch(
            previous=rung["delivery_audit_watch_delivery_"
                          "audit_watch_receipt"],
            current=clean)
        self.assertIn("recovered", back["event_names"])
        # Tampered previous refuses named, never diffs.
        tampered = json.loads(json.dumps(clean))
        tampered["verdict"] = "critical"
        refused = self._watch(previous=tampered,
                              current=clean)
        self.assertFalse(refused["ok"])
        self.assertIn("hash verification",
                      refused["error"])
        # Tampered current is rung_down, never clean.
        down = self._watch(current=tampered)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertFalse(down["valid"])

    def test_secret_threshold_refusals_inapplicable(self):
        audit, receipt, daw = self._clean_audit()
        secret = "token=supersecretvalue"
        for kw in ({"previous": {"note": secret},
                    "current": audit},
                   {"current": audit, "label": secret},
                   {"current": audit,
                    "label": "/etc/passwd"}):
            refused = self._watch(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("supersecretvalue",
                             json.dumps(refused))
            self.assertNotIn("/etc/passwd",
                             json.dumps(refused))
        both = self._watch(current=audit, receipts=[receipt])
        self.assertFalse(both["ok"])
        prior = self._watch(
            current=audit, prior_delivery=receipt)
        self.assertFalse(prior["ok"])
        # Inapplicable on other actions, never ignored.
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=
            [receipt],
            previous_delivery_audit_watch_delivery_audit_receipt=
            audit)
        self.assertFalse(refused["ok"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertFalse(refused["ok"])
        watch = self._watch(current=audit)[
            "delivery_audit_watch_delivery_audit_"
            "watch_receipt"]
        refused = self._verify(
            watch,
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertFalse(refused["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        audit, _receipt, _daw = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        watch = out["delivery_audit_watch_delivery_"
                    "audit_watch_receipt"]
        hash_key = ("delivery_audit_watch_delivery_"
                    "audit_watch_hash")
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(event_names=["recovered"]),
                 "event_names_mismatch"),
                (lambda r: r["spec"].update(label="forged"),
                 "spec_seal_mismatch"),
                (lambda r: r.update(alert=True),
                 "alert_mismatch")):
            forged = json.loads(json.dumps(watch))
            mutate(forged)
            forged = self._rehash(forged, hash_key)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])
        # Unrehashed tamper breaks the watch hash.
        forged = json.loads(json.dumps(watch))
        forged["primary_event"] = "recovered"
        verified = self._verify(forged)
        self.assertIn(
            "delivery_audit_watch_delivery_audit_"
            "watch_hash_mismatch", verified["findings"])
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("watch gallery delivery audit "
                      "watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask("verify watch gallery delivery "
                      "audit watch delivery audit")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_verify")
        # Existing phrases keep their actions.
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery receipts")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit")
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery audit receipts")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_verify")
        self.assertEqual(
            parse_ask("watch gallery delivery audit")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch",
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch", described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_"
                "watch_events"],
            list(kernel
                 .DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))
        audit, receipt, daw = self._clean_audit()
        out = world_render(
            action="ask",
            text="watch gallery delivery audit watch "
                 "delivery audit",
            delivery_audit_watch_delivery_audit_receipt=
            audit)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch",
                    "delivery_audit_watch_delivery_"
                    "audit_receipt": audit,
                    "delivery_audit_watch_delivery_"
                    "audit_watch_label": "nightly",
                    "delivery_audit_watch_delivery_"
                    "audit_watch_ack_rate_floor": 0.5,
                    "delivery_audit_watch_delivery_"
                    "audit_watch_dead_letter_growth": 2}))
        self.assertEqual(status, 200)
        watched = json.loads(payload)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertFalse(watched["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_verify",
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt": watched[
                        "delivery_audit_watch_delivery_"
                        "audit_watch_receipt"],
                    "delivery_audit_watch_delivery_"
                    "audit_receipt": audit}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for action in (
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch",
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_verify"):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["published"])
        for query in (
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch",
                 "previous_delivery_audit_watch_"
                 "delivery_audit_receipt": "{}"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_verify",
                 "delivery_audit_watch_delivery_"
                 "audit_watch_receipt": "{}"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch",
                 "delivery_audit_watch_delivery_"
                 "audit_watch_label": "nightly"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch",
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_verify"):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (
                "previous_delivery_audit_watch_delivery_"
                "audit_receipt",
                "delivery_audit_watch_delivery_audit_"
                "watch_receipt",
                "delivery_audit_watch_delivery_audit_"
                "watch_label"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            json.dumps(audit),
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])




class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery successor:
    deliver the hash-verified PR222 audit-watch
    delivery-audit-watch receipt through an injected sender
    only."""

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _watch_receipt(self, fixture_live=False):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        daw = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        self.assertTrue(daw["ok"], daw)
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            daw["delivery_audit_watch_receipt"],
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        self.assertEqual(delivered["status"], "acked")
        receipt = delivered[
            "delivery_audit_watch_delivery_receipt"]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != "delivery_audit_watch_"
                            "delivery_hash"}
            receipt["delivery_audit_watch_delivery_hash"] = \
                _hash(core)
        audit2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[receipt],
            delivery_audit_watch_receipt=
            daw["delivery_audit_watch_receipt"])
        self.assertTrue(audit2["ok"], audit2)
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audit2["delivery_audit_watch_delivery_"
                   "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_delivery_"
                   "audit_watch_receipt"]

    def _deliver(self, watch, **kw):
        kwargs = dict(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            watch,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_verify",
            **{"delivery_audit_watch_delivery_audit_"
               "watch_delivery_receipt": receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_planned_acked_verify_cross_bound(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        self.assertTrue(planned["ok"], planned)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["reason"], "not_authorized")
        self.assertEqual(
            planned["classification"]["events"], ["baseline"])
        self.assertEqual(
            planned["classification"]["severity"], "low")
        self.assertNotIn(
            "oncall-primary", json.dumps(planned))
        receipt = planned[
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"]
        self.assertEqual(
            receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery/1")
        self.assertFalse(receipt["live"])
        self.assertFalse(receipt["deployed"])
        self.assertFalse(receipt["published"])
        self.assertTrue(self._verify(receipt)["valid"])
        verified = self._verify(
            receipt,
            delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(verified["valid"], verified)
        seen = []

        def sender(env):
            seen.append(env)
            return {"status": "ack", "ack_ref": "msg-1"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(seen[0]["target_ref"],
                         "oncall-primary")
        self.assertEqual(seen[0]["primary_event"],
                         "baseline")
        self.assertTrue(seen[0]["ack_is_not_fixed"])
        self.assertFalse(seen[0]["deployed"])
        self.assertFalse(seen[0]["published"])
        self.assertNotIn("oncall-primary", json.dumps(acked))
        self.assertNotIn("msg-1", json.dumps(acked))
        verified = self._verify(
            acked["delivery_audit_watch_delivery_audit_"
                  "watch_delivery_receipt"],
            delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(verified["valid"], verified)
        wrapped = self._deliver(
            {"delivery_audit_watch_delivery_audit_"
             "watch_receipt": watch},
            delivery_now=3000)
        self.assertEqual(wrapped["status"], "planned")
        as_text = self._deliver(json.dumps(watch),
                                delivery_now=3000)
        self.assertEqual(as_text["status"], "planned")

    def test_tampered_watch_rung_down_prior_carried(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        prior = acked[
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"]
        tampered = json.loads(json.dumps(watch))
        tampered["primary_event"] = "no_change"
        calls = []
        out = self._deliver(
            tampered, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env),
            prior_delivery=prior, delivery_now=4000)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        receipt = out[
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"]
        self.assertEqual(
            receipt["carried_prior_delivery_hash"],
            prior["delivery_audit_watch_delivery_audit_"
                  "watch_delivery_hash"])
        self.assertIsNone(receipt["classification"])
        self.assertTrue(self._verify(receipt)["valid"])
        missing = self._deliver(None)
        self.assertEqual(missing["status"], "rung_down")
        verified = self._verify(None)
        self.assertEqual(verified["status"], "rung_down")
        self.assertFalse(verified["valid"])
        self.assertFalse(verified["published"])
        bad_prior = json.loads(json.dumps(prior))
        bad_prior["status"] = "planned"
        refused = self._deliver(watch,
                                prior_delivery=bad_prior)
        self.assertFalse(refused["ok"])
        self.assertIn("prior_delivery", refused["error"])

    def test_strict_authorize_spec_and_secret_refusal(self):
        watch = self._watch_receipt()
        for authorize in ("yes", 1, []):
            out = self._deliver(
                watch, delivery_authorize=authorize)
            self.assertFalse(out["ok"])
            self.assertIn("strict boolean", out["error"])
        out = self._deliver(
            watch, delivery_spec={
                "channel": "sms", "target_ref": "x"})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        for spec in (
                {"channel": "log", "target_ref": "x",
                 "max_attempts": 6},
                {"channel": "log", "target_ref": "x",
                 "max_attempts": True},
                {"channel": "log", "target_ref": "x",
                 "cooldown_seconds": 86_401},
                {"channel": "log", "target_ref": "x",
                 "min_severity": "urgent"},
                {"channel": "log", "target_ref": "x",
                 "fixture": "yes"},
                {"channel": "log", "target_ref": "x",
                 "surprise": 1},
                {"targets": [
                    {"channel": "log",
                     "target_ref": "x"}] * 9}):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"], spec)
        secret = "hunter" + "2secret"
        for spec, needle in (
                ({"channel": "webhook",
                  "target_ref": "token=" + secret},
                 secret),
                ({"channel": "log", "target_ref": "x",
                  "label": "/etc/passwd"}, "/etc/passwd")):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"])
            self.assertNotIn(needle, json.dumps(out))
        poisoned = json.loads(json.dumps(watch))
        poisoned["api_key"] = secret
        out = self._deliver(poisoned)
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, json.dumps(out))
        out = self._deliver(watch, delivery_sender="send!")
        self.assertFalse(out["ok"])
        self.assertIn("no built-in send", out["error"])

    def test_severity_gate_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        gated = self._deliver(
            watch, delivery_spec={
                "channel": "log", "target_ref": "audit-log",
                "min_severity": "high"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"})
        self.assertEqual(gated["status"], "suppressed")
        self.assertEqual(gated["reason"],
                         "below_min_severity")
        self.assertTrue(self._verify(
            gated["delivery_audit_watch_delivery_audit_"
                  "watch_delivery_receipt"])["valid"])
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        prior = acked[
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"]
        calls = []
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env),
            prior_delivery=prior, delivery_now=3100)
        self.assertEqual(suppressed["status"], "suppressed")
        self.assertEqual(suppressed["reason"],
                         "dedupe_cooldown")
        self.assertEqual(calls, [])
        again = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=prior, delivery_now=7000)
        self.assertEqual(again["status"], "acked")
        self.assertFalse(again["spec_changed"])
        changed = self._deliver(
            watch, delivery_spec={
                "channel": "email",
                "target_ref": "ops@example.invalid",
                "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=prior, delivery_now=7000)
        self.assertEqual(changed["status"], "acked")
        self.assertTrue(changed["spec_changed"])
        forged_watch = self._watch_receipt(
            fixture_live=True)
        self.assertIn("fixture_as_live",
                      forged_watch["event_names"])
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        self.assertEqual(first["status"], "acked")
        self.assertTrue(
            first["classification"]["forged_claim"])
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_receipt"],
            delivery_now=3010)
        self.assertEqual(second["status"], "acked")
        receipt = second[
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"]
        self.assertTrue(receipt["forged_dedupe_exempt"])
        self.assertTrue(self._verify(
            receipt,
            delivery_audit_watch_delivery_audit_watch_receipt=
            forged_watch)["valid"])

    def test_retry_partial_dead_letter_fixture_no_sender(self):
        watch = self._watch_receipt()
        out = self._deliver(watch, delivery_authorize=True)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"], "no_sender_injected")
        replies = iter([
            {"status": "nack", "retryable": True},
            {"status": "ack"}])
        out = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: next(replies))
        self.assertEqual(out["status"], "acked")
        self.assertEqual(len(out["attempts"]), 2)
        self.assertEqual(
            out["attempts"][1]["prev_attempt_hash"],
            out["attempts"][0]["attempt_hash"])

        def sender(env):
            if env["channel"] == "chat":
                return {"status": "ack"}
            return {"status": "nack", "retryable": False}

        out = self._deliver(
            watch, delivery_spec={
                "targets": [
                    {"channel": "chat",
                     "target_ref": "ops-room"},
                    {"channel": "pager",
                     "target_ref": "oncall-primary"}],
                "min_severity": "info"},
            delivery_authorize=True, delivery_sender=sender)
        self.assertEqual(out["status"], "partial")
        receipt = out[
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"]
        self.assertEqual(
            [row["status"]
             for row in receipt["target_statuses"]],
            ["acked", "dead_letter"])
        self.assertTrue(self._verify(receipt)["valid"])
        out = self._deliver(
            watch, delivery_spec={
                "channel": "log", "target_ref": "audit-log",
                "min_severity": "info", "max_attempts": 2},
            delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "fail", "retryable": True})
        self.assertEqual(out["status"], "dead_letter")
        self.assertEqual(len(out["attempts"]), 2)

        def boom(env):
            raise RuntimeError("sender down")

        out = self._deliver(
            watch, delivery_spec={
                "channel": "log", "target_ref": "audit-log",
                "min_severity": "info", "max_attempts": 1},
            delivery_authorize=True, delivery_sender=boom)
        self.assertEqual(out["status"], "dead_letter")
        out = self._deliver(
            watch, delivery_spec={
                "channel": "log", "target_ref": "audit-log",
                "min_severity": "info", "fixture": True},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"})
        self.assertEqual(out["status"], "acked")
        self.assertEqual(out["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        self.assertTrue(self._verify(
            out["delivery_audit_watch_delivery_audit_"
                "watch_delivery_receipt"])["valid"])

    def test_verify_rederives_and_refuses_forgery(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt"]
        hash_key = ("delivery_audit_watch_delivery_audit_"
                    "watch_delivery_hash")

        def rehash(row):
            core = {k: v for k, v in row.items()
                    if k != hash_key}
            row[hash_key] = _hash(core)
            return row

        tampered = json.loads(json.dumps(receipt))
        tampered["status"] = "planned"
        verified = self._verify(tampered)
        self.assertFalse(verified["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_hash_mismatch",
            verified["findings"])
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(fixed=True),
                 "unknown_field_present"),
                (lambda r: r["classification"].update(
                    severity="critical"),
                 "severity_mismatch"),
                (lambda r: r.update(status="dead_letter"),
                 "status_inconsistent_with_attempts"),
                (lambda r: r["spec"].update(
                    min_severity="critical"),
                 "spec_seal_mismatch")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            forged = rehash(forged)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])
        other = self._watch_receipt(fixture_live=True)
        verified = self._verify(
            receipt,
            delivery_audit_watch_delivery_audit_watch_receipt=
            other)
        self.assertFalse(verified["valid"])
        self.assertIn("watch_hash_mismatch",
                      verified["findings"])

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver")
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_verify")
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "deliver")
        self.assertEqual(
            parse_ask("watch gallery delivery audit "
                      "watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_deliver",
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_channels"],
            ["webhook", "email", "chat", "log", "pager"])
        watch = self._watch_receipt()
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            **{"delivery_audit_watch_delivery_audit_"
               "watch_delivery_receipt": {}})
        self.assertFalse(out["ok"])
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_verify",
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log"})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="deliver gallery delivery audit watch "
                 "delivery audit watch",
            delivery_audit_watch_delivery_audit_watch_receipt=
            watch,
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "min_severity": "info"})
        self.assertEqual(out["status"], "planned")
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt=",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_deliver",
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt": watch,
                    "delivery_spec": {
                        "channel": "log",
                        "target_ref": "audit-log",
                        "min_severity": "info"},
                    "delivery_authorize": True}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "no_sender_injected")
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_verify",
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_receipt": out[
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_receipt"],
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt": watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_verify"}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in (
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_deliver"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_verify",
                 "delivery_audit_watch_delivery_"
                 "audit_watch_delivery_receipt": "{}"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_deliver",
                 "delivery_audit_watch_delivery_"
                 "audit_watch_receipt": "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_deliver",
                    "delivery_audit_watch_delivery_"
                    "audit_watch_receipt": watch,
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_deliver",
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_verify"):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipt",
            captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            json.dumps(watch),
            delivery_spec=json.dumps({
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info"}),
            delivery_authorize=True)
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["published"])

if __name__ == "__main__":
    unittest.main()


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery audit
    successor: read-only re-derivation over caller-owned
    audit-watch delivery-audit-watch delivery receipts
    (stacked on PR229)."""

    def _gallery(self, **kw):
        kwargs = dict(action="gallery", scene=BALL_SCENE,
                      frame_count=6, stride=20, fps=6,
                      pixel_width=96, pixel_height=72,
                      thumbnail_width=48, thumbnail_height=36,
                      gallery_formats=["gif", "avi"],
                      publish_title="drop gallery")
        kwargs.update(kw)
        out = world_render(**kwargs)
        self.assertTrue(out["ok"], out)
        return out

    def _watch_receipt(self, fixture_live=False):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        self.assertTrue(watched["ok"], watched)
        spec = {"channel": "chat", "target_ref": "ops-room",
                "label": "gallery watch"}
        if fixture_live:
            spec["fixture"] = True
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        self.assertEqual(acked["status"], "acked")
        receipt = acked["delivery_receipt"]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[receipt])
        self.assertTrue(audit["ok"], audit)
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        self.assertTrue(watch["ok"], watch)
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": fixture_live},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        self.assertEqual(delivered["status"], "acked")
        delivered_receipt = delivered[
            "delivery_audit_watch_delivery_receipt"]
        if fixture_live:
            delivered_receipt = json.loads(
                json.dumps(delivered_receipt))
            delivered_receipt["live"] = True
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered_receipt],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        self.assertTrue(audited["ok"], audited)
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited[
                "delivery_audit_watch_delivery_"
                "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        return out[
            "delivery_audit_watch_delivery_audit_"
            "watch_receipt"]

    def _deliver(self, watch, **kw):
        kwargs = dict(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            watch,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _audit(self, receipts, **kw):
        return world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=receipts,
            **kw)

    def _verify(self, receipt, **kw):
        return world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_verify",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            receipt, **kw)

    @staticmethod
    def _codes(out):
        return [row["code"] for row in out["findings"]]

    @staticmethod
    def _rehash(receipt):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_hash"}
        receipt["delivery_audit_watch_delivery_audit_watch_delivery_hash"] = \
            kernel._hash(core)
        return receipt

    def test_clean_acked_partial_dead_letter_verify(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "ack", "ack_ref": "msg-1"},
            delivery_now=2000)
        self.assertEqual(acked["status"], "acked")
        receipt = acked[
            "delivery_audit_watch_delivery_audit_watch_delivery_receipt"]
        out = self._audit(
            [receipt], delivery_audit_watch_delivery_audit_watch_receipt=watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertTrue(out["valid"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["attempts_checked"], 1)
        self.assertEqual(
            len(out["expected_envelopes"][0]
                ["envelope_hashes"]), 1)
        self.assertNotIn("oncall-primary", json.dumps(out))
        self.assertNotIn("msg-1", json.dumps(out))
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        audit_receipt = out[
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"]
        self.assertEqual(
            audit_receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-"
            "delivery-audit/1")
        verified = self._verify(
            audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=watch)
        self.assertTrue(verified["valid"], verified)
        # Wrapped + JSON-text forms audit the same.
        wrapped = self._audit(acked)
        self.assertEqual(wrapped["verdict"], "clean")
        as_text = self._audit(json.dumps([receipt]))
        self.assertEqual(as_text["verdict"], "clean")
        # Partial + dead-letter completeness re-derives.
        def mixed(env):
            if env["channel"] == "chat":
                return {"status": "ack"}
            return {"status": "nack", "retryable": False}

        partial = self._deliver(
            watch, delivery_spec={
                "targets": [
                    {"channel": "chat",
                     "target_ref": "ops-room"},
                    {"channel": "pager",
                     "target_ref": "oncall-primary"}],
                "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=mixed, delivery_now=3000)
        self.assertEqual(partial["status"], "partial")
        out = self._audit(
            [partial["delivery_audit_watch_delivery_"
                     "audit_watch_delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        dead = self._deliver(
            watch, delivery_spec={
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info", "max_attempts": 2},
            delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "fail", "retryable": True},
            delivery_now=4000)
        self.assertEqual(dead["status"], "dead_letter")
        out = self._audit(
            [dead["delivery_audit_watch_delivery_"
                  "audit_watch_delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        self.assertEqual(out["attempts_checked"], 2)
        # Planned / rung_down / suppressed audit clean,
        # and a suppressed repeat binds its prior.
        planned = self._deliver(watch, delivery_now=5000)
        self.assertEqual(planned["status"], "planned")
        out = self._audit(
            [planned["delivery_audit_watch_delivery_"
                     "audit_watch_delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        rung = self._deliver(
            watch, delivery_authorize=True,
            delivery_now=6000)
        self.assertEqual(rung["status"], "rung_down")
        out = self._audit(
            [rung["delivery_audit_watch_delivery_"
                  "audit_watch_delivery_receipt"]])
        self.assertEqual(out["verdict"], "clean", out)
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=receipt, delivery_now=2100)
        self.assertEqual(suppressed["status"],
                         "suppressed")
        out = self._audit(
            [receipt,
             suppressed["delivery_audit_watch_delivery_"
                        "audit_watch_delivery_receipt"]],
            delivery_audit_watch_delivery_audit_watch_receipt=watch)
        self.assertEqual(out["verdict"], "clean", out)
        # Empty audit / verify: rung_down, never clean.
        out = self._audit([])
        self.assertEqual(out["verdict"], "rung_down")
        self.assertFalse(out["valid"])
        self.assertFalse(out["published"])
        verified = self._verify(None)
        self.assertEqual(verified["status"], "rung_down")
        self.assertFalse(verified["valid"])

    def test_hash_chain_envelope_tamper_findings(self):
        watch = self._watch_receipt()
        calls = []

        def flaky(env):
            calls.append(env)
            if len(calls) < 3:
                return {"status": "nack",
                        "retryable": True}
            return {"status": "ack"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=2000)
        self.assertEqual(len(acked["attempts"]), 3)
        receipt = acked[
            "delivery_audit_watch_delivery_audit_watch_delivery_receipt"]
        out = self._audit([receipt])
        self.assertEqual(out["verdict"], "clean", out)
        # Tampered attempt outcome without rehash: chain
        # + delivery hash breaks named.
        forged = json.loads(json.dumps(receipt))
        forged["attempts"][0]["outcome"] = "acked"
        out = self._audit([forged])
        self.assertIn("attempt_hash_mismatch",
                      self._codes(out))
        self.assertIn("delivery_hash_mismatch",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        # Rehashed truncation: acked claimed over a final
        # retryable nack fails completeness re-derivation.
        forged = json.loads(json.dumps(receipt))
        forged["attempts"] = forged["attempts"][:1]
        forged["attempt_chain_hash"] = \
            forged["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehash(forged)])
        self.assertIn("status_inconsistent",
                      self._codes(out))
        self.assertIn("target_status_inconsistent",
                      self._codes(out))
        self.assertIn("retry_missing", self._codes(out))
        self.assertIn("dead_letter_without_exhaustion",
                      self._codes(out))
        # Rehashed envelope drift: attempt channel no
        # longer matches the sealed spec envelope.
        forged = json.loads(json.dumps(receipt))
        row = forged["attempts"][0]
        row["channel"] = "email"
        row_core = {k: v for k, v in row.items()
                    if k != "attempt_hash"}
        row["attempt_hash"] = kernel._hash(row_core)
        out = self._audit([self._rehash(forged)])
        self.assertIn("envelope_mismatch",
                      self._codes(out))
        # Spec seal + dedupe key re-derivation.
        forged = json.loads(json.dumps(receipt))
        forged["spec"]["min_severity"] = "critical"
        out = self._audit([self._rehash(forged)])
        self.assertIn("spec_seal_mismatch",
                      self._codes(out))
        forged = json.loads(json.dumps(receipt))
        forged["dedupe_key"] = "0" * 64
        out = self._audit([self._rehash(forged)])
        self.assertIn("dedupe_key_mismatch",
                      self._codes(out))
        # Classification drift: primary/severity lies.
        forged = json.loads(json.dumps(receipt))
        forged["classification"]["severity"] = "critical"
        out = self._audit([self._rehash(forged)])
        self.assertIn("severity_mismatch",
                      self._codes(out))
        forged = json.loads(json.dumps(receipt))
        forged["classification"]["events"] = ["bogus"]
        out = self._audit([self._rehash(forged)])
        self.assertIn("event_outside_vocabulary",
                      self._codes(out))

    def test_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = acked[
            "delivery_audit_watch_delivery_audit_watch_delivery_receipt"]
        # Same dedupe_key delivered again inside cooldown
        # (no prior binding): violation named.
        repeat = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2010)
        out = self._audit(
            [receipt,
             repeat["delivery_audit_watch_delivery_"
                    "audit_watch_delivery_receipt"]])
        self.assertIn("dedupe_cooldown_violation",
                      self._codes(out))
        self.assertIn("prior_chain_break",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        # Standing fixture_as_live forged claim alarms
        # every poll: repeat inside cooldown audits clean.
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[
                "delivery_audit_watch_delivery_audit_watch_delivery_receipt"],
            delivery_now=2010)
        self.assertEqual(second["status"], "acked")
        out = self._audit(
            [first["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_receipt"],
             second["delivery_audit_watch_delivery_"
                    "audit_watch_delivery_receipt"]],
            delivery_audit_watch_delivery_audit_watch_receipt=forged_watch)
        self.assertEqual(out["verdict"], "clean", out)
        # Suppressing the forged claim is critical.
        forged = json.loads(json.dumps(
            second["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_receipt"]))
        forged["status"] = "suppressed"
        forged["reason"] = "dedupe_cooldown"
        forged["attempts"] = []
        forged.pop("attempt_chain_hash", None)
        forged.pop("target_statuses", None)
        out = self._audit([self._rehash(forged)])
        self.assertIn("forged_claim_suppressed",
                      self._codes(out))
        self.assertEqual(out["verdict"], "critical")

    def test_fixture_live_ack_fixed_deployed_critical(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, delivery_spec={
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info", "fixture": True},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        self.assertEqual(fixture["status"], "acked")
        receipt = fixture[
            "delivery_audit_watch_delivery_audit_watch_delivery_receipt"]
        out = self._audit([receipt])
        self.assertEqual(out["verdict"], "clean", out)
        for mutate, code in (
                (lambda r: r.update(live=True),
                 "fixture_as_live"),
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(
                    publish_status="published"),
                 "publish_status_claim_forged"),
                (lambda r: r.update(fixed=True),
                 "ack_as_fixed_claim"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            out = self._audit([self._rehash(forged)])
            self.assertIn(code, self._codes(out), code)
            self.assertEqual(out["verdict"], "critical")
            severities = {row["code"]: row["severity"]
                          for row in out["findings"]}
            self.assertEqual(severities[code],
                             "critical")
        # Closed vocabulary: every finding code pinned.
        for code in self._codes(out):
            self.assertIn(
                code,
                kernel.DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY)

    def test_secret_path_refusal_no_echo_inapplicable(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = acked[
            "delivery_audit_watch_delivery_audit_watch_delivery_receipt"]
        poisoned = json.loads(json.dumps(receipt))
        poisoned["api_key"] = "hunter2secret"
        refused = self._audit([poisoned])
        self.assertFalse(refused["ok"])
        self.assertIn("never echoes", refused["error"])
        self.assertNotIn("hunter2secret",
                         json.dumps(refused))
        poisoned = json.loads(json.dumps(receipt))
        poisoned["spec"]["label"] = "/etc/passwd"
        refused = self._audit([poisoned])
        self.assertFalse(refused["ok"])
        self.assertNotIn("/etc/passwd",
                         json.dumps(refused))
        # Over-cap sequence refuses named, never truncated.
        refused = self._audit([receipt] * 51)
        self.assertFalse(refused["ok"])
        self.assertIn("50", refused["error"])
        # Tampered prior anchor refuses named.
        bad_prior = json.loads(json.dumps(receipt))
        bad_prior["status"] = "planned"
        refused = self._audit([receipt],
                              prior_delivery=bad_prior)
        self.assertFalse(refused["ok"])
        self.assertIn("prior_delivery", refused["error"])
        # Unverifiable supplied watch cross-binding.
        tampered_watch = json.loads(json.dumps(watch))
        tampered_watch["primary_event"] = "no_change"
        out = self._audit(
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=tampered_watch)
        self.assertIn("watch_receipt_unverifiable",
                      self._codes(out))
        # Inapplicable params refuse named.
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=[])
        self.assertFalse(out["ok"])
        self.assertIn("refused, never", out["error"])
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            {})
        self.assertFalse(out["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = acked[
            "delivery_audit_watch_delivery_audit_watch_delivery_receipt"]
        audited = self._audit(
            [receipt], delivery_audit_watch_delivery_audit_watch_receipt=watch)
        audit_receipt = audited[
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"]
        self.assertTrue(self._verify(audit_receipt)
                        ["valid"])

        def rehash_audit(row):
            row = json.loads(json.dumps(row))
            core = {k: v for k, v in row.items()
                    if k != "delivery_audit_watch_delivery_"
                            "audit_watch_delivery_audit_hash"}
            row["delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_hash"] = kernel._hash(core)
            return row

        tampered = json.loads(json.dumps(audit_receipt))
        tampered["verdict"] = "critical"
        verified = self._verify(tampered)
        self.assertFalse(verified["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_"
            "hash_mismatch", verified["findings"])
        # Rehashed forgeries still fail re-derivation:
        # unkeyed sha256 is consistency, not authenticity.
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(verdict="critical"),
                 "verdict_mismatch"),
                (lambda r: r.update(findings=[{
                    "code": "bogus", "severity": "low",
                    "receipt_index": 0, "detail": "x"}]),
                 "finding_outside_vocabulary")):
            forged = json.loads(json.dumps(audit_receipt))
            mutate(forged)
            verified = self._verify(rehash_audit(forged))
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
        # Re-audit with different receipts mismatches.
        other = self._deliver(watch, delivery_now=9000)
        verified = self._verify(
            audit_receipt,
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=[
                other["delivery_audit_watch_delivery_"
                      "audit_watch_delivery_receipt"]],
            delivery_audit_watch_delivery_audit_watch_receipt=watch)
        self.assertFalse(verified["valid"])
        self.assertIn("reaudit_hash_mismatch",
                      verified["findings"])

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery receipts")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit receipts")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_verify")
        # Existing phrases keep their actions.
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch delivery audit watch")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver")
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_verify")
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery receipts")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit")
        self.assertEqual(
            parse_ask("audit gallery delivery receipts")
            ["action"],
            "gallery_audit_watch_delivery_audit")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit",
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit", described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "receipts"], 50)
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "finding_codes"])
        # Plain words audit only (no sender called).
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = acked[
            "delivery_audit_watch_delivery_audit_watch_delivery_receipt"]
        out = world_render(
            action="ask",
            text="audit gallery delivery audit watch "
                 "delivery audit watch delivery "
                 "receipts",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=watch)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipts=",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        # POST audit + verify re-derive; delivery stays
        # POST-only plans-only on this surface.
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit",
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_receipts": [receipt],
                    "delivery_audit_watch_delivery_audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        audited = json.loads(payload)
        self.assertEqual(audited["verdict"], "clean")
        self.assertFalse(audited["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_"
                        "verify",
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_receipt": audited[
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_receipt"],
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_receipts": [receipt],
                    "delivery_audit_watch_delivery_audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET audit/verify pure-read rung_down; GET
        # deliver and payloads on GET refused POST-only.
        for action in (
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit",
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_verify"):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["published"])
        for query in (
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "deliver"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_audit",
                 "delivery_audit_watch_delivery_"
                 "audit_watch_delivery_receipts": "[]"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_audit_verify",
                 "delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_receipt": "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        # Register parity: MEM_READ, params, graph
        # output, tool function audits from JSON strings.
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit",
                "gallery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_verify"):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (
                "delivery_audit_watch_delivery_audit_watch_delivery_receipts",
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_receipt"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            json.dumps([receipt]),
            delivery_audit_watch_delivery_audit_watch_receipt=
            json.dumps(watch))
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])




class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery audit watch
    successor: sealed-threshold diff over audit-watch
    delivery-audit-watch delivery-audit receipts (PR239),
    receipt-only."""

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _watch3_receipt(self):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered[
                    "delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited["delivery_audit_watch_delivery_"
                    "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_delivery_"
                   "audit_watch_receipt"]

    def _deliver(self, watch, sender, now=2000,
                 prior=None, **spec):
        base = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        base.update(spec)
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            watch,
            delivery_spec=base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=now,
            prior_delivery=prior)
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_receipt"]

    def _audit_receipt(self, receipts, watch=None):
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=receipts,
            delivery_audit_watch_delivery_audit_watch_receipt=watch)
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_receipt"]

    def _clean_audit(self, watch=None):
        watch = watch or self._watch3_receipt()
        receipt = self._deliver(
            watch, lambda env: {"status": "ack"})
        return self._audit_receipt([receipt], watch), receipt, watch

    def _watch(self, previous=None, current=None,
               receipts=None, **kw):
        kwargs = dict(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            **{"previous_audit_watch_delivery_"
               "audit_watch_delivery_audit_"
               "receipt": previous},
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            current,
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=receipts)
        for short, long in (
                ("label", "label"),
                ("floor", "ack_rate_floor"),
                ("drop", "ack_rate_drop"),
                ("dead", "dead_letter_growth"),
                ("severities", "finding_severities")):
            if short in kw:
                kwargs["audit_watch_delivery_audit_"
                       "watch_delivery_audit_watch_"
                       + long] = kw.pop(short)
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_"
                   "watch_verify",
            **{"audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_"
               "receipt": receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    @staticmethod
    def _rehash(receipt, hash_key):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != hash_key}
        receipt[hash_key] = kernel._hash(core)
        return receipt

    def test_baseline_no_change_verify_chain(self):
        audit, receipt, daw = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["primary_event"], "baseline")
        self.assertFalse(out["alert"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        watch = out["delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_receipt"]
        self.assertEqual(
            watch["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-"
            "audit-watch/1")
        self.assertEqual(out["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            out["snapshot"]["dead_letter_count"], 0)
        verified = self._verify(watch)
        self.assertTrue(verified["valid"], verified)
        rew = self._verify(
            watch,
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit,
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(rew["valid"], rew)
        self.assertEqual(
            rew["rewatch_hash"],
            out["delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_hash"])
        chained = self._watch(previous=watch, current=audit,
                              label="nightly")
        self.assertEqual(chained["event_names"],
                         ["no_change"])
        self.assertFalse(chained["spec_changed"])
        changed = self._watch(previous=watch, current=audit,
                              label="other")
        self.assertTrue(changed["spec_changed"])
        from_audit = self._watch(previous=audit,
                                 current=audit)
        self.assertEqual(from_audit["event_names"],
                         ["no_change"])
        fresh = self._watch(
            receipts=[receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=daw)
        self.assertEqual(fresh["event_names"], ["baseline"])
        self.assertEqual(
            fresh["snapshot"][
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_hash"],
            audit["delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_hash"])

    def test_new_resolved_recovered_and_gating(self):
        audit, receipt, daw = self._clean_audit()
        forged = json.loads(json.dumps(receipt))
        forged["deployed"] = True
        forged = self._rehash(
            forged,
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_hash")
        bad_audit = self._audit_receipt([forged])
        self.assertEqual(bad_audit["verdict"], "critical")
        out = self._watch(previous=audit, current=bad_audit)
        self.assertIn("new_finding", out["event_names"])
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        new = [row for row in out["events"]
               if row["event"] == "new_finding"][0]
        self.assertIn(
            "deployed_claim_forged",
            [row["code"] for row in new["findings"]])
        gated = self._watch(previous=audit,
                            current=bad_audit,
                            severities=["medium"])
        self.assertEqual(gated["event_names"], ["no_change"])
        self.assertTrue(
            gated["events"][0]["below_severity_new"])
        back = self._watch(
            previous=out["delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_receipt"],
            current=audit)
        self.assertIn("finding_resolved",
                      back["event_names"])
        self.assertIn("recovered", back["event_names"])
        self.assertTrue(back["valid"])

    def test_dead_letter_ack_rate_sealed_thresholds(self):
        daw = self._watch3_receipt()
        acked = self._deliver(
            daw, lambda env: {"status": "ack"}, now=2000)
        dead = self._deliver(
            daw, lambda env: {"status": "fail",
                              "retryable": True},
            now=3000, prior=acked, channel="log",
            target_ref="audit-log", max_attempts=2)
        self.assertEqual(dead["status"], "dead_letter")
        prev = self._audit_receipt([acked])
        current = self._audit_receipt([dead])
        out = self._watch(previous=prev, current=current)
        self.assertIn("dead_letter_growth",
                      out["event_names"])
        self.assertIn("ack_rate_drop", out["event_names"])
        self.assertEqual(out["primary_event"],
                         "dead_letter_growth")
        self.assertTrue(out["alert"])
        mixed = self._audit_receipt([acked, dead])
        calm = self._watch(previous=mixed, current=current,
                           dead=2, drop=0.9)
        self.assertEqual(calm["event_names"], ["no_change"],
                         calm)
        floored = self._watch(previous=mixed,
                              current=current,
                              dead=2, drop=0.9, floor=0.5)
        self.assertIn("ack_rate_drop",
                      floored["event_names"])
        drop_row = [row for row in floored["events"]
                    if row["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop_row["triggers"], ["floor"])
        for kw in ({"floor": 1.5}, {"drop": True},
                   {"dead": 0}, {"dead": 51},
                   {"severities": ["bogus"]},
                   {"severities": "critical,critical"},
                   {"label": "x" * 81}):
            refused = self._watch(current=current, **kw)
            self.assertFalse(refused["ok"], kw)

    def test_fixture_rung_down_recovered_previous(self):
        daw = self._watch3_receipt()
        fixture = self._deliver(
            daw, lambda env: {"status": "ack"}, now=2000,
            channel="log", target_ref="audit-log",
            fixture=True)
        forged = json.loads(json.dumps(fixture))
        forged["live"] = True
        forged = self._rehash(
            forged,
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_hash")
        bad_audit = self._audit_receipt([forged])
        self.assertIn(
            "fixture_as_live",
            [row["code"] for row in bad_audit["findings"]])
        out = self._watch(current=bad_audit)
        self.assertEqual(out["primary_event"],
                         "fixture_as_live")
        self.assertEqual(out["severity"], "critical")
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        self.assertFalse(out["live"])
        clean, _receipt, _daw = self._clean_audit(daw)
        base = self._watch(current=clean)
        rung = self._watch(
            previous=base["delivery_audit_watch_delivery_"
                          "audit_watch_delivery_audit_"
                          "watch_receipt"])
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertEqual(rung["status"], "rung_down")
        self.assertFalse(rung["valid"])
        self.assertEqual(rung["snapshot"], base["snapshot"])
        verified = self._verify(
            rung["delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_"
                 "watch_receipt"])
        self.assertTrue(verified["valid"], verified)
        back = self._watch(
            previous=rung["delivery_audit_watch_delivery_"
                          "audit_watch_delivery_audit_"
                          "watch_receipt"],
            current=clean)
        self.assertIn("recovered", back["event_names"])
        tampered = json.loads(json.dumps(clean))
        tampered["verdict"] = "critical"
        refused = self._watch(previous=tampered,
                              current=clean)
        self.assertFalse(refused["ok"])
        self.assertIn("hash verification",
                      refused["error"])
        down = self._watch(current=tampered)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertFalse(down["valid"])

    def test_secret_threshold_refusals_inapplicable(self):
        audit, receipt, daw = self._clean_audit()
        secret = "token supersecretvalue"
        for kw in ({"previous": {"note": secret},
                    "current": audit},
                   {"current": audit, "label": secret},
                   {"current": audit,
                    "label": "/etc/passwd"}):
            refused = self._watch(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("supersecretvalue",
                             json.dumps(refused))
            self.assertNotIn("/etc/passwd",
                             json.dumps(refused))
        both = self._watch(current=audit, receipts=[receipt])
        self.assertFalse(both["ok"])
        prior = self._watch(
            current=audit, prior_delivery=receipt)
        self.assertFalse(prior["ok"])
        refused = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            previous_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit)
        self.assertFalse(refused["ok"])
        refused = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertFalse(refused["ok"])
        watch = self._watch(current=audit)[
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_"
            "watch_receipt"]
        refused = self._verify(
            watch,
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertFalse(refused["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        audit, _receipt, _daw = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        watch = out["delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_receipt"]
        hash_key = ("delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_hash")
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(event_names=["recovered"]),
                 "event_names_mismatch"),
                (lambda r: r["spec"].update(label="forged"),
                 "spec_seal_mismatch"),
                (lambda r: r.update(alert=True),
                 "alert_mismatch")):
            forged = json.loads(json.dumps(watch))
            mutate(forged)
            forged = self._rehash(forged, hash_key)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])
        forged = json.loads(json.dumps(watch))
        forged["primary_event"] = "recovered"
        verified = self._verify(forged)
        self.assertIn(
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_"
            "watch_hash_mismatch", verified["findings"])
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("watch gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask("verify watch gallery delivery "
                      "audit watch delivery audit "
                      "watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit_watch_verify")
        self.assertEqual(
            parse_ask("watch gallery delivery audit "
                      "watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery receipts")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch",
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit_watch",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_events"],
            list(kernel
                 .AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))
        audit, receipt, daw = self._clean_audit()
        out = world_render(
            action="ask",
            text="watch gallery delivery audit watch "
                 "delivery audit watch delivery audit",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_watch",
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "receipt": audit,
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "label": "nightly",
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "ack_rate_floor": 0.5,
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "dead_letter_growth": 2}))
        self.assertEqual(status, 200)
        watched = json.loads(payload)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertFalse(watched["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_audit_"
                        "watch_verify",
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_"
                    "receipt": watched[
                        "delivery_audit_watch_"
                        "delivery_audit_watch_"
                        "delivery_audit_watch_"
                        "receipt"],
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "receipt": audit}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for action in (
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch",
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch_verify"):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["published"])
        for query in (
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_audit_watch",
                 "previous_audit_watch_delivery_"
                 "audit_watch_delivery_audit_"
                 "receipt": "{}"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_audit_watch_verify",
                 "audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "receipt": "{}"},
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "delivery_audit_watch",
                 "audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_"
                 "label": "nightly"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch",
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch_verify"):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (
                "previous_audit_watch_delivery_audit_"
                "watch_delivery_audit_receipt",
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_receipt",
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_label"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            json.dumps(audit),
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery-audit-watch
    delivery successor: deliver the hash-verified PR255
    audit-watch delivery-audit-watch delivery-audit-watch
    receipt through an injected sender only."""

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_deliver")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_"
              "watch_delivery_verify")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "receipt")
    HASH_KEY = ("delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_hash")

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _watch_receipt(self, fixture_live=False):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered[
                    "delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        watch2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited["delivery_audit_watch_delivery_"
                    "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(watch2["ok"], watch2)
        daw = watch2["delivery_audit_watch_delivery_"
                     "audit_watch_receipt"]
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw,
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        self.assertEqual(delivered2["status"], "acked")
        receipt = delivered2[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipt"]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != "delivery_audit_watch_"
                            "delivery_audit_watch_"
                            "delivery_hash"}
            receipt["delivery_audit_watch_delivery_"
                    "audit_watch_delivery_hash"] = \
                _hash(core)
        audit2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw)
        self.assertTrue(audit2["ok"], audit2)
        out = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit2["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        return out[self.WATCH_KEY]

    def _deliver(self, watch, **kw):
        kwargs = dict(
            action=self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(action=self.VERIFY,
                      **{self.RECEIPT_KEY: receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_planned_acked_verify_cross_bound(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        self.assertTrue(planned["ok"], planned)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["reason"], "not_authorized")
        self.assertEqual(
            planned["classification"]["events"], ["baseline"])
        self.assertEqual(
            planned["classification"]["severity"], "low")
        self.assertNotIn(
            "oncall-primary", json.dumps(planned))
        self.assertFalse(planned["live"])
        self.assertFalse(planned["deployed"])
        self.assertFalse(planned["published"])
        seen = []
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: seen.append(env)
            or {"status": "ack", "ack_ref": "ack-1"},
            delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["ack_is_not_fixed"])
        self.assertFalse(seen[0]["deployed"])
        receipt = acked[self.RECEIPT_KEY]
        self.assertEqual(receipt["kind"],
                         "world-gallery-audit-watch-"
                         "delivery-audit-watch-"
                         "delivery-audit-watch-"
                         "delivery-audit-watch-delivery/1")
        verified = self._verify(
            receipt,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        # Wrapper form cross-binds too.
        wrapped = self._verify(acked)
        self.assertTrue(wrapped["valid"], wrapped)

    def test_tampered_watch_rung_down_prior_carried(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        prior = planned[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        calls = []
        out = self._deliver(
            tampered, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=prior, delivery_now=3100)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        self.assertEqual(
            out[self.RECEIPT_KEY]
            ["carried_prior_delivery_hash"],
            prior[self.HASH_KEY])
        verified = self._verify(out[self.RECEIPT_KEY])
        self.assertTrue(verified["valid"], verified)
        missing = self._deliver(None, delivery_authorize=True,
                                delivery_sender=lambda e:
                                {"status": "ack"})
        self.assertEqual(missing["status"], "rung_down")

    def test_strict_authorize_spec_and_secret_refusal(self):
        watch = self._watch_receipt()
        for bad in ("yes", 1, []):
            out = self._deliver(watch, delivery_authorize=bad)
            self.assertFalse(out["ok"], bad)
        out = self._deliver(
            watch, delivery_spec={
                "channel": "smoke-signal",
                "target_ref": "oncall-primary"})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        secret = "token=supersecretvalue"
        for spec in ({"channel": "log",
                      "target_ref": secret},
                     {"channel": "log",
                      "target_ref": "audit-log",
                      "label": secret},
                     {"channel": "log",
                      "target_ref": "/etc/passwd"}):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"], spec)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd", json.dumps(out))
        forged_prior = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        forged_prior = json.loads(json.dumps(forged_prior))
        forged_prior["status"] = "acked"
        out = self._deliver(watch, prior_delivery=forged_prior)
        self.assertFalse(out["ok"])
        self.assertIn("hash verification", out["error"])

    def test_severity_gate_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        calls = []
        gated = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "high"},
            delivery_now=3000)
        self.assertEqual(gated["status"], "suppressed")
        self.assertEqual(gated["reason"], "below_min_severity")
        self.assertEqual(calls, [])
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        again = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(again["status"], "suppressed")
        self.assertEqual(again["reason"], "dedupe_cooldown")
        self.assertEqual(calls, [])
        later = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(later["status"], "acked")
        forged_watch = self._watch_receipt(fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        self.assertEqual(first["status"], "acked")
        self.assertTrue(
            first[self.RECEIPT_KEY]["forged_dedupe_exempt"])
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")

    def test_retry_partial_dead_letter_fixture_no_sender(self):
        watch = self._watch_receipt()
        no_sender = self._deliver(watch,
                                  delivery_authorize=True,
                                  delivery_now=3000)
        self.assertEqual(no_sender["status"], "rung_down")
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected")
        attempts = {"n": 0}
        def flaky(env):
            attempts["n"] += 1
            if attempts["n"] < 3:
                return {"status": "nack", "retryable": True}
            return {"status": "ack"}
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(acked["attempts"]), 3)
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        self.assertEqual(dead["status"], "dead_letter")
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail", "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log", "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            delivery_now=3000)
        self.assertEqual(partial["status"], "partial")
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        self.assertEqual(fixture["status"], "acked")
        self.assertEqual(fixture["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(fixture["fixture"])
        self.assertFalse(fixture["live"])
        for out in (acked, dead, partial, fixture):
            verified = self._verify(out[self.RECEIPT_KEY])
            self.assertTrue(verified["valid"], verified)

    def test_verify_rederives_and_refuses_forgery(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(live=True),
                lambda r: r.update(fixed=True),
                lambda r: r["attempts"][0].update(
                    outcome="nacked"),
                lambda r: r["spec"].update(
                    min_severity="critical")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != self.HASH_KEY}
            forged[self.HASH_KEY] = _hash(core)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], verified)
        other = self._watch_receipt()
        mismatched = self._verify(
            receipt,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            other)
        # Same deterministic watch re-derives identically;
        # a tampered cross-bind must not verify.
        tampered = json.loads(json.dumps(other))
        tampered["alert"] = True
        refused = self._verify(
            receipt,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            tampered)
        self.assertFalse(refused["valid"], refused)
        self.assertTrue(mismatched["valid"], mismatched)

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch "
                      "delivery")["action"],
            self.VERIFY)
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver")
        self.assertEqual(
            parse_ask("watch gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "channels"],
            ["webhook", "email", "chat", "log", "pager"])
        watch = self._watch_receipt()
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch",
            **{self.RECEIPT_KEY: {}})
        self.assertFalse(out["ok"])
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_verify",
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log"})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="deliver gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch,
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "min_severity": "info"})
        self.assertEqual(out["status"], "planned")
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipt=",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt": watch,
                    "delivery_spec": {
                        "channel": "log",
                        "target_ref": "audit-log",
                        "min_severity": "info"},
                    "delivery_authorize": True}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "no_sender_injected")
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.RECEIPT_KEY: out[self.RECEIPT_KEY],
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt": watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.VERIFY,
                 self.RECEIPT_KEY: "{}"},
                {"action": self.DELIVER,
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_receipt": "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt": watch,
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.DELIVER, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn(self.RECEIPT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            json.dumps(watch),
            delivery_spec=json.dumps({
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info"}),
            delivery_authorize=True)
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery-audit-watch
    delivery audit successor: read-only audit over PR #267
    delivery receipts, hash chains and expected envelopes
    re-derived, no sender called."""

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_deliver")
    AUDIT = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_"
             "watch_delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_"
              "watch_delivery_audit_verify")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "receipt")
    HASH_KEY = ("delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_hash")
    RECEIPTS_KEY = ("delivery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_delivery_"
                    "receipts")
    AUDIT_KEY = ("delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_"
                 "audit_receipt")
    AUDIT_HASH_KEY = ("delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_hash")

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _watch_receipt(self, fixture_live=False):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered[
                    "delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        watch2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited["delivery_audit_watch_delivery_"
                    "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(watch2["ok"], watch2)
        daw = watch2["delivery_audit_watch_delivery_"
                     "audit_watch_receipt"]
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw,
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        self.assertEqual(delivered2["status"], "acked")
        receipt = delivered2[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipt"]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != "delivery_audit_watch_"
                            "delivery_audit_watch_"
                            "delivery_hash"}
            receipt["delivery_audit_watch_delivery_"
                    "audit_watch_delivery_hash"] = \
                _hash(core)
        audit2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw)
        self.assertTrue(audit2["ok"], audit2)
        out = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit2["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        return out[self.WATCH_KEY]

    def _deliver(self, watch, **kw):
        kwargs = dict(
            action=self.DELIVER,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _audit(self, receipts, **kw):
        kwargs = dict(action=self.AUDIT,
                      **{self.RECEIPTS_KEY: receipts})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _codes(self, out):
        return [row["code"] for row in out["findings"]]

    def _rehashed(self, receipt, **changes):
        forged = json.loads(json.dumps(receipt))
        forged.update(changes)
        core = {k: v for k, v in forged.items()
                if k != self.HASH_KEY}
        forged[self.HASH_KEY] = _hash(core)
        return forged

    def test_clean_sequence_envelopes_verify_reaudit(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "ack", "ack_ref": "ack-1"},
            prior_delivery=planned[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(acked["status"], "acked")
        receipts = [planned[self.RECEIPT_KEY],
                    acked[self.RECEIPT_KEY]]
        out = self._audit(
            receipts,
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertTrue(out["valid"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["receipts_checked"], 2)
        self.assertEqual(out["attempts_checked"], 1)
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        self.assertNotIn("oncall-primary", json.dumps(out))
        audit_receipt = out[self.AUDIT_KEY]
        self.assertEqual(
            audit_receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit/1")
        envelopes = out["expected_envelopes"]
        self.assertEqual(len(envelopes), 2)
        self.assertEqual(
            len(envelopes[1]["envelope_hashes"]), 1)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: audit_receipt,
               self.RECEIPTS_KEY: receipts},
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        # Wrapper form re-audits too.
        wrapped = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: {
                self.AUDIT_KEY: audit_receipt,
                self.RECEIPTS_KEY: receipts}},
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(wrapped["valid"], wrapped)
        # JSON text receipts audit identically.
        again = self._audit(json.dumps(receipts))
        self.assertEqual(again["verdict"], "clean", again)

    def test_tamper_and_rehashed_forgery_findings(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(receipt))
        tampered["status"] = "partial"
        out = self._audit([tampered])
        self.assertIn("delivery_hash_mismatch",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        self.assertFalse(out["valid"])
        # Rehashed forgery: hash passes, re-derivation bites.
        forged = self._rehashed(receipt, status="partial")
        out = self._audit([forged])
        self.assertNotIn("delivery_hash_mismatch",
                         self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))
        # Broken attempt chain, rehashed at receipt level.
        broken = json.loads(json.dumps(receipt))
        broken["attempts"][0]["prev_attempt_hash"] = \
            "0" * 64
        broken["attempts"][0]["attempt_hash"] = _hash(
            {k: v for k, v in broken["attempts"][0].items()
             if k != "attempt_hash"})
        broken["attempt_chain_hash"] = \
            broken["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(broken)])
        self.assertIn("attempt_chain_mismatch",
                      self._codes(out))
        # Unknown field + wrong kind named, never laundered.
        weird = self._rehashed(
            receipt, kind="world-elsewhere/1",
            surprise=True)
        out = self._audit([weird])
        self.assertIn("receipt_kind_mismatch",
                      self._codes(out))
        self.assertIn("unknown_field_present",
                      self._codes(out))

    def test_forged_claims_are_critical(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        receipt = fixture[self.RECEIPT_KEY]
        clean = self._audit([receipt])
        self.assertEqual(clean["verdict"], "clean", clean)
        for changes, code in (
                ({"deployed": True},
                 "deployed_claim_forged"),
                ({"published": True},
                 "published_claim_forged"),
                ({"publish_status": "published"},
                 "publish_status_claim_forged"),
                ({"live": True}, "fixture_as_live"),
                ({"fixed": True}, "ack_as_fixed_claim"),
                ({"signed": True},
                 "forged_authority_claim")):
            out = self._audit(
                [self._rehashed(receipt, **changes)])
            self.assertEqual(out["verdict"], "critical",
                             (changes, out))
            self.assertIn(code, self._codes(out), changes)
            self.assertFalse(out["deployed"])
            self.assertFalse(out["published"])

    def test_dedupe_cooldown_and_forged_exempt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(suppressed["status"], "suppressed")
        out = self._audit([acked[self.RECEIPT_KEY],
                           suppressed[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        # Same dedupe re-delivered inside cooldown without
        # suppression (rehashed) is a violation.
        forged = self._rehashed(
            acked[self.RECEIPT_KEY],
            prior_delivery_hash=
            acked[self.RECEIPT_KEY][self.HASH_KEY],
            delivery_now=3200)
        out = self._audit([acked[self.RECEIPT_KEY], forged])
        self.assertIn("dedupe_cooldown_violation",
                      self._codes(out))
        # Forged fixture_as_live claim is exempt: repeat
        # delivery inside cooldown audits clean...
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")
        out = self._audit([first[self.RECEIPT_KEY],
                           second[self.RECEIPT_KEY]])
        self.assertNotIn("dedupe_cooldown_violation",
                         self._codes(out))
        # ...and suppressing it is itself critical.
        silenced = self._rehashed(
            second[self.RECEIPT_KEY],
            status="suppressed", reason="dedupe_cooldown",
            attempts=[], attempt_chain_hash=None,
            target_statuses=[])
        out = self._audit([first[self.RECEIPT_KEY],
                           silenced])
        self.assertIn("forged_claim_suppressed",
                      self._codes(out))
        self.assertEqual(out["verdict"], "critical")

    def test_ack_nack_partial_dead_letter_completeness(self):
        watch = self._watch_receipt()
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            prior_delivery=dead[self.RECEIPT_KEY],
            delivery_now=3100)
        rung = self._deliver(
            {"kind": "tampered"}, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=partial[self.RECEIPT_KEY],
            delivery_now=3200)
        self.assertEqual(rung["status"], "rung_down")
        out = self._audit([dead[self.RECEIPT_KEY],
                           partial[self.RECEIPT_KEY],
                           rung[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        self.assertEqual(
            out["status_counts"],
            {"dead_letter": 1, "partial": 1,
             "rung_down": 1})
        # Retryable nack with no retry row: incomplete.
        flaky = {"n": 0}

        def sender(env):
            flaky["n"] += 1
            return {"status": "nack", "retryable": True}
        retried = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=3000)
        self.assertEqual(retried["status"], "dead_letter")
        truncated = json.loads(
            json.dumps(retried[self.RECEIPT_KEY]))
        truncated["attempts"] = truncated["attempts"][:1]
        truncated["attempt_chain_hash"] = \
            truncated["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(truncated)])
        self.assertIn("retry_missing", self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))

    def test_empty_secret_path_and_watch_binding(self):
        out = self._audit([])
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipts_"
            "missing", self._codes(out))
        out = world_render(action=self.VERIFY)
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        for poison in ({"label": "token=supersecretvalue"},
                       {"label": "/etc/passwd"}):
            bad = json.loads(json.dumps(receipt))
            bad.update(poison)
            out = self._audit([bad])
            self.assertFalse(out["ok"], poison)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        # Tampered watch riding along: delivery was not
        # rung_down, so the audit names it.
        tampered_watch = json.loads(json.dumps(watch))
        tampered_watch["alert"] = True
        out = self._audit(
            [receipt],
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            tampered_watch)
        self.assertIn("watch_receipt_unverifiable",
                      self._codes(out))
        # Over-cap sequence refused named, never truncated.
        out = self._audit([receipt] * 51)
        self.assertFalse(out["ok"])
        self.assertIn("exceeds", out["error"])

    def test_verify_refuses_forged_audit_receipt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        out = self._audit([acked[self.RECEIPT_KEY]])
        audit_receipt = out[self.AUDIT_KEY]
        forged = json.loads(json.dumps(audit_receipt))
        forged["deployed"] = True
        core = {k: v for k, v in forged.items()
                if k != self.AUDIT_HASH_KEY}
        forged[self.AUDIT_HASH_KEY] = _hash(core)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("deployed_claim_forged",
                      verified["findings"])
        tampered = json.loads(json.dumps(audit_receipt))
        tampered["verdict"] = "critical"
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: tampered})
        self.assertFalse(verified["valid"])
        self.assertTrue(any(
            name.endswith("hash_mismatch")
            for name in verified["findings"]), verified)

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "receipts")["action"],
            self.AUDIT)
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "receipts")["action"],
            self.VERIFY)
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery receipts")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_max_receipts"], 50)
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        # Inapplicable params refuse named.
        out = world_render(
            action=self.DELIVER,
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertFalse(out["ok"])
        out = world_render(
            action=self.AUDIT,
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log"})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="audit gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery receipts",
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertEqual(out["verdict"], "clean", out)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipts=",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.AUDIT_KEY: out[self.AUDIT_KEY],
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for act in (self.AUDIT, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": act}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["deployed"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.AUDIT,
                 self.RECEIPTS_KEY: "[]"},
                {"action": self.VERIFY,
                 self.AUDIT_KEY: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name)
                 for name in ("nomorals.core",
                              "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.AUDIT, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn(self.RECEIPTS_KEY,
                      captured["parameters"])
        self.assertIn(self.AUDIT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: json.dumps(
                [acked[self.RECEIPT_KEY]])})
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(  # noqa: E501
        unittest.TestCase):
    """Delivery audit watch successor: sealed-threshold diff
    over PR #277 delivery-audit receipts, receipt-only."""

    WATCH = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch")
    VERIFY = WATCH + "_verify"
    AUDIT = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit")
    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "deliver")
    CROSS_KEY = ("audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "receipt")
    RECEIPTS_KEY = ("delivery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_delivery_"
                    "receipts")
    DELIVERY_HASH_KEY = ("delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_"
                         "watch_delivery_hash")
    AUDIT_KEY = ("delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_"
                 "audit_receipt")
    AUDIT_HASH_KEY = ("delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_hash")
    PREV_KEY = ("previous_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_receipt")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_"
                 "audit_watch_receipt")
    WATCH_HASH_KEY = ("delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_hash")
    WATCH_PARAM_KEY = ("audit_watch_delivery_audit_"
                       "watch_delivery_audit_watch_"
                       "delivery_audit_watch_delivery_"
                       "audit_watch_receipt")
    THR = ("audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_")

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _cross_watch(self):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered[
                    "delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        watch2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited["delivery_audit_watch_delivery_"
                    "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        daw = watch2["delivery_audit_watch_delivery_"
                     "audit_watch_receipt"]
        delivered2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = delivered2[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipt"]
        audit2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw)
        out = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit2["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_receipt"]

    def _deliver(self, watch, sender, now=3000,
                 prior=None, **spec):
        base = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        base.update(spec)
        out = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: watch},
            delivery_spec=base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=now,
            prior_delivery=prior)
        self.assertTrue(out["ok"], out)
        return out[self.RECEIPT_KEY]

    def _audit_receipt(self, receipts, watch=None):
        out = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: receipts,
               self.CROSS_KEY: watch})
        self.assertTrue(out["ok"], out)
        return out[self.AUDIT_KEY]

    def _clean_audit(self, watch=None):
        watch = watch or self._cross_watch()
        receipt = self._deliver(
            watch, lambda env: {"status": "ack"})
        return self._audit_receipt([receipt], watch), \
            receipt, watch

    def _watch(self, previous=None, current=None,
               receipts=None, **kw):
        kwargs = dict(
            action=self.WATCH,
            **{self.PREV_KEY: previous,
               self.AUDIT_KEY: current,
               self.RECEIPTS_KEY: receipts})
        for short, long in (
                ("label", "label"),
                ("floor", "ack_rate_floor"),
                ("drop", "ack_rate_drop"),
                ("dead", "dead_letter_growth"),
                ("severities", "finding_severities")):
            if short in kw:
                kwargs[self.THR + long] = kw.pop(short)
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(
            action=self.VERIFY,
            **{self.WATCH_PARAM_KEY: receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    @staticmethod
    def _rehash(receipt, hash_key):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != hash_key}
        receipt[hash_key] = kernel._hash(core)
        return receipt

    def test_baseline_no_change_verify_chain(self):
        audit, receipt, cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["primary_event"], "baseline")
        self.assertFalse(out["alert"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        watch = out[self.WATCH_KEY]
        self.assertEqual(
            watch["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch/1")
        self.assertEqual(out["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            out["snapshot"]["dead_letter_count"], 0)
        verified = self._verify(watch)
        self.assertTrue(verified["valid"], verified)
        rew = self._verify(
            watch,
            **{self.AUDIT_KEY: audit,
               self.THR + "label": "nightly"})
        self.assertTrue(rew["valid"], rew)
        self.assertEqual(rew["rewatch_hash"],
                         out[self.WATCH_HASH_KEY])
        chained = self._watch(previous=watch, current=audit,
                              label="nightly")
        self.assertEqual(chained["event_names"],
                         ["no_change"])
        self.assertFalse(chained["spec_changed"])
        changed = self._watch(previous=watch, current=audit,
                              label="other")
        self.assertTrue(changed["spec_changed"])
        from_audit = self._watch(previous=audit,
                                 current=audit)
        self.assertEqual(from_audit["event_names"],
                         ["no_change"])
        fresh = self._watch(
            receipts=[receipt],
            **{self.CROSS_KEY: cross})
        self.assertEqual(fresh["event_names"], ["baseline"])
        self.assertEqual(
            fresh["snapshot"][self.AUDIT_HASH_KEY],
            audit[self.AUDIT_HASH_KEY])

    def test_new_resolved_recovered_and_gating(self):
        audit, receipt, _cross = self._clean_audit()
        forged = json.loads(json.dumps(receipt))
        forged["deployed"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertEqual(bad_audit["verdict"], "critical")
        out = self._watch(previous=audit, current=bad_audit)
        self.assertIn("new_finding", out["event_names"])
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        new = [row for row in out["events"]
               if row["event"] == "new_finding"][0]
        self.assertIn(
            "deployed_claim_forged",
            [row["code"] for row in new["findings"]])
        gated = self._watch(previous=audit,
                            current=bad_audit,
                            severities=["medium"])
        self.assertEqual(gated["event_names"], ["no_change"])
        self.assertTrue(
            gated["events"][0]["below_severity_new"])
        back = self._watch(
            previous=out[self.WATCH_KEY], current=audit)
        self.assertIn("finding_resolved",
                      back["event_names"])
        self.assertIn("recovered", back["event_names"])
        self.assertTrue(back["valid"])

    def test_dead_letter_ack_rate_sealed_thresholds(self):
        cross = self._cross_watch()
        acked = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000)
        dead = self._deliver(
            cross, lambda env: {"status": "fail",
                                "retryable": True},
            now=4000, prior=acked, channel="log",
            target_ref="audit-log", max_attempts=2)
        self.assertEqual(dead["status"], "dead_letter")
        prev = self._audit_receipt([acked])
        current = self._audit_receipt([dead])
        out = self._watch(previous=prev, current=current)
        self.assertIn("dead_letter_growth",
                      out["event_names"])
        self.assertIn("ack_rate_drop", out["event_names"])
        self.assertEqual(out["primary_event"],
                         "dead_letter_growth")
        self.assertTrue(out["alert"])
        mixed = self._audit_receipt([acked, dead])
        calm = self._watch(previous=mixed, current=current,
                           dead=2, drop=0.9)
        self.assertEqual(calm["event_names"], ["no_change"],
                         calm)
        floored = self._watch(previous=mixed,
                              current=current,
                              dead=2, drop=0.9, floor=0.5)
        self.assertIn("ack_rate_drop",
                      floored["event_names"])
        drop_row = [row for row in floored["events"]
                    if row["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop_row["triggers"], ["floor"])
        for kw in ({"floor": 1.5}, {"drop": True},
                   {"dead": 0}, {"dead": 51},
                   {"severities": ["bogus"]},
                   {"severities": "critical,critical"},
                   {"label": "x" * 81}):
            refused = self._watch(current=current, **kw)
            self.assertFalse(refused["ok"], kw)

    def test_fixture_rung_down_recovered_previous(self):
        cross = self._cross_watch()
        fixture = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000,
            channel="log", target_ref="audit-log",
            fixture=True)
        forged = json.loads(json.dumps(fixture))
        forged["live"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertIn(
            "fixture_as_live",
            [row["code"] for row in bad_audit["findings"]])
        out = self._watch(current=bad_audit)
        self.assertEqual(out["primary_event"],
                         "fixture_as_live")
        self.assertEqual(out["severity"], "critical")
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        self.assertFalse(out["live"])
        clean, _receipt, _cross = self._clean_audit(cross)
        base = self._watch(current=clean)
        rung = self._watch(previous=base[self.WATCH_KEY])
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertEqual(rung["status"], "rung_down")
        self.assertFalse(rung["valid"])
        self.assertEqual(rung["snapshot"], base["snapshot"])
        verified = self._verify(rung[self.WATCH_KEY])
        self.assertTrue(verified["valid"], verified)
        back = self._watch(
            previous=rung[self.WATCH_KEY], current=clean)
        self.assertIn("recovered", back["event_names"])
        tampered = json.loads(json.dumps(clean))
        tampered["verdict"] = "critical"
        refused = self._watch(previous=tampered,
                              current=clean)
        self.assertFalse(refused["ok"])
        self.assertIn("hash verification",
                      refused["error"])
        down = self._watch(current=tampered)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertFalse(down["valid"])

    def test_secret_refusals_inapplicable(self):
        audit, receipt, _cross = self._clean_audit()
        secret = "token=" + "supersecretvalue"
        for kw in ({"previous": {"note": secret},
                    "current": audit},
                   {"current": audit, "label": secret},
                   {"current": audit,
                    "label": "/etc/passwd"}):
            refused = self._watch(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("supersecretvalue",
                             json.dumps(refused))
            self.assertNotIn("/etc/passwd",
                             json.dumps(refused))
        both = self._watch(current=audit, receipts=[receipt])
        self.assertFalse(both["ok"])
        prior = self._watch(
            current=audit, prior_delivery=receipt)
        self.assertFalse(prior["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.PREV_KEY: audit})
        self.assertFalse(refused["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])
        watch = self._watch(current=audit)[self.WATCH_KEY]
        refused = self._verify(
            watch, **{self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        audit, _receipt, _cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        watch = out[self.WATCH_KEY]
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(fixed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(
                    event_names=["recovered"]),
                 "event_names_mismatch"),
                (lambda r: r["spec"].update(label="forged"),
                 "spec_seal_mismatch"),
                (lambda r: r.update(alert=True),
                 "alert_mismatch"),
                (lambda r: r.update(surprise=True),
                 "unknown_field_present")):
            forged = json.loads(json.dumps(watch))
            mutate(forged)
            forged = self._rehash(forged,
                                  self.WATCH_HASH_KEY)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])
        forged = json.loads(json.dumps(watch))
        forged["primary_event"] = "recovered"
        verified = self._verify(forged)
        self.assertIn(self.WATCH_HASH_KEY + "_mismatch",
                      verified["findings"])
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])

    def test_wrapper_json_and_ack_rate_unknown(self):
        audit, receipt, cross = self._clean_audit()
        wrapped = self._watch(
            previous={self.AUDIT_KEY: audit},
            current=json.dumps(audit))
        self.assertEqual(wrapped["event_names"],
                         ["no_change"], wrapped)
        watch = wrapped[self.WATCH_KEY]
        verified = self._verify({self.WATCH_KEY: watch})
        self.assertTrue(verified["valid"], verified)
        planned = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: cross},
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_now=5000)
        planned_audit = self._audit_receipt(
            [planned[self.RECEIPT_KEY]])
        out = self._watch(previous=planned_audit,
                          current=planned_audit)
        self.assertEqual(out["event_names"], ["no_change"])
        self.assertIsNone(out["snapshot"]["ack_rate"])
        self.assertTrue(
            out["events"][0]["ack_rate_unknown"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])

    def test_plain_describe_register_endpoint(self):
        phrase = ("watch gallery delivery audit watch "
                  "delivery audit watch delivery audit "
                  "watch delivery audit")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.WATCH)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        self.assertEqual(
            parse_ask("watch gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "receipts")["action"], self.AUDIT)
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(self.WATCH, described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_events"],
            list(kernel
                 .AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))  # noqa: E501
        audit, _receipt, _cross = self._clean_audit()
        out = world_render(
            action="ask", text=phrase,
            **{self.AUDIT_KEY: audit})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_KEY: audit,
                    self.THR + "label": "nightly",
                    self.THR + "ack_rate_floor": 0.5,
                    self.THR + "dead_letter_growth": 2}))
        self.assertEqual(status, 200)
        watched = json.loads(payload)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertFalse(watched["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.WATCH_PARAM_KEY:
                        watched[self.WATCH_KEY],
                    self.AUDIT_KEY: audit}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for action in (self.WATCH, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["published"])
        for query in (
                {"action": self.WATCH,
                 self.PREV_KEY: "{}"},
                {"action": self.VERIFY,
                 self.WATCH_PARAM_KEY: "{}"},
                {"action": self.WATCH,
                 self.THR + "label": "nightly"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.WATCH, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (self.PREV_KEY, self.WATCH_PARAM_KEY,
                      self.THR + "label"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.WATCH,
            **{self.AUDIT_KEY: json.dumps(audit),
               self.THR + "label": "nightly"})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery successor: deliver the
    hash-verified PR288 audit-watch receipt through an
    injected sender only; tool/endpoint plan-only."""

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_"
               "deliver")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_"
              "delivery_verify")
    WATCH_PARAM = ("audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_receipt")
    HASH_KEY = ("delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_hash")
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        gallery = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(gallery["ok"], gallery)
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec=dict(self.SPEC),
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered[
                    "delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        watch2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited["delivery_audit_watch_delivery_"
                    "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        daw = watch2["delivery_audit_watch_delivery_"
                     "audit_watch_receipt"]
        delivered2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw,
            delivery_spec=dict(self.SPEC),
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = delivered2[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipt"]
        audit2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw)
        cross = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit2["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(cross["ok"], cross)
        cross_watch = cross[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_receipt"]
        spec = dict(self.SPEC)
        if fixture_live:
            spec["fixture"] = True
        delivered3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_deliver",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch,
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2500)
        self.assertEqual(delivered3["status"], "acked",
                         delivered3)
        receipt3 = delivered3[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "receipt"]
        if fixture_live:
            receipt3 = json.loads(json.dumps(receipt3))
            receipt3["live"] = True
            hash_key = ("delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_hash")
            core = {k: v for k, v in receipt3.items()
                    if k != hash_key}
            receipt3[hash_key] = _hash(core)
        audit3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt3],
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch)
        self.assertTrue(audit3["ok"], audit3)
        out = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit3["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_receipt"]

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(action=self.VERIFY)
        kwargs[self.RECEIPT_KEY] = receipt
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_planned_acked_verify_cross_bound(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        self.assertTrue(planned["ok"], planned)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["reason"],
                         "not_authorized")
        self.assertEqual(
            planned["classification"]["events"],
            ["baseline"])
        self.assertNotIn("oncall-primary",
                         json.dumps(planned))
        self.assertFalse(planned["live"])
        self.assertFalse(planned["deployed"])
        self.assertFalse(planned["published"])
        seen = []
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: seen.append(env)
            or {"status": "ack", "ack_ref": "ack-1"},
            delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["ack_is_not_fixed"])
        self.assertFalse(seen[0]["deployed"])
        self.assertFalse(seen[0]["published"])
        receipt = acked[self.RECEIPT_KEY]
        self.assertEqual(
            receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery/1")
        verified = self._verify(
            receipt, **{self.WATCH_PARAM: watch})
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        wrapped = self._verify(acked)
        self.assertTrue(wrapped["valid"], wrapped)

    def test_tampered_watch_rung_down_prior_carried(self):
        watch = self._watch_receipt()
        prior = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        calls = []
        out = self._deliver(
            tampered, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=prior, delivery_now=3100)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        self.assertEqual(
            out[self.RECEIPT_KEY]
            ["carried_prior_delivery_hash"],
            prior[self.HASH_KEY])
        self.assertTrue(
            self._verify(out[self.RECEIPT_KEY])["valid"])
        missing = self._deliver(
            None, delivery_authorize=True,
            delivery_sender=lambda e: {"status": "ack"})
        self.assertEqual(missing["status"], "rung_down")

    def test_strict_authorize_spec_secret_refusal(self):
        watch = self._watch_receipt()
        for bad in ("yes", 1, []):
            self.assertFalse(self._deliver(
                watch, delivery_authorize=bad)["ok"], bad)
        out = self._deliver(
            watch, delivery_spec={
                "channel": "smoke-signal",
                "target_ref": "oncall-primary"})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        secret = "token=supersecretvalue"
        for spec in ({"channel": "log",
                      "target_ref": secret},
                     {"channel": "log",
                      "target_ref": "audit-log",
                      "label": secret},
                     {"channel": "log",
                      "target_ref": "/etc/passwd"}):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"], spec)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        forged = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        forged = json.loads(json.dumps(forged))
        forged["status"] = "acked"
        out = self._deliver(watch, prior_delivery=forged)
        self.assertFalse(out["ok"])
        self.assertIn("hash verification", out["error"])

    def test_severity_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        calls = []
        gated = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            delivery_spec={**self.SPEC,
                           "min_severity": "high"},
            delivery_now=3000)
        self.assertEqual(gated["status"], "suppressed")
        self.assertEqual(gated["reason"],
                         "below_min_severity")
        self.assertEqual(calls, [])
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        again = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(again["status"], "suppressed")
        self.assertEqual(again["reason"],
                         "dedupe_cooldown")
        self.assertEqual(calls, [])
        later = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(later["status"], "acked")
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        self.assertEqual(first["status"], "acked",
                         first)
        self.assertTrue(
            first[self.RECEIPT_KEY]
            ["forged_dedupe_exempt"])
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")

    def test_retry_partial_dead_letter_fixture(self):
        watch = self._watch_receipt()
        no_sender = self._deliver(
            watch, delivery_authorize=True,
            delivery_now=3000)
        self.assertEqual(no_sender["status"], "rung_down")
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected")
        attempts = {"n": 0}

        def flaky(env):
            attempts["n"] += 1
            if attempts["n"] < 3:
                return {"status": "nack",
                        "retryable": True}
            return {"status": "ack"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(acked["attempts"]), 3)
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        self.assertEqual(dead["status"], "dead_letter")
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            delivery_now=3000)
        self.assertEqual(partial["status"], "partial")
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        self.assertEqual(fixture["status"], "acked")
        self.assertEqual(fixture["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(fixture["fixture"])
        self.assertFalse(fixture["live"])
        for out in (acked, dead, partial, fixture):
            self.assertTrue(self._verify(
                out[self.RECEIPT_KEY])["valid"], out)

    def test_verify_forgery_plain_register_endpoint(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(live=True),
                lambda r: r.update(fixed=True),
                lambda r: r["attempts"][0].update(
                    outcome="nacked"),
                lambda r: r["spec"].update(
                    min_severity="critical")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != self.HASH_KEY}
            forged[self.HASH_KEY] = _hash(core)
            self.assertFalse(
                self._verify(forged)["valid"], forged)
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        self.assertFalse(self._verify(
            receipt, **{self.WATCH_PARAM: tampered}
        )["valid"])
        # Plain words: longest phrase wins, shorter
        # predecessor phrases still route to themselves.
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch")["action"],
            self.DELIVER)
        self.assertEqual(parse_ask(
            "verify gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery")["action"],
            self.VERIFY)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch "
            "delivery audit watch delivery audit "
            "watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_deliver")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_channels"],
            ["webhook", "email", "chat", "log", "pager"])
        out = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch",
            **{self.RECEIPT_KEY: {}})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="deliver gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch",
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "min_severity": "info"},
            **{self.WATCH_PARAM: watch})
        self.assertEqual(out["status"], "planned")
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.RECEIPT_KEY + "=", endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.DELIVER,
                self.WATCH_PARAM: watch,
                "delivery_spec": {
                    "channel": "log",
                    "target_ref": "audit-log",
                    "min_severity": "info"},
                "delivery_authorize": True}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "no_sender_injected")
        self.assertFalse(out["published"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.VERIFY,
                self.RECEIPT_KEY: out[self.RECEIPT_KEY],
                self.WATCH_PARAM: watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("GET", {"action": self.VERIFY}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in ({"action": self.DELIVER},
                      {"action": self.VERIFY,
                       self.RECEIPT_KEY: "{}"},
                      {"action": self.DELIVER,
                       self.WATCH_PARAM: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch,
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.DELIVER, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        self.assertIn(self.RECEIPT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.DELIVER,
            delivery_spec=json.dumps({
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info"}),
            delivery_authorize=True,
            **{self.WATCH_PARAM: json.dumps(watch)})
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["published"])



class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery-audit-watch
    delivery-audit-watch delivery audit successor: read-only
    audit over PR #301 delivery receipts, hash chains and
    expected envelopes re-derived, no sender called."""

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_deliver")
    AUDIT = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_"
             "delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_"
              "delivery_audit_verify")
    WATCH_PARAM = ("audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "receipt")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_"
                 "audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_receipt")
    HASH_KEY = ("delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_hash")
    RECEIPTS_KEY = ("delivery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_receipts")
    AUDIT_KEY = ("delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_receipt")
    AUDIT_HASH_KEY = ("delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_hash")
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        gallery = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(gallery["ok"], gallery)
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec=dict(self.SPEC),
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered[
                    "delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        watch2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited["delivery_audit_watch_delivery_"
                    "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        daw = watch2["delivery_audit_watch_delivery_"
                     "audit_watch_receipt"]
        delivered2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw,
            delivery_spec=dict(self.SPEC),
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = delivered2[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipt"]
        audit2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw)
        cross = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit2["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(cross["ok"], cross)
        cross_watch = cross[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_receipt"]
        spec = dict(self.SPEC)
        if fixture_live:
            spec["fixture"] = True
        delivered3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_deliver",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch,
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2500)
        self.assertEqual(delivered3["status"], "acked",
                         delivered3)
        receipt3 = delivered3[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "receipt"]
        if fixture_live:
            receipt3 = json.loads(json.dumps(receipt3))
            receipt3["live"] = True
            hash_key = ("delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_"
                        "watch_delivery_hash")
            core = {k: v for k, v in receipt3.items()
                    if k != hash_key}
            receipt3[hash_key] = _hash(core)
        audit3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt3],
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch)
        self.assertTrue(audit3["ok"], audit3)
        out = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit3["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        return out["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_receipt"]

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _audit(self, receipts, **kw):
        kwargs = dict(action=self.AUDIT,
                      **{self.RECEIPTS_KEY: receipts})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _codes(self, out):
        return [row["code"] for row in out["findings"]]

    def _rehashed(self, receipt, **changes):
        forged = json.loads(json.dumps(receipt))
        forged.update(changes)
        core = {k: v for k, v in forged.items()
                if k != self.HASH_KEY}
        forged[self.HASH_KEY] = _hash(core)
        return forged

    def test_clean_sequence_envelopes_verify_reaudit(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "ack", "ack_ref": "ack-1"},
            prior_delivery=planned[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(acked["status"], "acked")
        receipts = [planned[self.RECEIPT_KEY],
                    acked[self.RECEIPT_KEY]]
        out = self._audit(
            receipts,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertTrue(out["valid"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["receipts_checked"], 2)
        self.assertEqual(out["attempts_checked"], 1)
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        self.assertNotIn("oncall-primary", json.dumps(out))
        audit_receipt = out[self.AUDIT_KEY]
        self.assertEqual(
            audit_receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-"
            "audit/1")
        envelopes = out["expected_envelopes"]
        self.assertEqual(len(envelopes), 2)
        self.assertEqual(
            len(envelopes[1]["envelope_hashes"]), 1)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: audit_receipt,
               self.RECEIPTS_KEY: receipts},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        # Wrapper form re-audits too.
        wrapped = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: {
                self.AUDIT_KEY: audit_receipt,
                self.RECEIPTS_KEY: receipts}},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(wrapped["valid"], wrapped)
        # JSON text receipts audit identically.
        again = self._audit(json.dumps(receipts))
        self.assertEqual(again["verdict"], "clean", again)

    def test_tamper_and_rehashed_forgery_findings(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(receipt))
        tampered["status"] = "partial"
        out = self._audit([tampered])
        self.assertIn("delivery_hash_mismatch",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        self.assertFalse(out["valid"])
        # Rehashed forgery: hash passes, re-derivation bites.
        forged = self._rehashed(receipt, status="partial")
        out = self._audit([forged])
        self.assertNotIn("delivery_hash_mismatch",
                         self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))
        # Broken attempt chain, rehashed at receipt level.
        broken = json.loads(json.dumps(receipt))
        broken["attempts"][0]["prev_attempt_hash"] = \
            "0" * 64
        broken["attempts"][0]["attempt_hash"] = _hash(
            {k: v for k, v in broken["attempts"][0].items()
             if k != "attempt_hash"})
        broken["attempt_chain_hash"] = \
            broken["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(broken)])
        self.assertIn("attempt_chain_mismatch",
                      self._codes(out))
        # Unknown field + wrong kind named, never laundered.
        weird = self._rehashed(
            receipt, kind="world-elsewhere/1",
            surprise=True)
        out = self._audit([weird])
        self.assertIn("receipt_kind_mismatch",
                      self._codes(out))
        self.assertIn("unknown_field_present",
                      self._codes(out))

    def test_forged_claims_are_critical(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        receipt = fixture[self.RECEIPT_KEY]
        clean = self._audit([receipt])
        self.assertEqual(clean["verdict"], "clean", clean)
        for changes, code in (
                ({"deployed": True},
                 "deployed_claim_forged"),
                ({"published": True},
                 "published_claim_forged"),
                ({"publish_status": "published"},
                 "publish_status_claim_forged"),
                ({"live": True}, "fixture_as_live"),
                ({"fixed": True}, "ack_as_fixed_claim"),
                ({"signed": True},
                 "forged_authority_claim")):
            out = self._audit(
                [self._rehashed(receipt, **changes)])
            self.assertEqual(out["verdict"], "critical",
                             (changes, out))
            self.assertIn(code, self._codes(out), changes)
            self.assertFalse(out["deployed"])
            self.assertFalse(out["published"])

    def test_dedupe_cooldown_and_forged_exempt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(suppressed["status"], "suppressed")
        out = self._audit([acked[self.RECEIPT_KEY],
                           suppressed[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        # Same dedupe re-delivered inside cooldown without
        # suppression (rehashed) is a violation.
        forged = self._rehashed(
            acked[self.RECEIPT_KEY],
            prior_delivery_hash=
            acked[self.RECEIPT_KEY][self.HASH_KEY],
            delivery_now=3200)
        out = self._audit([acked[self.RECEIPT_KEY], forged])
        self.assertIn("dedupe_cooldown_violation",
                      self._codes(out))
        # Forged fixture_as_live claim is exempt: repeat
        # delivery inside cooldown audits clean...
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")
        out = self._audit([first[self.RECEIPT_KEY],
                           second[self.RECEIPT_KEY]])
        self.assertNotIn("dedupe_cooldown_violation",
                         self._codes(out))
        # ...and suppressing it is itself critical.
        silenced = self._rehashed(
            second[self.RECEIPT_KEY],
            status="suppressed", reason="dedupe_cooldown",
            attempts=[], attempt_chain_hash=None,
            target_statuses=[])
        out = self._audit([first[self.RECEIPT_KEY],
                           silenced])
        self.assertIn("forged_claim_suppressed",
                      self._codes(out))
        self.assertEqual(out["verdict"], "critical")

    def test_ack_nack_partial_dead_letter_completeness(self):
        watch = self._watch_receipt()
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            prior_delivery=dead[self.RECEIPT_KEY],
            delivery_now=3100)
        rung = self._deliver(
            {"kind": "tampered"}, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=partial[self.RECEIPT_KEY],
            delivery_now=3200)
        self.assertEqual(rung["status"], "rung_down")
        out = self._audit([dead[self.RECEIPT_KEY],
                           partial[self.RECEIPT_KEY],
                           rung[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        self.assertEqual(
            out["status_counts"],
            {"dead_letter": 1, "partial": 1,
             "rung_down": 1})
        # Retryable nack with no retry row: incomplete.
        flaky = {"n": 0}

        def sender(env):
            flaky["n"] += 1
            return {"status": "nack", "retryable": True}
        retried = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=3000)
        self.assertEqual(retried["status"], "dead_letter")
        truncated = json.loads(
            json.dumps(retried[self.RECEIPT_KEY]))
        truncated["attempts"] = truncated["attempts"][:1]
        truncated["attempt_chain_hash"] = \
            truncated["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(truncated)])
        self.assertIn("retry_missing", self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))

    def test_empty_secret_path_and_watch_binding(self):
        out = self._audit([])
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_receipts_missing",
            self._codes(out))
        out = world_render(action=self.VERIFY)
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        for poison in ({"label": "token=supersecretvalue"},
                       {"label": "/etc/passwd"}):
            bad = json.loads(json.dumps(receipt))
            bad.update(poison)
            out = self._audit([bad])
            self.assertFalse(out["ok"], poison)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        # Tampered watch riding along: delivery was not
        # rung_down, so the audit names it.
        tampered_watch = json.loads(json.dumps(watch))
        tampered_watch["alert"] = True
        out = self._audit(
            [receipt],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            tampered_watch)
        self.assertIn("watch_receipt_unverifiable",
                      self._codes(out))
        # Over-cap sequence refused named, never truncated.
        out = self._audit([receipt] * 51)
        self.assertFalse(out["ok"])
        self.assertIn("exceeds", out["error"])

    def test_verify_refuses_forged_audit_receipt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        out = self._audit([acked[self.RECEIPT_KEY]])
        audit_receipt = out[self.AUDIT_KEY]
        forged = json.loads(json.dumps(audit_receipt))
        forged["deployed"] = True
        core = {k: v for k, v in forged.items()
                if k != self.AUDIT_HASH_KEY}
        forged[self.AUDIT_HASH_KEY] = _hash(core)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("deployed_claim_forged",
                      verified["findings"])
        tampered = json.loads(json.dumps(audit_receipt))
        tampered["verdict"] = "critical"
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: tampered})
        self.assertFalse(verified["valid"])
        self.assertTrue(any(
            name.endswith("hash_mismatch")
            for name in verified["findings"]), verified)

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch delivery receipts")
            ["action"], self.AUDIT)
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch delivery receipts")
            ["action"], self.VERIFY)
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "receipts")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_max_receipts"], 50)
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        # Inapplicable params refuse named.
        out = world_render(
            action=self.DELIVER,
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertFalse(out["ok"])
        out = world_render(
            action=self.AUDIT,
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log"})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="audit gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "receipts",
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertEqual(out["verdict"], "clean", out)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipts=",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "receipt":
                        watch}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.AUDIT_KEY: out[self.AUDIT_KEY],
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "receipt":
                        watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for act in (self.AUDIT, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": act}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["deployed"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.AUDIT,
                 self.RECEIPTS_KEY: "[]"},
                {"action": self.VERIFY,
                 self.AUDIT_KEY: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name)
                 for name in ("nomorals.core",
                              "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.AUDIT, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn(self.RECEIPTS_KEY,
                      captured["parameters"])
        self.assertIn(self.AUDIT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: json.dumps(
                [acked[self.RECEIPT_KEY]])})
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(  # noqa: E501
        unittest.TestCase):
    """Delivery audit watch successor: sealed-threshold diff
    over PR #317 delivery-audit receipts, receipt-only."""

    WATCH = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch")
    VERIFY = WATCH + "_verify"
    AUDIT = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit")
    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_deliver")
    CROSS_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_receipt")
    RECEIPTS_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_receipts")
    DELIVERY_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_hash")
    AUDIT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_receipt")
    AUDIT_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_hash")
    PREV_KEY = ("previous_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_receipt")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_receipt")
    WATCH_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_hash")
    WATCH_PARAM_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_receipt")
    THR = ("audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_")

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _cross_watch(self):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered[
                    "delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        watch2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited["delivery_audit_watch_delivery_"
                    "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        daw = watch2["delivery_audit_watch_delivery_"
                     "audit_watch_receipt"]
        delivered2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = delivered2[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipt"]
        audit2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw)
        out = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit2["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        cross_watch = out[
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_"
            "watch_receipt"]
        delivered3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_deliver",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2500)
        self.assertEqual(delivered3["status"], "acked",
                         delivered3)
        receipt3 = delivered3[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "receipt"]
        audit3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            [receipt3],
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch)
        self.assertTrue(audit3["ok"], audit3)
        out2 = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=  # noqa: E501
            audit3["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=  # noqa: E501
            "nightly")
        self.assertTrue(out2["ok"], out2)
        return out2["delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_receipt"]

    def _deliver(self, watch, sender, now=3000,
                 prior=None, **spec):
        base = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        base.update(spec)
        out = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: watch},
            delivery_spec=base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=now,
            prior_delivery=prior)
        self.assertTrue(out["ok"], out)
        return out[self.RECEIPT_KEY]

    def _audit_receipt(self, receipts, watch=None):
        out = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: receipts,
               self.CROSS_KEY: watch})
        self.assertTrue(out["ok"], out)
        return out[self.AUDIT_KEY]

    def _clean_audit(self, watch=None):
        watch = watch or self._cross_watch()
        receipt = self._deliver(
            watch, lambda env: {"status": "ack"})
        return self._audit_receipt([receipt], watch), \
            receipt, watch

    def _watch(self, previous=None, current=None,
               receipts=None, **kw):
        kwargs = dict(
            action=self.WATCH,
            **{self.PREV_KEY: previous,
               self.AUDIT_KEY: current,
               self.RECEIPTS_KEY: receipts})
        for short, long in (
                ("label", "label"),
                ("floor", "ack_rate_floor"),
                ("drop", "ack_rate_drop"),
                ("dead", "dead_letter_growth"),
                ("severities", "finding_severities")):
            if short in kw:
                kwargs[self.THR + long] = kw.pop(short)
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(
            action=self.VERIFY,
            **{self.WATCH_PARAM_KEY: receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    @staticmethod
    def _rehash(receipt, hash_key):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != hash_key}
        receipt[hash_key] = kernel._hash(core)
        return receipt

    def test_baseline_no_change_verify_chain(self):
        audit, receipt, cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["primary_event"], "baseline")
        self.assertFalse(out["alert"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        watch = out[self.WATCH_KEY]
        self.assertEqual(
            watch["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch/1")
        self.assertEqual(out["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            out["snapshot"]["dead_letter_count"], 0)
        verified = self._verify(watch)
        self.assertTrue(verified["valid"], verified)
        rew = self._verify(
            watch,
            **{self.AUDIT_KEY: audit,
               self.THR + "label": "nightly"})
        self.assertTrue(rew["valid"], rew)
        self.assertEqual(rew["rewatch_hash"],
                         out[self.WATCH_HASH_KEY])
        chained = self._watch(previous=watch, current=audit,
                              label="nightly")
        self.assertEqual(chained["event_names"],
                         ["no_change"])
        self.assertFalse(chained["spec_changed"])
        changed = self._watch(previous=watch, current=audit,
                              label="other")
        self.assertTrue(changed["spec_changed"])
        from_audit = self._watch(previous=audit,
                                 current=audit)
        self.assertEqual(from_audit["event_names"],
                         ["no_change"])
        fresh = self._watch(
            receipts=[receipt],
            **{self.CROSS_KEY: cross})
        self.assertEqual(fresh["event_names"], ["baseline"])
        self.assertEqual(
            fresh["snapshot"][self.AUDIT_HASH_KEY],
            audit[self.AUDIT_HASH_KEY])

    def test_new_resolved_recovered_and_gating(self):
        audit, receipt, _cross = self._clean_audit()
        forged = json.loads(json.dumps(receipt))
        forged["deployed"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertEqual(bad_audit["verdict"], "critical")
        out = self._watch(previous=audit, current=bad_audit)
        self.assertIn("new_finding", out["event_names"])
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        new = [row for row in out["events"]
               if row["event"] == "new_finding"][0]
        self.assertIn(
            "deployed_claim_forged",
            [row["code"] for row in new["findings"]])
        gated = self._watch(previous=audit,
                            current=bad_audit,
                            severities=["medium"])
        self.assertEqual(gated["event_names"], ["no_change"])
        self.assertTrue(
            gated["events"][0]["below_severity_new"])
        back = self._watch(
            previous=out[self.WATCH_KEY], current=audit)
        self.assertIn("finding_resolved",
                      back["event_names"])
        self.assertIn("recovered", back["event_names"])
        self.assertTrue(back["valid"])

    def test_dead_letter_ack_rate_sealed_thresholds(self):
        cross = self._cross_watch()
        acked = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000)
        dead = self._deliver(
            cross, lambda env: {"status": "fail",
                                "retryable": True},
            now=4000, prior=acked, channel="log",
            target_ref="audit-log", max_attempts=2)
        self.assertEqual(dead["status"], "dead_letter")
        prev = self._audit_receipt([acked])
        current = self._audit_receipt([dead])
        out = self._watch(previous=prev, current=current)
        self.assertIn("dead_letter_growth",
                      out["event_names"])
        self.assertIn("ack_rate_drop", out["event_names"])
        self.assertEqual(out["primary_event"],
                         "dead_letter_growth")
        self.assertTrue(out["alert"])
        mixed = self._audit_receipt([acked, dead])
        calm = self._watch(previous=mixed, current=current,
                           dead=2, drop=0.9)
        self.assertEqual(calm["event_names"], ["no_change"],
                         calm)
        floored = self._watch(previous=mixed,
                              current=current,
                              dead=2, drop=0.9, floor=0.5)
        self.assertIn("ack_rate_drop",
                      floored["event_names"])
        drop_row = [row for row in floored["events"]
                    if row["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop_row["triggers"], ["floor"])
        for kw in ({"floor": 1.5}, {"drop": True},
                   {"dead": 0}, {"dead": 51},
                   {"severities": ["bogus"]},
                   {"severities": "critical,critical"},
                   {"label": "x" * 81}):
            refused = self._watch(current=current, **kw)
            self.assertFalse(refused["ok"], kw)

    def test_fixture_rung_down_recovered_previous(self):
        cross = self._cross_watch()
        fixture = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000,
            channel="log", target_ref="audit-log",
            fixture=True)
        forged = json.loads(json.dumps(fixture))
        forged["live"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertIn(
            "fixture_as_live",
            [row["code"] for row in bad_audit["findings"]])
        out = self._watch(current=bad_audit)
        self.assertEqual(out["primary_event"],
                         "fixture_as_live")
        self.assertEqual(out["severity"], "critical")
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        self.assertFalse(out["live"])
        clean, _receipt, _cross = self._clean_audit(cross)
        base = self._watch(current=clean)
        rung = self._watch(previous=base[self.WATCH_KEY])
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertEqual(rung["status"], "rung_down")
        self.assertFalse(rung["valid"])
        self.assertEqual(rung["snapshot"], base["snapshot"])
        verified = self._verify(rung[self.WATCH_KEY])
        self.assertTrue(verified["valid"], verified)
        back = self._watch(
            previous=rung[self.WATCH_KEY], current=clean)
        self.assertIn("recovered", back["event_names"])
        tampered = json.loads(json.dumps(clean))
        tampered["verdict"] = "critical"
        refused = self._watch(previous=tampered,
                              current=clean)
        self.assertFalse(refused["ok"])
        self.assertIn("hash verification",
                      refused["error"])
        down = self._watch(current=tampered)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertFalse(down["valid"])

    def test_secret_refusals_inapplicable(self):
        audit, receipt, _cross = self._clean_audit()
        secret = "token=" + "supersecretvalue"
        for kw in ({"previous": {"note": secret},
                    "current": audit},
                   {"current": audit, "label": secret},
                   {"current": audit,
                    "label": "/etc/passwd"}):
            refused = self._watch(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("supersecretvalue",
                             json.dumps(refused))
            self.assertNotIn("/etc/passwd",
                             json.dumps(refused))
        both = self._watch(current=audit, receipts=[receipt])
        self.assertFalse(both["ok"])
        prior = self._watch(
            current=audit, prior_delivery=receipt)
        self.assertFalse(prior["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.PREV_KEY: audit})
        self.assertFalse(refused["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])
        watch = self._watch(current=audit)[self.WATCH_KEY]
        refused = self._verify(
            watch, **{self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        audit, _receipt, _cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        watch = out[self.WATCH_KEY]
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(fixed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(
                    event_names=["recovered"]),
                 "event_names_mismatch"),
                (lambda r: r["spec"].update(label="forged"),
                 "spec_seal_mismatch"),
                (lambda r: r.update(alert=True),
                 "alert_mismatch"),
                (lambda r: r.update(surprise=True),
                 "unknown_field_present")):
            forged = json.loads(json.dumps(watch))
            mutate(forged)
            forged = self._rehash(forged,
                                  self.WATCH_HASH_KEY)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])
        forged = json.loads(json.dumps(watch))
        forged["primary_event"] = "recovered"
        verified = self._verify(forged)
        self.assertIn(self.WATCH_HASH_KEY + "_mismatch",
                      verified["findings"])
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])

    def test_wrapper_json_and_ack_rate_unknown(self):
        audit, receipt, cross = self._clean_audit()
        wrapped = self._watch(
            previous={self.AUDIT_KEY: audit},
            current=json.dumps(audit))
        self.assertEqual(wrapped["event_names"],
                         ["no_change"], wrapped)
        watch = wrapped[self.WATCH_KEY]
        verified = self._verify({self.WATCH_KEY: watch})
        self.assertTrue(verified["valid"], verified)
        planned = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: cross},
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_now=5000)
        planned_audit = self._audit_receipt(
            [planned[self.RECEIPT_KEY]])
        out = self._watch(previous=planned_audit,
                          current=planned_audit)
        self.assertEqual(out["event_names"], ["no_change"])
        self.assertIsNone(out["snapshot"]["ack_rate"])
        self.assertTrue(
            out["events"][0]["ack_rate_unknown"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])

    def test_plain_describe_register_endpoint(self):
        phrase = ("watch gallery delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.WATCH)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        self.assertEqual(
            parse_ask("watch gallery delivery audit watch delivery "
                      "audit watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_del"
            "ivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery receipts")["action"], self.AUDIT)
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(self.WATCH, described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_events"],
            list(kernel
                 .AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))  # noqa: E501
        audit, _receipt, _cross = self._clean_audit()
        out = world_render(
            action="ask", text=phrase,
            **{self.AUDIT_KEY: audit})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_KEY: audit,
                    self.THR + "label": "nightly",
                    self.THR + "ack_rate_floor": 0.5,
                    self.THR + "dead_letter_growth": 2}))
        self.assertEqual(status, 200)
        watched = json.loads(payload)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertFalse(watched["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.WATCH_PARAM_KEY:
                        watched[self.WATCH_KEY],
                    self.AUDIT_KEY: audit}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for action in (self.WATCH, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["published"])
        for query in (
                {"action": self.WATCH,
                 self.PREV_KEY: "{}"},
                {"action": self.VERIFY,
                 self.WATCH_PARAM_KEY: "{}"},
                {"action": self.WATCH,
                 self.THR + "label": "nightly"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.WATCH, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (self.PREV_KEY, self.WATCH_PARAM_KEY,
                      self.THR + "label"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.WATCH,
            **{self.AUDIT_KEY: json.dumps(audit),
               self.THR + "label": "nightly"})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery successor: deliver the
    hash-verified PR332 audit-watch receipt through an
    injected sender only; tool/endpoint plan-only."""

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_"
               "delivery_audit_watch_deliver")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_"
              "delivery_audit_watch_"
              "delivery_verify")
    WATCH_PARAM = ("audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_receipt")
    HASH_KEY = ("delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_hash")
    H_DELIVER = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver'
    H_AUDIT = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit'
    H_WATCH = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch'
    H_CROSS_KEY = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'
    H_RECEIPT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt'
    H_RECEIPTS_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts'
    H_HASH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash'
    H_AUDIT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt'
    H_WATCH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'
    H_THR = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_'
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _cross_watch(self):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered[
                    "delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        watch2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited["delivery_audit_watch_delivery_"
                    "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        daw = watch2["delivery_audit_watch_delivery_"
                     "audit_watch_receipt"]
        delivered2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = delivered2[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipt"]
        audit2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw)
        out = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit2["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        cross_watch = out[
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_"
            "watch_receipt"]
        delivered3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_deliver",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2500)
        self.assertEqual(delivered3["status"], "acked",
                         delivered3)
        receipt3 = delivered3[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "receipt"]
        audit3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            [receipt3],
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch)
        self.assertTrue(audit3["ok"], audit3)
        out2 = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=  # noqa: E501
            audit3["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=  # noqa: E501
            "nightly")
        self.assertTrue(out2["ok"], out2)
        return out2["delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_receipt"]

    def _watch_receipt(self, fixture_live=False):
        cross = self._cross_watch()
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered = world_render(
            action=self.H_DELIVER,
            **{self.H_CROSS_KEY: cross},
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        self.assertEqual(delivered["status"], "acked",
                         delivered)
        receipt = delivered[self.H_RECEIPT_KEY]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != self.H_HASH_KEY}
            receipt[self.H_HASH_KEY] = _hash(core)
        audit_out = world_render(
            action=self.H_AUDIT,
            **{self.H_RECEIPTS_KEY: [receipt],
               self.H_CROSS_KEY: cross})
        self.assertTrue(audit_out["ok"], audit_out)
        out = world_render(
            action=self.H_WATCH,
            **{self.H_AUDIT_KEY:
               audit_out[self.H_AUDIT_KEY],
               self.H_THR + "label": "nightly"})
        self.assertTrue(out["ok"], out)
        return out[self.H_WATCH_KEY]


    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(action=self.VERIFY)
        kwargs[self.RECEIPT_KEY] = receipt
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_planned_acked_verify_cross_bound(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        self.assertTrue(planned["ok"], planned)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["reason"],
                         "not_authorized")
        self.assertEqual(
            planned["classification"]["events"],
            ["baseline"])
        self.assertNotIn("oncall-primary",
                         json.dumps(planned))
        self.assertFalse(planned["live"])
        self.assertFalse(planned["deployed"])
        self.assertFalse(planned["published"])
        seen = []
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: seen.append(env)
            or {"status": "ack", "ack_ref": "ack-1"},
            delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["ack_is_not_fixed"])
        self.assertFalse(seen[0]["deployed"])
        self.assertFalse(seen[0]["published"])
        receipt = acked[self.RECEIPT_KEY]
        self.assertEqual(
            receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery/1")
        verified = self._verify(
            receipt, **{self.WATCH_PARAM: watch})
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        wrapped = self._verify(acked)
        self.assertTrue(wrapped["valid"], wrapped)

    def test_tampered_watch_rung_down_prior_carried(self):
        watch = self._watch_receipt()
        prior = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        calls = []
        out = self._deliver(
            tampered, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=prior, delivery_now=3100)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        self.assertEqual(
            out[self.RECEIPT_KEY]
            ["carried_prior_delivery_hash"],
            prior[self.HASH_KEY])
        self.assertTrue(
            self._verify(out[self.RECEIPT_KEY])["valid"])
        missing = self._deliver(
            None, delivery_authorize=True,
            delivery_sender=lambda e: {"status": "ack"})
        self.assertEqual(missing["status"], "rung_down")

    def test_strict_authorize_spec_secret_refusal(self):
        watch = self._watch_receipt()
        for bad in ("yes", 1, []):
            self.assertFalse(self._deliver(
                watch, delivery_authorize=bad)["ok"], bad)
        out = self._deliver(
            watch, delivery_spec={
                "channel": "smoke-signal",
                "target_ref": "oncall-primary"})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        secret = "token=supersecretvalue"
        for spec in ({"channel": "log",
                      "target_ref": secret},
                     {"channel": "log",
                      "target_ref": "audit-log",
                      "label": secret},
                     {"channel": "log",
                      "target_ref": "/etc/passwd"}):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"], spec)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        forged = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        forged = json.loads(json.dumps(forged))
        forged["status"] = "acked"
        out = self._deliver(watch, prior_delivery=forged)
        self.assertFalse(out["ok"])
        self.assertIn("hash verification", out["error"])

    def test_severity_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        calls = []
        gated = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            delivery_spec={**self.SPEC,
                           "min_severity": "high"},
            delivery_now=3000)
        self.assertEqual(gated["status"], "suppressed")
        self.assertEqual(gated["reason"],
                         "below_min_severity")
        self.assertEqual(calls, [])
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        again = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(again["status"], "suppressed")
        self.assertEqual(again["reason"],
                         "dedupe_cooldown")
        self.assertEqual(calls, [])
        later = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(later["status"], "acked")
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        self.assertEqual(first["status"], "acked",
                         first)
        self.assertTrue(
            first[self.RECEIPT_KEY]
            ["forged_dedupe_exempt"])
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")

    def test_retry_partial_dead_letter_fixture(self):
        watch = self._watch_receipt()
        no_sender = self._deliver(
            watch, delivery_authorize=True,
            delivery_now=3000)
        self.assertEqual(no_sender["status"], "rung_down")
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected")
        attempts = {"n": 0}

        def flaky(env):
            attempts["n"] += 1
            if attempts["n"] < 3:
                return {"status": "nack",
                        "retryable": True}
            return {"status": "ack"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(acked["attempts"]), 3)
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        self.assertEqual(dead["status"], "dead_letter")
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            delivery_now=3000)
        self.assertEqual(partial["status"], "partial")
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        self.assertEqual(fixture["status"], "acked")
        self.assertEqual(fixture["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(fixture["fixture"])
        self.assertFalse(fixture["live"])
        for out in (acked, dead, partial, fixture):
            self.assertTrue(self._verify(
                out[self.RECEIPT_KEY])["valid"], out)

    def test_verify_forgery_plain_register_endpoint(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(live=True),
                lambda r: r.update(fixed=True),
                lambda r: r["attempts"][0].update(
                    outcome="nacked"),
                lambda r: r["spec"].update(
                    min_severity="critical")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != self.HASH_KEY}
            forged[self.HASH_KEY] = _hash(core)
            self.assertFalse(
                self._verify(forged)["valid"], forged)
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        self.assertFalse(self._verify(
            receipt, **{self.WATCH_PARAM: tampered}
        )["valid"])
        # Plain words: longest phrase wins, shorter
        # predecessor phrases still route to themselves.
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit "
            "watch")["action"],
            self.DELIVER)
        self.assertEqual(parse_ask(
            "verify gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit "
            "watch delivery")["action"],
            self.VERIFY)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_deliver")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_channels"],
            ["webhook", "email", "chat", "log", "pager"])
        out = world_render(
            action=self.H_WATCH,
            **{self.RECEIPT_KEY: {}})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="deliver gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch",
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "min_severity": "info"},
            **{self.WATCH_PARAM: watch})
        self.assertEqual(out["status"], "planned")
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.RECEIPT_KEY + "=", endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.DELIVER,
                self.WATCH_PARAM: watch,
                "delivery_spec": {
                    "channel": "log",
                    "target_ref": "audit-log",
                    "min_severity": "info"},
                "delivery_authorize": True}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "no_sender_injected")
        self.assertFalse(out["published"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.VERIFY,
                self.RECEIPT_KEY: out[self.RECEIPT_KEY],
                self.WATCH_PARAM: watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("GET", {"action": self.VERIFY}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in ({"action": self.DELIVER},
                      {"action": self.VERIFY,
                       self.RECEIPT_KEY: "{}"},
                      {"action": self.DELIVER,
                       self.WATCH_PARAM: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch,
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.DELIVER, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        self.assertIn(self.RECEIPT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.DELIVER,
            delivery_spec=json.dumps({
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info"}),
            delivery_authorize=True,
            **{self.WATCH_PARAM: json.dumps(watch)})
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["published"])




class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery-audit-watch
    delivery-audit-watch delivery-audit-watch delivery
    audit successor: read-only audit over PR #345 delivery
    receipts, hash chains and expected envelopes
    re-derived, no sender called."""

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_"
               "delivery_audit_watch_deliver")
    AUDIT = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_verify")
    WATCH_PARAM = ("audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_receipt")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_receipt")
    HASH_KEY = ("delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_hash")
    RECEIPTS_KEY = ("delivery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_receipts")
    AUDIT_KEY = ("delivery_audit_watch_delivery_audit_"
                 "watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_"
                 "delivery_audit_receipt")
    AUDIT_HASH_KEY = ("delivery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_hash")
    H_DELIVER = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver'
    H_AUDIT = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit'
    H_WATCH = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch'
    H_CROSS_KEY = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'
    H_RECEIPT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt'
    H_RECEIPTS_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts'
    H_HASH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash'
    H_AUDIT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt'
    H_WATCH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'
    H_THR = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_'
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _cross_watch(self):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered[
                    "delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        watch2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited["delivery_audit_watch_delivery_"
                    "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        daw = watch2["delivery_audit_watch_delivery_"
                     "audit_watch_receipt"]
        delivered2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = delivered2[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipt"]
        audit2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw)
        out = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit2["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        cross_watch = out[
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_"
            "watch_receipt"]
        delivered3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_deliver",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2500)
        self.assertEqual(delivered3["status"], "acked",
                         delivered3)
        receipt3 = delivered3[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "receipt"]
        audit3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            [receipt3],
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch)
        self.assertTrue(audit3["ok"], audit3)
        out2 = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=  # noqa: E501
            audit3["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=  # noqa: E501
            "nightly")
        self.assertTrue(out2["ok"], out2)
        return out2["delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_receipt"]

    def _watch_receipt(self, fixture_live=False):
        cross = self._cross_watch()
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered = world_render(
            action=self.H_DELIVER,
            **{self.H_CROSS_KEY: cross},
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        self.assertEqual(delivered["status"], "acked",
                         delivered)
        receipt = delivered[self.H_RECEIPT_KEY]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != self.H_HASH_KEY}
            receipt[self.H_HASH_KEY] = _hash(core)
        audit_out = world_render(
            action=self.H_AUDIT,
            **{self.H_RECEIPTS_KEY: [receipt],
               self.H_CROSS_KEY: cross})
        self.assertTrue(audit_out["ok"], audit_out)
        out = world_render(
            action=self.H_WATCH,
            **{self.H_AUDIT_KEY:
               audit_out[self.H_AUDIT_KEY],
               self.H_THR + "label": "nightly"})
        self.assertTrue(out["ok"], out)
        return out[self.H_WATCH_KEY]


    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _audit(self, receipts, **kw):
        kwargs = dict(action=self.AUDIT,
                      **{self.RECEIPTS_KEY: receipts})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _codes(self, out):
        return [row["code"] for row in out["findings"]]

    def _rehashed(self, receipt, **changes):
        forged = json.loads(json.dumps(receipt))
        forged.update(changes)
        core = {k: v for k, v in forged.items()
                if k != self.HASH_KEY}
        forged[self.HASH_KEY] = _hash(core)
        return forged

    def test_clean_sequence_envelopes_verify_reaudit(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "ack", "ack_ref": "ack-1"},
            prior_delivery=planned[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(acked["status"], "acked")
        receipts = [planned[self.RECEIPT_KEY],
                    acked[self.RECEIPT_KEY]]
        out = self._audit(
            receipts,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertTrue(out["valid"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["receipts_checked"], 2)
        self.assertEqual(out["attempts_checked"], 1)
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        self.assertNotIn("oncall-primary", json.dumps(out))
        audit_receipt = out[self.AUDIT_KEY]
        self.assertEqual(
            audit_receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit/1")
        envelopes = out["expected_envelopes"]
        self.assertEqual(len(envelopes), 2)
        self.assertEqual(
            len(envelopes[1]["envelope_hashes"]), 1)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: audit_receipt,
               self.RECEIPTS_KEY: receipts},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        # Wrapper form re-audits too.
        wrapped = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: {
                self.AUDIT_KEY: audit_receipt,
                self.RECEIPTS_KEY: receipts}},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            watch)
        self.assertTrue(wrapped["valid"], wrapped)
        # JSON text receipts audit identically.
        again = self._audit(json.dumps(receipts))
        self.assertEqual(again["verdict"], "clean", again)

    def test_tamper_and_rehashed_forgery_findings(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(receipt))
        tampered["status"] = "partial"
        out = self._audit([tampered])
        self.assertIn("delivery_hash_mismatch",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        self.assertFalse(out["valid"])
        # Rehashed forgery: hash passes, re-derivation bites.
        forged = self._rehashed(receipt, status="partial")
        out = self._audit([forged])
        self.assertNotIn("delivery_hash_mismatch",
                         self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))
        # Broken attempt chain, rehashed at receipt level.
        broken = json.loads(json.dumps(receipt))
        broken["attempts"][0]["prev_attempt_hash"] = \
            "0" * 64
        broken["attempts"][0]["attempt_hash"] = _hash(
            {k: v for k, v in broken["attempts"][0].items()
             if k != "attempt_hash"})
        broken["attempt_chain_hash"] = \
            broken["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(broken)])
        self.assertIn("attempt_chain_mismatch",
                      self._codes(out))
        # Unknown field + wrong kind named, never laundered.
        weird = self._rehashed(
            receipt, kind="world-elsewhere/1",
            surprise=True)
        out = self._audit([weird])
        self.assertIn("receipt_kind_mismatch",
                      self._codes(out))
        self.assertIn("unknown_field_present",
                      self._codes(out))

    def test_forged_claims_are_critical(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        receipt = fixture[self.RECEIPT_KEY]
        clean = self._audit([receipt])
        self.assertEqual(clean["verdict"], "clean", clean)
        for changes, code in (
                ({"deployed": True},
                 "deployed_claim_forged"),
                ({"published": True},
                 "published_claim_forged"),
                ({"publish_status": "published"},
                 "publish_status_claim_forged"),
                ({"live": True}, "fixture_as_live"),
                ({"fixed": True}, "ack_as_fixed_claim"),
                ({"signed": True},
                 "forged_authority_claim")):
            out = self._audit(
                [self._rehashed(receipt, **changes)])
            self.assertEqual(out["verdict"], "critical",
                             (changes, out))
            self.assertIn(code, self._codes(out), changes)
            self.assertFalse(out["deployed"])
            self.assertFalse(out["published"])

    def test_dedupe_cooldown_and_forged_exempt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(suppressed["status"], "suppressed")
        out = self._audit([acked[self.RECEIPT_KEY],
                           suppressed[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        # Same dedupe re-delivered inside cooldown without
        # suppression (rehashed) is a violation.
        forged = self._rehashed(
            acked[self.RECEIPT_KEY],
            prior_delivery_hash=
            acked[self.RECEIPT_KEY][self.HASH_KEY],
            delivery_now=3200)
        out = self._audit([acked[self.RECEIPT_KEY], forged])
        self.assertIn("dedupe_cooldown_violation",
                      self._codes(out))
        # Forged fixture_as_live claim is exempt: repeat
        # delivery inside cooldown audits clean...
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")
        out = self._audit([first[self.RECEIPT_KEY],
                           second[self.RECEIPT_KEY]])
        self.assertNotIn("dedupe_cooldown_violation",
                         self._codes(out))
        # ...and suppressing it is itself critical.
        silenced = self._rehashed(
            second[self.RECEIPT_KEY],
            status="suppressed", reason="dedupe_cooldown",
            attempts=[], attempt_chain_hash=None,
            target_statuses=[])
        out = self._audit([first[self.RECEIPT_KEY],
                           silenced])
        self.assertIn("forged_claim_suppressed",
                      self._codes(out))
        self.assertEqual(out["verdict"], "critical")

    def test_ack_nack_partial_dead_letter_completeness(self):
        watch = self._watch_receipt()
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            prior_delivery=dead[self.RECEIPT_KEY],
            delivery_now=3100)
        rung = self._deliver(
            {"kind": "tampered"}, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=partial[self.RECEIPT_KEY],
            delivery_now=3200)
        self.assertEqual(rung["status"], "rung_down")
        out = self._audit([dead[self.RECEIPT_KEY],
                           partial[self.RECEIPT_KEY],
                           rung[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        self.assertEqual(
            out["status_counts"],
            {"dead_letter": 1, "partial": 1,
             "rung_down": 1})
        # Retryable nack with no retry row: incomplete.
        flaky = {"n": 0}

        def sender(env):
            flaky["n"] += 1
            return {"status": "nack", "retryable": True}
        retried = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=3000)
        self.assertEqual(retried["status"], "dead_letter")
        truncated = json.loads(
            json.dumps(retried[self.RECEIPT_KEY]))
        truncated["attempts"] = truncated["attempts"][:1]
        truncated["attempt_chain_hash"] = \
            truncated["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(truncated)])
        self.assertIn("retry_missing", self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))

    def test_empty_secret_path_and_watch_binding(self):
        out = self._audit([])
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "receipts_missing",
            self._codes(out))
        out = world_render(action=self.VERIFY)
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        for poison in ({"label": "token=supersecretvalue"},
                       {"label": "/etc/passwd"}):
            bad = json.loads(json.dumps(receipt))
            bad.update(poison)
            out = self._audit([bad])
            self.assertFalse(out["ok"], poison)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        # Tampered watch riding along: delivery was not
        # rung_down, so the audit names it.
        tampered_watch = json.loads(json.dumps(watch))
        tampered_watch["alert"] = True
        out = self._audit(
            [receipt],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            tampered_watch)
        self.assertIn("watch_receipt_unverifiable",
                      self._codes(out))
        # Over-cap sequence refused named, never truncated.
        out = self._audit([receipt] * 51)
        self.assertFalse(out["ok"])
        self.assertIn("exceeds", out["error"])

    def test_verify_refuses_forged_audit_receipt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        out = self._audit([acked[self.RECEIPT_KEY]])
        audit_receipt = out[self.AUDIT_KEY]
        forged = json.loads(json.dumps(audit_receipt))
        forged["deployed"] = True
        core = {k: v for k, v in forged.items()
                if k != self.AUDIT_HASH_KEY}
        forged[self.AUDIT_HASH_KEY] = _hash(core)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("deployed_claim_forged",
                      verified["findings"])
        tampered = json.loads(json.dumps(audit_receipt))
        tampered["verdict"] = "critical"
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: tampered})
        self.assertFalse(verified["valid"])
        self.assertTrue(any(
            name.endswith("hash_mismatch")
            for name in verified["findings"]), verified)

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch delivery audit "
                      "watch delivery receipts")
            ["action"], self.AUDIT)
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch delivery audit "
                      "watch delivery receipts")
            ["action"], self.VERIFY)
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch delivery audit "
                      "watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch delivery receipts")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_audit_watch_"
                "delivery_audit_max_receipts"], 50)
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        # Inapplicable params refuse named.
        out = world_render(
            action=self.DELIVER,
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertFalse(out["ok"])
        out = world_render(
            action=self.AUDIT,
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log"})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="audit gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery receipts",
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertEqual(out["verdict"], "clean", out)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_receipts=",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.AUDIT_KEY: out[self.AUDIT_KEY],
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for act in (self.AUDIT, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": act}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["deployed"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.AUDIT,
                 self.RECEIPTS_KEY: "[]"},
                {"action": self.VERIFY,
                 self.AUDIT_KEY: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name)
                 for name in ("nomorals.core",
                              "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.AUDIT, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn(self.RECEIPTS_KEY,
                      captured["parameters"])
        self.assertIn(self.AUDIT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: json.dumps(
                [acked[self.RECEIPT_KEY]])})
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(  # noqa: E501
        unittest.TestCase):
    """Delivery audit watch successor: sealed-threshold diff
    over PR #357 delivery-audit receipts, receipt-only."""

    WATCH = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch")
    VERIFY = WATCH + "_verify"
    AUDIT = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit")
    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "deliver")
    CROSS_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_receipt")
    RECEIPTS_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_receipts")
    DELIVERY_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_hash")
    AUDIT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_receipt")
    AUDIT_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_hash")
    PREV_KEY = ("previous_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_receipt")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "receipt")
    WATCH_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "hash")
    WATCH_PARAM_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_receipt")
    THR = ("audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_")

    H_DELIVER = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver'  # noqa: E501
    H_AUDIT = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit'  # noqa: E501
    H_WATCH = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch'  # noqa: E501
    H_CROSS_KEY = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'  # noqa: E501
    H_RECEIPT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt'  # noqa: E501
    H_RECEIPTS_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts'  # noqa: E501
    H_HASH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash'  # noqa: E501
    H_AUDIT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt'  # noqa: E501
    H_WATCH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'  # noqa: E501
    H_THR = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_'  # noqa: E501

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _cross_watch_base(self):
        gallery = self._gallery()
        watched = world_render(
            action="gallery_audit_watch",
            publish_packet=gallery["publish_packet"],
            gallery_manifest=gallery["gallery_manifest"])
        acked = world_render(
            action="gallery_audit_watch_deliver",
            watch_receipt=watched["watch_receipt"],
            delivery_spec={"channel": "chat",
                           "target_ref": "ops-room",
                           "label": "gallery watch"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1000)
        audit = world_render(
            action="gallery_audit_watch_delivery_audit",
            delivery_receipts=[acked["delivery_receipt"]])
        watch = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch",
            delivery_audit_receipt=
            audit["delivery_audit_receipt"],
            delivery_audit_watch_label="nightly")
        delivered = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_deliver",
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"],
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=1500)
        audited = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            delivery_audit_watch_delivery_receipts=[
                delivered[
                    "delivery_audit_watch_delivery_"
                    "receipt"]],
            delivery_audit_watch_receipt=
            watch["delivery_audit_watch_receipt"])
        watch2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_receipt=
            audited["delivery_audit_watch_delivery_"
                    "audit_receipt"],
            delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        daw = watch2["delivery_audit_watch_delivery_"
                     "audit_watch_receipt"]
        delivered2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_deliver",
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2000)
        receipt = delivered2[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_receipt"]
        audit2 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_receipts=
            [receipt],
            delivery_audit_watch_delivery_audit_watch_receipt=
            daw)
        out = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=
            audit2["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_label=
            "nightly")
        self.assertTrue(out["ok"], out)
        cross_watch = out[
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_"
            "watch_receipt"]
        delivered3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_deliver",
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch,
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=2500)
        self.assertEqual(delivered3["status"], "acked",
                         delivered3)
        receipt3 = delivered3[
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "receipt"]
        audit3 = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=  # noqa: E501
            [receipt3],
            audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=
            cross_watch)
        self.assertTrue(audit3["ok"], audit3)
        out2 = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch",
            delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt=  # noqa: E501
            audit3["delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_"
                   "watch_delivery_audit_receipt"],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label=  # noqa: E501
            "nightly")
        self.assertTrue(out2["ok"], out2)
        return out2["delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_receipt"]

    def _watch_receipt(self, fixture_live=False):
        cross = self._cross_watch_base()
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered = world_render(
            action=self.H_DELIVER,
            **{self.H_CROSS_KEY: cross},
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        self.assertEqual(delivered["status"], "acked",
                         delivered)
        receipt = delivered[self.H_RECEIPT_KEY]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != self.H_HASH_KEY}
            receipt[self.H_HASH_KEY] = _hash(core)
        audit_out = world_render(
            action=self.H_AUDIT,
            **{self.H_RECEIPTS_KEY: [receipt],
               self.H_CROSS_KEY: cross})
        self.assertTrue(audit_out["ok"], audit_out)
        out = world_render(
            action=self.H_WATCH,
            **{self.H_AUDIT_KEY:
               audit_out[self.H_AUDIT_KEY],
               self.H_THR + "label": "nightly"})
        self.assertTrue(out["ok"], out)
        return out[self.H_WATCH_KEY]



    def _cross_watch(self):
        return self._watch_receipt()

    def _deliver(self, watch, sender, now=3000,
                 prior=None, **spec):
        base = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        base.update(spec)
        out = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: watch},
            delivery_spec=base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=now,
            prior_delivery=prior)
        self.assertTrue(out["ok"], out)
        return out[self.RECEIPT_KEY]

    def _audit_receipt(self, receipts, watch=None):
        out = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: receipts,
               self.CROSS_KEY: watch})
        self.assertTrue(out["ok"], out)
        return out[self.AUDIT_KEY]

    def _clean_audit(self, watch=None):
        watch = watch or self._cross_watch()
        receipt = self._deliver(
            watch, lambda env: {"status": "ack"})
        return self._audit_receipt([receipt], watch), \
            receipt, watch

    def _watch(self, previous=None, current=None,
               receipts=None, **kw):
        kwargs = dict(
            action=self.WATCH,
            **{self.PREV_KEY: previous,
               self.AUDIT_KEY: current,
               self.RECEIPTS_KEY: receipts})
        for short, long in (
                ("label", "label"),
                ("floor", "ack_rate_floor"),
                ("drop", "ack_rate_drop"),
                ("dead", "dead_letter_growth"),
                ("severities", "finding_severities")):
            if short in kw:
                kwargs[self.THR + long] = kw.pop(short)
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(
            action=self.VERIFY,
            **{self.WATCH_PARAM_KEY: receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    @staticmethod
    def _rehash(receipt, hash_key):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != hash_key}
        receipt[hash_key] = kernel._hash(core)
        return receipt

    def test_baseline_no_change_verify_chain(self):
        audit, receipt, cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["primary_event"], "baseline")
        self.assertFalse(out["alert"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        watch = out[self.WATCH_KEY]
        self.assertEqual(
            watch["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch/1")
        self.assertEqual(out["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            out["snapshot"]["dead_letter_count"], 0)
        verified = self._verify(watch)
        self.assertTrue(verified["valid"], verified)
        rew = self._verify(
            watch,
            **{self.AUDIT_KEY: audit,
               self.THR + "label": "nightly"})
        self.assertTrue(rew["valid"], rew)
        self.assertEqual(rew["rewatch_hash"],
                         out[self.WATCH_HASH_KEY])
        chained = self._watch(previous=watch, current=audit,
                              label="nightly")
        self.assertEqual(chained["event_names"],
                         ["no_change"])
        self.assertFalse(chained["spec_changed"])
        changed = self._watch(previous=watch, current=audit,
                              label="other")
        self.assertTrue(changed["spec_changed"])
        from_audit = self._watch(previous=audit,
                                 current=audit)
        self.assertEqual(from_audit["event_names"],
                         ["no_change"])
        fresh = self._watch(
            receipts=[receipt],
            **{self.CROSS_KEY: cross})
        self.assertEqual(fresh["event_names"], ["baseline"])
        self.assertEqual(
            fresh["snapshot"][self.AUDIT_HASH_KEY],
            audit[self.AUDIT_HASH_KEY])

    def test_new_resolved_recovered_and_gating(self):
        audit, receipt, _cross = self._clean_audit()
        forged = json.loads(json.dumps(receipt))
        forged["deployed"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertEqual(bad_audit["verdict"], "critical")
        out = self._watch(previous=audit, current=bad_audit)
        self.assertIn("new_finding", out["event_names"])
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        new = [row for row in out["events"]
               if row["event"] == "new_finding"][0]
        self.assertIn(
            "deployed_claim_forged",
            [row["code"] for row in new["findings"]])
        gated = self._watch(previous=audit,
                            current=bad_audit,
                            severities=["medium"])
        self.assertEqual(gated["event_names"], ["no_change"])
        self.assertTrue(
            gated["events"][0]["below_severity_new"])
        back = self._watch(
            previous=out[self.WATCH_KEY], current=audit)
        self.assertIn("finding_resolved",
                      back["event_names"])
        self.assertIn("recovered", back["event_names"])
        self.assertTrue(back["valid"])

    def test_dead_letter_ack_rate_sealed_thresholds(self):
        cross = self._cross_watch()
        acked = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000)
        dead = self._deliver(
            cross, lambda env: {"status": "fail",
                                "retryable": True},
            now=4000, prior=acked, channel="log",
            target_ref="audit-log", max_attempts=2)
        self.assertEqual(dead["status"], "dead_letter")
        prev = self._audit_receipt([acked])
        current = self._audit_receipt([dead])
        out = self._watch(previous=prev, current=current)
        self.assertIn("dead_letter_growth",
                      out["event_names"])
        self.assertIn("ack_rate_drop", out["event_names"])
        self.assertEqual(out["primary_event"],
                         "dead_letter_growth")
        self.assertTrue(out["alert"])
        mixed = self._audit_receipt([acked, dead])
        calm = self._watch(previous=mixed, current=current,
                           dead=2, drop=0.9)
        self.assertEqual(calm["event_names"], ["no_change"],
                         calm)
        floored = self._watch(previous=mixed,
                              current=current,
                              dead=2, drop=0.9, floor=0.5)
        self.assertIn("ack_rate_drop",
                      floored["event_names"])
        drop_row = [row for row in floored["events"]
                    if row["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop_row["triggers"], ["floor"])
        for kw in ({"floor": 1.5}, {"drop": True},
                   {"dead": 0}, {"dead": 51},
                   {"severities": ["bogus"]},
                   {"severities": "critical,critical"},
                   {"label": "x" * 81}):
            refused = self._watch(current=current, **kw)
            self.assertFalse(refused["ok"], kw)

    def test_fixture_rung_down_recovered_previous(self):
        cross = self._cross_watch()
        fixture = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000,
            channel="log", target_ref="audit-log",
            fixture=True)
        forged = json.loads(json.dumps(fixture))
        forged["live"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertIn(
            "fixture_as_live",
            [row["code"] for row in bad_audit["findings"]])
        out = self._watch(current=bad_audit)
        self.assertEqual(out["primary_event"],
                         "fixture_as_live")
        self.assertEqual(out["severity"], "critical")
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        self.assertFalse(out["live"])
        clean, _receipt, _cross = self._clean_audit(cross)
        base = self._watch(current=clean)
        rung = self._watch(previous=base[self.WATCH_KEY])
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertEqual(rung["status"], "rung_down")
        self.assertFalse(rung["valid"])
        self.assertEqual(rung["snapshot"], base["snapshot"])
        verified = self._verify(rung[self.WATCH_KEY])
        self.assertTrue(verified["valid"], verified)
        back = self._watch(
            previous=rung[self.WATCH_KEY], current=clean)
        self.assertIn("recovered", back["event_names"])
        tampered = json.loads(json.dumps(clean))
        tampered["verdict"] = "critical"
        refused = self._watch(previous=tampered,
                              current=clean)
        self.assertFalse(refused["ok"])
        self.assertIn("hash verification",
                      refused["error"])
        down = self._watch(current=tampered)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertFalse(down["valid"])

    def test_secret_refusals_inapplicable(self):
        audit, receipt, _cross = self._clean_audit()
        secret = "token=" + "supersecretvalue"
        for kw in ({"previous": {"note": secret},
                    "current": audit},
                   {"current": audit, "label": secret},
                   {"current": audit,
                    "label": "/etc/passwd"}):
            refused = self._watch(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("supersecretvalue",
                             json.dumps(refused))
            self.assertNotIn("/etc/passwd",
                             json.dumps(refused))
        both = self._watch(current=audit, receipts=[receipt])
        self.assertFalse(both["ok"])
        prior = self._watch(
            current=audit, prior_delivery=receipt)
        self.assertFalse(prior["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.PREV_KEY: audit})
        self.assertFalse(refused["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])
        watch = self._watch(current=audit)[self.WATCH_KEY]
        refused = self._verify(
            watch, **{self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        audit, _receipt, _cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        watch = out[self.WATCH_KEY]
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(fixed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(
                    event_names=["recovered"]),
                 "event_names_mismatch"),
                (lambda r: r["spec"].update(label="forged"),
                 "spec_seal_mismatch"),
                (lambda r: r.update(alert=True),
                 "alert_mismatch"),
                (lambda r: r.update(surprise=True),
                 "unknown_field_present")):
            forged = json.loads(json.dumps(watch))
            mutate(forged)
            forged = self._rehash(forged,
                                  self.WATCH_HASH_KEY)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])
        forged = json.loads(json.dumps(watch))
        forged["primary_event"] = "recovered"
        verified = self._verify(forged)
        self.assertIn(self.WATCH_HASH_KEY + "_mismatch",
                      verified["findings"])
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])

    def test_wrapper_json_and_ack_rate_unknown(self):
        audit, receipt, cross = self._clean_audit()
        wrapped = self._watch(
            previous={self.AUDIT_KEY: audit},
            current=json.dumps(audit))
        self.assertEqual(wrapped["event_names"],
                         ["no_change"], wrapped)
        watch = wrapped[self.WATCH_KEY]
        verified = self._verify({self.WATCH_KEY: watch})
        self.assertTrue(verified["valid"], verified)
        planned = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: cross},
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_now=5000)
        planned_audit = self._audit_receipt(
            [planned[self.RECEIPT_KEY]])
        out = self._watch(previous=planned_audit,
                          current=planned_audit)
        self.assertEqual(out["event_names"], ["no_change"])
        self.assertIsNone(out["snapshot"]["ack_rate"])
        self.assertTrue(
            out["events"][0]["ack_rate_unknown"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])

    def test_plain_describe_register_endpoint(self):
        phrase = ("watch gallery delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.WATCH)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        self.assertEqual(
            parse_ask("watch gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "receipts")["action"], self.AUDIT)
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(self.WATCH, described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "events"],
            list(kernel
                 .AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))  # noqa: E501
        audit, _receipt, _cross = self._clean_audit()
        out = world_render(
            action="ask", text=phrase,
            **{self.AUDIT_KEY: audit})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_KEY: audit,
                    self.THR + "label": "nightly",
                    self.THR + "ack_rate_floor": 0.5,
                    self.THR + "dead_letter_growth": 2}))
        self.assertEqual(status, 200)
        watched = json.loads(payload)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertFalse(watched["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.WATCH_PARAM_KEY:
                        watched[self.WATCH_KEY],
                    self.AUDIT_KEY: audit}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for action in (self.WATCH, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["published"])
        for query in (
                {"action": self.WATCH,
                 self.PREV_KEY: "{}"},
                {"action": self.VERIFY,
                 self.WATCH_PARAM_KEY: "{}"},
                {"action": self.WATCH,
                 self.THR + "label": "nightly"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.WATCH, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (self.PREV_KEY, self.WATCH_PARAM_KEY,
                      self.THR + "label"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.WATCH,
            **{self.AUDIT_KEY: json.dumps(audit),
               self.THR + "label": "nightly"})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery successor: deliver the
    hash-verified PR388 audit-watch receipt through an
    injected sender only; tool/endpoint plan-only."""

    DELIVER = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver'  # noqa: E501
    VERIFY = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify'  # noqa: E501
    WATCH_PARAM = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'  # noqa: E501
    RECEIPT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt'  # noqa: E501
    HASH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash'  # noqa: E501
    H_DELIVER = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver'  # noqa: E501
    H_AUDIT = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit'  # noqa: E501
    H_WATCH = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch'  # noqa: E501
    H_CROSS_KEY = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'  # noqa: E501
    H_RECEIPT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt'  # noqa: E501
    H_RECEIPTS_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts'  # noqa: E501
    H_HASH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash'  # noqa: E501
    H_AUDIT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt'  # noqa: E501
    H_WATCH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'  # noqa: E501
    H_THR = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_'  # noqa: E501
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        # PR332 watch via the predecessor delivery class
        # helper, then PR345 deliver -> PR357 audit ->
        # PR388 watch, all through public actions.
        cross = TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt()  # noqa: E501
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered = world_render(
            action=self.H_DELIVER,
            **{self.H_CROSS_KEY: cross},
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        self.assertEqual(delivered["status"], "acked",
                         delivered)
        receipt = delivered[self.H_RECEIPT_KEY]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != self.H_HASH_KEY}
            receipt[self.H_HASH_KEY] = _hash(core)
        audit_out = world_render(
            action=self.H_AUDIT,
            **{self.H_RECEIPTS_KEY: [receipt],
               self.H_CROSS_KEY: cross})
        self.assertTrue(audit_out["ok"], audit_out)
        out = world_render(
            action=self.H_WATCH,
            **{self.H_AUDIT_KEY:
               audit_out[self.H_AUDIT_KEY],
               self.H_THR + "label": "nightly"})
        self.assertTrue(out["ok"], out)
        return out[self.H_WATCH_KEY]

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(action=self.VERIFY)
        kwargs[self.RECEIPT_KEY] = receipt
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_planned_acked_verify_cross_bound(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        self.assertTrue(planned["ok"], planned)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["reason"],
                         "not_authorized")
        self.assertEqual(
            planned["classification"]["events"],
            ["baseline"])
        self.assertNotIn("oncall-primary",
                         json.dumps(planned))
        self.assertFalse(planned["live"])
        self.assertFalse(planned["deployed"])
        self.assertFalse(planned["published"])
        seen = []
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: seen.append(env)
            or {"status": "ack", "ack_ref": "ack-1"},
            delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["ack_is_not_fixed"])
        self.assertFalse(seen[0]["deployed"])
        self.assertFalse(seen[0]["published"])
        receipt = acked[self.RECEIPT_KEY]
        self.assertEqual(
            receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery/1")
        verified = self._verify(
            receipt, **{self.WATCH_PARAM: watch})
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        wrapped = self._verify(acked)
        self.assertTrue(wrapped["valid"], wrapped)

    def test_tampered_watch_rung_down_prior_carried(self):
        watch = self._watch_receipt()
        prior = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        calls = []
        out = self._deliver(
            tampered, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=prior, delivery_now=3100)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        self.assertEqual(
            out[self.RECEIPT_KEY]
            ["carried_prior_delivery_hash"],
            prior[self.HASH_KEY])
        self.assertTrue(
            self._verify(out[self.RECEIPT_KEY])["valid"])
        missing = self._deliver(
            None, delivery_authorize=True,
            delivery_sender=lambda e: {"status": "ack"})
        self.assertEqual(missing["status"], "rung_down")

    def test_strict_authorize_spec_secret_refusal(self):
        watch = self._watch_receipt()
        for bad in ("yes", 1, []):
            self.assertFalse(self._deliver(
                watch, delivery_authorize=bad)["ok"], bad)
        out = self._deliver(
            watch, delivery_spec={
                "channel": "smoke-signal",
                "target_ref": "oncall-primary"})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        secret = "token=supersecretvalue"
        for spec in ({"channel": "log",
                      "target_ref": secret},
                     {"channel": "log",
                      "target_ref": "audit-log",
                      "label": secret},
                     {"channel": "log",
                      "target_ref": "/etc/passwd"}):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"], spec)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        forged = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        forged = json.loads(json.dumps(forged))
        forged["status"] = "acked"
        out = self._deliver(watch, prior_delivery=forged)
        self.assertFalse(out["ok"])
        self.assertIn("hash verification", out["error"])

    def test_severity_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        calls = []
        gated = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            delivery_spec={**self.SPEC,
                           "min_severity": "high"},
            delivery_now=3000)
        self.assertEqual(gated["status"], "suppressed")
        self.assertEqual(gated["reason"],
                         "below_min_severity")
        self.assertEqual(calls, [])
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        again = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(again["status"], "suppressed")
        self.assertEqual(again["reason"],
                         "dedupe_cooldown")
        self.assertEqual(calls, [])
        later = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(later["status"], "acked")
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        self.assertEqual(first["status"], "acked",
                         first)
        self.assertTrue(
            first[self.RECEIPT_KEY]
            ["forged_dedupe_exempt"])
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")

    def test_retry_partial_dead_letter_fixture(self):
        watch = self._watch_receipt()
        no_sender = self._deliver(
            watch, delivery_authorize=True,
            delivery_now=3000)
        self.assertEqual(no_sender["status"], "rung_down")
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected")
        attempts = {"n": 0}

        def flaky(env):
            attempts["n"] += 1
            if attempts["n"] < 3:
                return {"status": "nack",
                        "retryable": True}
            return {"status": "ack"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(acked["attempts"]), 3)
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        self.assertEqual(dead["status"], "dead_letter")
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            delivery_now=3000)
        self.assertEqual(partial["status"], "partial")
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        self.assertEqual(fixture["status"], "acked")
        self.assertEqual(fixture["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(fixture["fixture"])
        self.assertFalse(fixture["live"])
        for out in (acked, dead, partial, fixture):
            self.assertTrue(self._verify(
                out[self.RECEIPT_KEY])["valid"], out)

    def test_verify_forgery_plain_register_endpoint(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(live=True),
                lambda r: r.update(fixed=True),
                lambda r: r["attempts"][0].update(
                    outcome="nacked"),
                lambda r: r["spec"].update(
                    min_severity="critical")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != self.HASH_KEY}
            forged[self.HASH_KEY] = _hash(core)
            self.assertFalse(
                self._verify(forged)["valid"], forged)
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        self.assertFalse(self._verify(
            receipt, **{self.WATCH_PARAM: tampered}
        )["valid"])
        # Plain words: longest phrase wins, shorter
        # predecessor phrases still route to themselves.
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch")["action"],
            self.DELIVER)
        self.assertEqual(parse_ask(
            "verify gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery")["action"],
            self.VERIFY)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch")["action"],
            self.DELIVER)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit "
            "watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit_watch_deliver")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery',  # noqa: E501
            described["contracts"])  # noqa: E501
        self.assertEqual(
            described["caps"]['delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_channels'],  # noqa: E501
            ["webhook", "email", "chat", "log", "pager"])
        out = world_render(
            action=self.H_WATCH,
            **{self.RECEIPT_KEY: {}})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="deliver gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery audit watch",
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "min_severity": "info"},
            **{self.WATCH_PARAM: watch})
        self.assertEqual(out["status"], "planned")
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.RECEIPT_KEY + "=", endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.DELIVER,
                self.WATCH_PARAM: watch,
                "delivery_spec": {
                    "channel": "log",
                    "target_ref": "audit-log",
                    "min_severity": "info"},
                "delivery_authorize": True}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "no_sender_injected")
        self.assertFalse(out["published"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.VERIFY,
                self.RECEIPT_KEY: out[self.RECEIPT_KEY],
                self.WATCH_PARAM: watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("GET", {"action": self.VERIFY}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in ({"action": self.DELIVER},
                      {"action": self.VERIFY,
                       self.RECEIPT_KEY: "{}"},
                      {"action": self.DELIVER,
                       self.WATCH_PARAM: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch,
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.DELIVER, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        self.assertIn(self.RECEIPT_KEY,
                      captured["parameters"])
        self.assertIn(
            'render.gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt',  # noqa: E501
            captured["metadata"]["graph"]["outputs"])  # noqa: E501
        out = captured["func"](
            action=self.DELIVER,
            delivery_spec=json.dumps({
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info"}),
            delivery_authorize=True,
            **{self.WATCH_PARAM: json.dumps(watch)})
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery-audit-watch
    delivery-audit-watch delivery-audit-watch
    delivery-audit-watch delivery audit successor:
    read-only audit over PR #400 delivery receipts, hash
    chains and expected envelopes re-derived, no sender
    called."""

    DELIVER = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver'  # noqa: E501
    AUDIT = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit'  # noqa: E501
    VERIFY = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify'  # noqa: E501
    WATCH_PARAM = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'  # noqa: E501
    WATCH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'  # noqa: E501
    RECEIPT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt'  # noqa: E501
    HASH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash'  # noqa: E501
    RECEIPTS_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts'  # noqa: E501
    AUDIT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt'  # noqa: E501
    AUDIT_HASH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash'  # noqa: E501
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        # PR388 watch via the PR400 delivery class helper
        # (gallery -> ... -> PR357 audit -> PR388 watch,
        # all through public actions).
        return TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt(
            fixture_live=fixture_live)

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _audit(self, receipts, **kw):
        kwargs = dict(action=self.AUDIT,
                      **{self.RECEIPTS_KEY: receipts})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _codes(self, out):
        return [row["code"] for row in out["findings"]]

    def _rehashed(self, receipt, **changes):
        forged = json.loads(json.dumps(receipt))
        forged.update(changes)
        core = {k: v for k, v in forged.items()
                if k != self.HASH_KEY}
        forged[self.HASH_KEY] = _hash(core)
        return forged

    def test_clean_sequence_envelopes_verify_reaudit(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "ack", "ack_ref": "ack-1"},
            prior_delivery=planned[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(acked["status"], "acked")
        receipts = [planned[self.RECEIPT_KEY],
                    acked[self.RECEIPT_KEY]]
        out = self._audit(
            receipts,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertTrue(out["valid"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["receipts_checked"], 2)
        self.assertEqual(out["attempts_checked"], 1)
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        self.assertNotIn("oncall-primary", json.dumps(out))
        audit_receipt = out[self.AUDIT_KEY]
        self.assertEqual(
            audit_receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-audit-"
                    "watch-delivery-audit-watch-delivery-audit/1")
        envelopes = out["expected_envelopes"]
        self.assertEqual(len(envelopes), 2)
        self.assertEqual(
            len(envelopes[1]["envelope_hashes"]), 1)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: audit_receipt,
               self.RECEIPTS_KEY: receipts},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        # Wrapper form re-audits too.
        wrapped = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: {
                self.AUDIT_KEY: audit_receipt,
                self.RECEIPTS_KEY: receipts}},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(wrapped["valid"], wrapped)
        # JSON text receipts audit identically.
        again = self._audit(json.dumps(receipts))
        self.assertEqual(again["verdict"], "clean", again)

    def test_tamper_and_rehashed_forgery_findings(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(receipt))
        tampered["status"] = "partial"
        out = self._audit([tampered])
        self.assertIn("delivery_hash_mismatch",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        self.assertFalse(out["valid"])
        # Rehashed forgery: hash passes, re-derivation bites.
        forged = self._rehashed(receipt, status="partial")
        out = self._audit([forged])
        self.assertNotIn("delivery_hash_mismatch",
                         self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))
        # Broken attempt chain, rehashed at receipt level.
        broken = json.loads(json.dumps(receipt))
        broken["attempts"][0]["prev_attempt_hash"] = \
            "0" * 64
        broken["attempts"][0]["attempt_hash"] = _hash(
            {k: v for k, v in broken["attempts"][0].items()
             if k != "attempt_hash"})
        broken["attempt_chain_hash"] = \
            broken["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(broken)])
        self.assertIn("attempt_chain_mismatch",
                      self._codes(out))
        # Unknown field + wrong kind named, never laundered.
        weird = self._rehashed(
            receipt, kind="world-elsewhere/1",
            surprise=True)
        out = self._audit([weird])
        self.assertIn("receipt_kind_mismatch",
                      self._codes(out))
        self.assertIn("unknown_field_present",
                      self._codes(out))

    def test_forged_claims_are_critical(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        receipt = fixture[self.RECEIPT_KEY]
        clean = self._audit([receipt])
        self.assertEqual(clean["verdict"], "clean", clean)
        for changes, code in (
                ({"deployed": True},
                 "deployed_claim_forged"),
                ({"published": True},
                 "published_claim_forged"),
                ({"publish_status": "published"},
                 "publish_status_claim_forged"),
                ({"live": True}, "fixture_as_live"),
                ({"fixed": True}, "ack_as_fixed_claim"),
                ({"signed": True},
                 "forged_authority_claim")):
            out = self._audit(
                [self._rehashed(receipt, **changes)])
            self.assertEqual(out["verdict"], "critical",
                             (changes, out))
            self.assertIn(code, self._codes(out), changes)
            self.assertFalse(out["deployed"])
            self.assertFalse(out["published"])

    def test_dedupe_cooldown_and_forged_exempt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(suppressed["status"], "suppressed")
        out = self._audit([acked[self.RECEIPT_KEY],
                           suppressed[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        # Same dedupe re-delivered inside cooldown without
        # suppression (rehashed) is a violation.
        forged = self._rehashed(
            acked[self.RECEIPT_KEY],
            prior_delivery_hash=
            acked[self.RECEIPT_KEY][self.HASH_KEY],
            delivery_now=3200)
        out = self._audit([acked[self.RECEIPT_KEY], forged])
        self.assertIn("dedupe_cooldown_violation",
                      self._codes(out))
        # Forged fixture_as_live claim is exempt: repeat
        # delivery inside cooldown audits clean...
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")
        out = self._audit([first[self.RECEIPT_KEY],
                           second[self.RECEIPT_KEY]])
        self.assertNotIn("dedupe_cooldown_violation",
                         self._codes(out))
        # ...and suppressing it is itself critical.
        silenced = self._rehashed(
            second[self.RECEIPT_KEY],
            status="suppressed", reason="dedupe_cooldown",
            attempts=[], attempt_chain_hash=None,
            target_statuses=[])
        out = self._audit([first[self.RECEIPT_KEY],
                           silenced])
        self.assertIn("forged_claim_suppressed",
                      self._codes(out))
        self.assertEqual(out["verdict"], "critical")

    def test_ack_nack_partial_dead_letter_completeness(self):
        watch = self._watch_receipt()
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            prior_delivery=dead[self.RECEIPT_KEY],
            delivery_now=3100)
        rung = self._deliver(
            {"kind": "tampered"}, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=partial[self.RECEIPT_KEY],
            delivery_now=3200)
        self.assertEqual(rung["status"], "rung_down")
        out = self._audit([dead[self.RECEIPT_KEY],
                           partial[self.RECEIPT_KEY],
                           rung[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        self.assertEqual(
            out["status_counts"],
            {"dead_letter": 1, "partial": 1,
             "rung_down": 1})
        # Retryable nack with no retry row: incomplete.
        flaky = {"n": 0}

        def sender(env):
            flaky["n"] += 1
            return {"status": "nack", "retryable": True}
        retried = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=3000)
        self.assertEqual(retried["status"], "dead_letter")
        truncated = json.loads(
            json.dumps(retried[self.RECEIPT_KEY]))
        truncated["attempts"] = truncated["attempts"][:1]
        truncated["attempt_chain_hash"] = \
            truncated["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(truncated)])
        self.assertIn("retry_missing", self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))

    def test_empty_secret_path_and_watch_binding(self):
        out = self._audit([])
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_receipts_missing",
            self._codes(out))
        out = world_render(action=self.VERIFY)
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        for poison in ({"label": "token=supersecretvalue"},
                       {"label": "/etc/passwd"}):
            bad = json.loads(json.dumps(receipt))
            bad.update(poison)
            out = self._audit([bad])
            self.assertFalse(out["ok"], poison)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        # Tampered watch riding along: delivery was not
        # rung_down, so the audit names it.
        tampered_watch = json.loads(json.dumps(watch))
        tampered_watch["alert"] = True
        out = self._audit(
            [receipt],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            tampered_watch)
        self.assertIn("watch_receipt_unverifiable",
                      self._codes(out))
        # Over-cap sequence refused named, never truncated.
        out = self._audit([receipt] * 51)
        self.assertFalse(out["ok"])
        self.assertIn("exceeds", out["error"])

    def test_verify_refuses_forged_audit_receipt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        out = self._audit([acked[self.RECEIPT_KEY]])
        audit_receipt = out[self.AUDIT_KEY]
        forged = json.loads(json.dumps(audit_receipt))
        forged["deployed"] = True
        core = {k: v for k, v in forged.items()
                if k != self.AUDIT_HASH_KEY}
        forged[self.AUDIT_HASH_KEY] = _hash(core)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("deployed_claim_forged",
                      verified["findings"])
        tampered = json.loads(json.dumps(audit_receipt))
        tampered["verdict"] = "critical"
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: tampered})
        self.assertFalse(verified["valid"])
        self.assertTrue(any(
            name.endswith("hash_mismatch")
            for name in verified["findings"]), verified)

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch delivery audit "
                      "watch delivery audit watch "
                      "delivery receipts")
            ["action"], self.AUDIT)
        self.assertEqual(
            parse_ask("verify gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch delivery audit "
                      "watch delivery audit watch "
                      "delivery receipts")
            ["action"], self.VERIFY)
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch delivery audit "
                      "watch delivery audit watch")
            ["action"], self.DELIVER)
        self.assertEqual(
            parse_ask("audit gallery delivery audit "
                      "watch delivery audit watch "
                      "delivery audit watch delivery "
                      "audit watch delivery audit "
                      "watch delivery receipts")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_max_"
                    "receipts"], 50)
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        # Inapplicable params refuse named.
        out = world_render(
            action=self.DELIVER,
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertFalse(out["ok"])
        out = world_render(
            action=self.AUDIT,
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log"})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="audit gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery audit watch "
                 "delivery receipts",
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertEqual(out["verdict"], "clean", out)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_receipts=",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.AUDIT_KEY: out[self.AUDIT_KEY],
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for act in (self.AUDIT, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": act}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["deployed"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.AUDIT,
                 self.RECEIPTS_KEY: "[]"},
                {"action": self.VERIFY,
                 self.AUDIT_KEY: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name)
                 for name in ("nomorals.core",
                              "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.AUDIT, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn(self.RECEIPTS_KEY,
                      captured["parameters"])
        self.assertIn(self.AUDIT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_delivery_audit_"
                    "receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: json.dumps(
                [acked[self.RECEIPT_KEY]])})
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(  # noqa: E501
        unittest.TestCase):
    """Delivery audit watch successor: sealed-threshold diff
    over PR #438 delivery-audit receipts, receipt-only."""

    WATCH = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch")
    VERIFY = WATCH + "_verify"
    AUDIT = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit")
    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_deliver")
    CROSS_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_receipt")
    RECEIPTS_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_receipts")
    DELIVERY_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_hash")
    AUDIT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_receipt")
    AUDIT_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_hash")
    PREV_KEY = ("previous_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_receipt")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_receipt")
    WATCH_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_hash")
    WATCH_PARAM_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_receipt")
    THR = ("audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_")

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _watch_receipt(self, fixture_live=False):
        # PR388 watch6 receipt via PR400 delivery class helper
        return TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt(  # noqa: E501
            fixture_live=fixture_live)

    def _cross_watch(self):
        return self._watch_receipt()

    def _deliver(self, watch, sender, now=3000,
                 prior=None, **spec):
        base = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        base.update(spec)
        out = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: watch},
            delivery_spec=base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=now,
            prior_delivery=prior)
        self.assertTrue(out["ok"], out)
        return out[self.RECEIPT_KEY]

    def _audit_receipt(self, receipts, watch=None):
        out = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: receipts,
               self.CROSS_KEY: watch})
        self.assertTrue(out["ok"], out)
        return out[self.AUDIT_KEY]

    def _clean_audit(self, watch=None):
        watch = watch or self._cross_watch()
        receipt = self._deliver(
            watch, lambda env: {"status": "ack"})
        return self._audit_receipt([receipt], watch), \
            receipt, watch

    def _watch(self, previous=None, current=None,
               receipts=None, **kw):
        kwargs = dict(
            action=self.WATCH,
            **{self.PREV_KEY: previous,
               self.AUDIT_KEY: current,
               self.RECEIPTS_KEY: receipts})
        for short, long in (
                ("label", "label"),
                ("floor", "ack_rate_floor"),
                ("drop", "ack_rate_drop"),
                ("dead", "dead_letter_growth"),
                ("severities", "finding_severities")):
            if short in kw:
                kwargs[self.THR + long] = kw.pop(short)
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(
            action=self.VERIFY,
            **{self.WATCH_PARAM_KEY: receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    @staticmethod
    def _rehash(receipt, hash_key):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != hash_key}
        receipt[hash_key] = kernel._hash(core)
        return receipt

    def test_baseline_no_change_verify_chain(self):
        audit, receipt, cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["primary_event"], "baseline")
        self.assertFalse(out["alert"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        watch = out[self.WATCH_KEY]
        self.assertEqual(
            watch["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch/1")
        self.assertEqual(out["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            out["snapshot"]["dead_letter_count"], 0)
        verified = self._verify(watch)
        self.assertTrue(verified["valid"], verified)
        rew = self._verify(
            watch,
            **{self.AUDIT_KEY: audit,
               self.THR + "label": "nightly"})
        self.assertTrue(rew["valid"], rew)
        self.assertEqual(rew["rewatch_hash"],
                         out[self.WATCH_HASH_KEY])
        chained = self._watch(previous=watch, current=audit,
                              label="nightly")
        self.assertEqual(chained["event_names"],
                         ["no_change"])
        self.assertFalse(chained["spec_changed"])
        changed = self._watch(previous=watch, current=audit,
                              label="other")
        self.assertTrue(changed["spec_changed"])
        from_audit = self._watch(previous=audit,
                                 current=audit)
        self.assertEqual(from_audit["event_names"],
                         ["no_change"])
        fresh = self._watch(
            receipts=[receipt],
            **{self.CROSS_KEY: cross})
        self.assertEqual(fresh["event_names"], ["baseline"])
        self.assertEqual(
            fresh["snapshot"][self.AUDIT_HASH_KEY],
            audit[self.AUDIT_HASH_KEY])

    def test_new_resolved_recovered_and_gating(self):
        audit, receipt, _cross = self._clean_audit()
        forged = json.loads(json.dumps(receipt))
        forged["deployed"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertEqual(bad_audit["verdict"], "critical")
        out = self._watch(previous=audit, current=bad_audit)
        self.assertIn("new_finding", out["event_names"])
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        new = [row for row in out["events"]
               if row["event"] == "new_finding"][0]
        self.assertIn(
            "deployed_claim_forged",
            [row["code"] for row in new["findings"]])
        gated = self._watch(previous=audit,
                            current=bad_audit,
                            severities=["medium"])
        self.assertEqual(gated["event_names"], ["no_change"])
        self.assertTrue(
            gated["events"][0]["below_severity_new"])
        back = self._watch(
            previous=out[self.WATCH_KEY], current=audit)
        self.assertIn("finding_resolved",
                      back["event_names"])
        self.assertIn("recovered", back["event_names"])
        self.assertTrue(back["valid"])

    def test_dead_letter_ack_rate_sealed_thresholds(self):
        cross = self._cross_watch()
        acked = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000)
        dead = self._deliver(
            cross, lambda env: {"status": "fail",
                                "retryable": True},
            now=4000, prior=acked, channel="log",
            target_ref="audit-log", max_attempts=2)
        self.assertEqual(dead["status"], "dead_letter")
        prev = self._audit_receipt([acked])
        current = self._audit_receipt([dead])
        out = self._watch(previous=prev, current=current)
        self.assertIn("dead_letter_growth",
                      out["event_names"])
        self.assertIn("ack_rate_drop", out["event_names"])
        self.assertEqual(out["primary_event"],
                         "dead_letter_growth")
        self.assertTrue(out["alert"])
        mixed = self._audit_receipt([acked, dead])
        calm = self._watch(previous=mixed, current=current,
                           dead=2, drop=0.9)
        self.assertEqual(calm["event_names"], ["no_change"],
                         calm)
        floored = self._watch(previous=mixed,
                              current=current,
                              dead=2, drop=0.9, floor=0.5)
        self.assertIn("ack_rate_drop",
                      floored["event_names"])
        drop_row = [row for row in floored["events"]
                    if row["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop_row["triggers"], ["floor"])
        for kw in ({"floor": 1.5}, {"drop": True},
                   {"dead": 0}, {"dead": 51},
                   {"severities": ["bogus"]},
                   {"severities": "critical,critical"},
                   {"label": "x" * 81}):
            refused = self._watch(current=current, **kw)
            self.assertFalse(refused["ok"], kw)

    def test_fixture_rung_down_recovered_previous(self):
        cross = self._cross_watch()
        fixture = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000,
            channel="log", target_ref="audit-log",
            fixture=True)
        forged = json.loads(json.dumps(fixture))
        forged["live"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertIn(
            "fixture_as_live",
            [row["code"] for row in bad_audit["findings"]])
        out = self._watch(current=bad_audit)
        self.assertEqual(out["primary_event"],
                         "fixture_as_live")
        self.assertEqual(out["severity"], "critical")
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        self.assertFalse(out["live"])
        clean, _receipt, _cross = self._clean_audit(cross)
        base = self._watch(current=clean)
        rung = self._watch(previous=base[self.WATCH_KEY])
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertEqual(rung["status"], "rung_down")
        self.assertFalse(rung["valid"])
        self.assertEqual(rung["snapshot"], base["snapshot"])
        verified = self._verify(rung[self.WATCH_KEY])
        self.assertTrue(verified["valid"], verified)
        back = self._watch(
            previous=rung[self.WATCH_KEY], current=clean)
        self.assertIn("recovered", back["event_names"])
        tampered = json.loads(json.dumps(clean))
        tampered["verdict"] = "critical"
        refused = self._watch(previous=tampered,
                              current=clean)
        self.assertFalse(refused["ok"])
        self.assertIn("hash verification",
                      refused["error"])
        down = self._watch(current=tampered)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertFalse(down["valid"])

    def test_secret_refusals_inapplicable(self):
        audit, receipt, _cross = self._clean_audit()
        secret = "token=" + "supersecretvalue"
        for kw in ({"previous": {"note": secret},
                    "current": audit},
                   {"current": audit, "label": secret},
                   {"current": audit,
                    "label": "/etc/passwd"}):
            refused = self._watch(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("supersecretvalue",
                             json.dumps(refused))
            self.assertNotIn("/etc/passwd",
                             json.dumps(refused))
        both = self._watch(current=audit, receipts=[receipt])
        self.assertFalse(both["ok"])
        prior = self._watch(
            current=audit, prior_delivery=receipt)
        self.assertFalse(prior["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.PREV_KEY: audit})
        self.assertFalse(refused["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])
        watch = self._watch(current=audit)[self.WATCH_KEY]
        refused = self._verify(
            watch, **{self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        audit, _receipt, _cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        watch = out[self.WATCH_KEY]
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(fixed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(
                    event_names=["recovered"]),
                 "event_names_mismatch"),
                (lambda r: r["spec"].update(label="forged"),
                 "spec_seal_mismatch"),
                (lambda r: r.update(alert=True),
                 "alert_mismatch"),
                (lambda r: r.update(surprise=True),
                 "unknown_field_present")):
            forged = json.loads(json.dumps(watch))
            mutate(forged)
            forged = self._rehash(forged,
                                  self.WATCH_HASH_KEY)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])
        forged = json.loads(json.dumps(watch))
        forged["primary_event"] = "recovered"
        verified = self._verify(forged)
        self.assertIn(self.WATCH_HASH_KEY + "_mismatch",
                      verified["findings"])
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])

    def test_wrapper_json_and_ack_rate_unknown(self):
        audit, receipt, cross = self._clean_audit()
        wrapped = self._watch(
            previous={self.AUDIT_KEY: audit},
            current=json.dumps(audit))
        self.assertEqual(wrapped["event_names"],
                         ["no_change"], wrapped)
        watch = wrapped[self.WATCH_KEY]
        verified = self._verify({self.WATCH_KEY: watch})
        self.assertTrue(verified["valid"], verified)
        planned = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: cross},
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_now=5000)
        planned_audit = self._audit_receipt(
            [planned[self.RECEIPT_KEY]])
        out = self._watch(previous=planned_audit,
                          current=planned_audit)
        self.assertEqual(out["event_names"], ["no_change"])
        self.assertIsNone(out["snapshot"]["ack_rate"])
        self.assertTrue(
            out["events"][0]["ack_rate_unknown"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])

    def test_plain_describe_register_endpoint(self):
        phrase = ("watch gallery delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.WATCH)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        self.assertEqual(
            parse_ask("watch gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery receipts")["action"], self.AUDIT)
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(self.WATCH, described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_events"],
            list(kernel
                 .AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))  # noqa: E501
        audit, _receipt, _cross = self._clean_audit()
        out = world_render(
            action="ask", text=phrase,
            **{self.AUDIT_KEY: audit})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_KEY: audit,
                    self.THR + "label": "nightly",
                    self.THR + "ack_rate_floor": 0.5,
                    self.THR + "dead_letter_growth": 2}))
        self.assertEqual(status, 200)
        watched = json.loads(payload)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertFalse(watched["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.WATCH_PARAM_KEY:
                        watched[self.WATCH_KEY],
                    self.AUDIT_KEY: audit}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for action in (self.WATCH, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["published"])
        for query in (
                {"action": self.WATCH,
                 self.PREV_KEY: "{}"},
                {"action": self.VERIFY,
                 self.WATCH_PARAM_KEY: "{}"},
                {"action": self.WATCH,
                 self.THR + "label": "nightly"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.WATCH, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (self.PREV_KEY, self.WATCH_PARAM_KEY,
                      self.THR + "label"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.WATCH,
            **{self.AUDIT_KEY: json.dumps(audit),
               self.THR + "label": "nightly"})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery successor: deliver the
    hash-verified PR456 audit-watch receipt through an
    injected sender only; tool/endpoint plan-only."""

    DELIVER = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver'  # noqa: E501
    VERIFY = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify'  # noqa: E501
    WATCH_PARAM = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'  # noqa: E501
    RECEIPT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt'  # noqa: E501
    HASH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash'  # noqa: E501
    H_DELIVER = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver'  # noqa: E501
    H_AUDIT = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit'  # noqa: E501
    H_WATCH = 'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch'  # noqa: E501
    H_CROSS_KEY = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'  # noqa: E501
    H_RECEIPT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt'  # noqa: E501
    H_RECEIPTS_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts'  # noqa: E501
    H_HASH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash'  # noqa: E501
    H_AUDIT_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt'  # noqa: E501
    H_WATCH_KEY = 'delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt'  # noqa: E501
    H_THR = 'audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_'  # noqa: E501
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        # PR388 watch via the predecessor delivery class
        # helper, then PR400 deliver -> delivery audit ->
        # PR456 watch, all through public actions.
        cross = TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt()
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered = world_render(
            action=self.H_DELIVER,
            **{self.H_CROSS_KEY: cross},
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        self.assertEqual(delivered["status"], "acked",
                         delivered)
        receipt = delivered[self.H_RECEIPT_KEY]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != self.H_HASH_KEY}
            receipt[self.H_HASH_KEY] = _hash(core)
        audit_out = world_render(
            action=self.H_AUDIT,
            **{self.H_RECEIPTS_KEY: [receipt],
               self.H_CROSS_KEY: cross})
        self.assertTrue(audit_out["ok"], audit_out)
        out = world_render(
            action=self.H_WATCH,
            **{self.H_AUDIT_KEY:
               audit_out[self.H_AUDIT_KEY],
               self.H_THR + "label": "nightly"})
        self.assertTrue(out["ok"], out)
        return out[self.H_WATCH_KEY]

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(action=self.VERIFY)
        kwargs[self.RECEIPT_KEY] = receipt
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_planned_acked_verify_cross_bound(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        self.assertTrue(planned["ok"], planned)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["reason"],
                         "not_authorized")
        self.assertEqual(
            planned["classification"]["events"],
            ["baseline"])
        self.assertNotIn("oncall-primary",
                         json.dumps(planned))
        self.assertFalse(planned["live"])
        self.assertFalse(planned["deployed"])
        self.assertFalse(planned["published"])
        seen = []
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: seen.append(env)
            or {"status": "ack", "ack_ref": "ack-1"},
            delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["ack_is_not_fixed"])
        self.assertFalse(seen[0]["deployed"])
        self.assertFalse(seen[0]["published"])
        receipt = acked[self.RECEIPT_KEY]
        self.assertEqual(
            receipt["kind"],
            'world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1')  # noqa: E501
        verified = self._verify(
            receipt, **{self.WATCH_PARAM: watch})
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        wrapped = self._verify(acked)
        self.assertTrue(wrapped["valid"], wrapped)

    def test_tampered_watch_rung_down_prior_carried(self):
        watch = self._watch_receipt()
        prior = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        calls = []
        out = self._deliver(
            tampered, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=prior, delivery_now=3100)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        self.assertEqual(
            out[self.RECEIPT_KEY]
            ["carried_prior_delivery_hash"],
            prior[self.HASH_KEY])
        self.assertTrue(
            self._verify(out[self.RECEIPT_KEY])["valid"])
        missing = self._deliver(
            None, delivery_authorize=True,
            delivery_sender=lambda e: {"status": "ack"})
        self.assertEqual(missing["status"], "rung_down")

    def test_strict_authorize_spec_secret_refusal(self):
        watch = self._watch_receipt()
        for bad in ("yes", 1, []):
            self.assertFalse(self._deliver(
                watch, delivery_authorize=bad)["ok"], bad)
        out = self._deliver(
            watch, delivery_spec={
                "channel": "smoke-signal",
                "target_ref": "oncall-primary"})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        secret = "token=supersecretvalue"
        for spec in ({"channel": "log",
                      "target_ref": secret},
                     {"channel": "log",
                      "target_ref": "audit-log",
                      "label": secret},
                     {"channel": "log",
                      "target_ref": "/etc/passwd"}):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"], spec)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        forged = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        forged = json.loads(json.dumps(forged))
        forged["status"] = "acked"
        out = self._deliver(watch, prior_delivery=forged)
        self.assertFalse(out["ok"])
        self.assertIn("hash verification", out["error"])

    def test_severity_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        calls = []
        gated = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            delivery_spec={**self.SPEC,
                           "min_severity": "high"},
            delivery_now=3000)
        self.assertEqual(gated["status"], "suppressed")
        self.assertEqual(gated["reason"],
                         "below_min_severity")
        self.assertEqual(calls, [])
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        again = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(again["status"], "suppressed")
        self.assertEqual(again["reason"],
                         "dedupe_cooldown")
        self.assertEqual(calls, [])
        later = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(later["status"], "acked")
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        self.assertEqual(first["status"], "acked",
                         first)
        self.assertTrue(
            first[self.RECEIPT_KEY]
            ["forged_dedupe_exempt"])
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")

    def test_retry_partial_dead_letter_fixture(self):
        watch = self._watch_receipt()
        no_sender = self._deliver(
            watch, delivery_authorize=True,
            delivery_now=3000)
        self.assertEqual(no_sender["status"], "rung_down")
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected")
        attempts = {"n": 0}

        def flaky(env):
            attempts["n"] += 1
            if attempts["n"] < 3:
                return {"status": "nack",
                        "retryable": True}
            return {"status": "ack"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(acked["attempts"]), 3)
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        self.assertEqual(dead["status"], "dead_letter")
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            delivery_now=3000)
        self.assertEqual(partial["status"], "partial")
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        self.assertEqual(fixture["status"], "acked")
        self.assertEqual(fixture["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(fixture["fixture"])
        self.assertFalse(fixture["live"])
        for out in (acked, dead, partial, fixture):
            self.assertTrue(self._verify(
                out[self.RECEIPT_KEY])["valid"], out)

    def test_verify_forgery_plain_register_endpoint(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(live=True),
                lambda r: r.update(fixed=True),
                lambda r: r["attempts"][0].update(
                    outcome="nacked"),
                lambda r: r["spec"].update(
                    min_severity="critical")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != self.HASH_KEY}
            forged[self.HASH_KEY] = _hash(core)
            self.assertFalse(
                self._verify(forged)["valid"], forged)
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        self.assertFalse(self._verify(
            receipt, **{self.WATCH_PARAM: tampered}
        )["valid"])
        # Plain words: longest phrase wins, shorter
        # predecessor phrases still route to themselves.
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit "
            "watch")["action"],
            self.DELIVER)
        self.assertEqual(parse_ask(
            "verify gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit "
            "watch delivery")["action"],
            self.VERIFY)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit "
            "watch")["action"],
            self.DELIVER)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch")["action"],
            self.H_DELIVER)
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            'gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery',
            described["contracts"])  # noqa: E501
        self.assertEqual(
            described["caps"]['delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_channels'],  # noqa: E501
            ["webhook", "email", "chat", "log", "pager"])
        out = world_render(
            action=self.H_WATCH,
            **{self.RECEIPT_KEY: {}})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="deliver gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit watch delivery audit watch "
                 "delivery audit watch",
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "min_severity": "info"},
            **{self.WATCH_PARAM: watch})
        self.assertEqual(out["status"], "planned")
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.RECEIPT_KEY + "=", endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.DELIVER,
                self.WATCH_PARAM: watch,
                "delivery_spec": {
                    "channel": "log",
                    "target_ref": "audit-log",
                    "min_severity": "info"},
                "delivery_authorize": True}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "no_sender_injected")
        self.assertFalse(out["published"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.VERIFY,
                self.RECEIPT_KEY: out[self.RECEIPT_KEY],
                self.WATCH_PARAM: watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("GET", {"action": self.VERIFY}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in ({"action": self.DELIVER},
                      {"action": self.VERIFY,
                       self.RECEIPT_KEY: "{}"},
                      {"action": self.DELIVER,
                       self.WATCH_PARAM: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch,
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.DELIVER, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        self.assertIn(self.RECEIPT_KEY,
                      captured["parameters"])
        self.assertIn(
            'render.gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt',
            captured["metadata"]["graph"]["outputs"])  # noqa: E501
        out = captured["func"](
            action=self.DELIVER,
            delivery_spec=json.dumps({
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info"}),
            delivery_authorize=True,
            **{self.WATCH_PARAM: json.dumps(watch)})
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery-audit-watch
    delivery-audit-watch delivery-audit-watch
    delivery-audit-watch delivery audit successor:
    read-only audit over PR #462 delivery receipts, hash
    chains and expected envelopes re-derived, no sender
    called."""

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"  # noqa: E501
    AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"  # noqa: E501
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify"  # noqa: E501
    WATCH_PARAM = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    WATCH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    RECEIPT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"  # noqa: E501
    HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"  # noqa: E501
    RECEIPTS_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts"  # noqa: E501
    AUDIT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"  # noqa: E501
    AUDIT_HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"  # noqa: E501
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        # PR456 watch via the PR462 delivery class helper
        # (gallery -> ... -> PR357 audit -> PR456 watch,
        # all through public actions).
        return TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt(  # noqa: E501
            fixture_live=fixture_live)

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _audit(self, receipts, **kw):
        kwargs = dict(action=self.AUDIT,
                      **{self.RECEIPTS_KEY: receipts})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _codes(self, out):
        return [row["code"] for row in out["findings"]]

    def _rehashed(self, receipt, **changes):
        forged = json.loads(json.dumps(receipt))
        forged.update(changes)
        core = {k: v for k, v in forged.items()
                if k != self.HASH_KEY}
        forged[self.HASH_KEY] = _hash(core)
        return forged

    def test_clean_sequence_envelopes_verify_reaudit(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "ack", "ack_ref": "ack-1"},
            prior_delivery=planned[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(acked["status"], "acked")
        receipts = [planned[self.RECEIPT_KEY],
                    acked[self.RECEIPT_KEY]]
        out = self._audit(
            receipts,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertTrue(out["valid"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["receipts_checked"], 2)
        self.assertEqual(out["attempts_checked"], 1)
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        self.assertNotIn("oncall-primary", json.dumps(out))
        audit_receipt = out[self.AUDIT_KEY]
        self.assertEqual(
            audit_receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit/1")
        envelopes = out["expected_envelopes"]
        self.assertEqual(len(envelopes), 2)
        self.assertEqual(
            len(envelopes[1]["envelope_hashes"]), 1)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: audit_receipt,
               self.RECEIPTS_KEY: receipts},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        # Wrapper form re-audits too.
        wrapped = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: {
                self.AUDIT_KEY: audit_receipt,
                self.RECEIPTS_KEY: receipts}},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(wrapped["valid"], wrapped)
        # JSON text receipts audit identically.
        again = self._audit(json.dumps(receipts))
        self.assertEqual(again["verdict"], "clean", again)

    def test_tamper_and_rehashed_forgery_findings(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(receipt))
        tampered["status"] = "partial"
        out = self._audit([tampered])
        self.assertIn("delivery_hash_mismatch",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        self.assertFalse(out["valid"])
        # Rehashed forgery: hash passes, re-derivation bites.
        forged = self._rehashed(receipt, status="partial")
        out = self._audit([forged])
        self.assertNotIn("delivery_hash_mismatch",
                         self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))
        # Broken attempt chain, rehashed at receipt level.
        broken = json.loads(json.dumps(receipt))
        broken["attempts"][0]["prev_attempt_hash"] = \
            "0" * 64
        broken["attempts"][0]["attempt_hash"] = _hash(
            {k: v for k, v in broken["attempts"][0].items()
             if k != "attempt_hash"})
        broken["attempt_chain_hash"] = \
            broken["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(broken)])
        self.assertIn("attempt_chain_mismatch",
                      self._codes(out))
        # Unknown field + wrong kind named, never laundered.
        weird = self._rehashed(
            receipt, kind="world-elsewhere/1",
            surprise=True)
        out = self._audit([weird])
        self.assertIn("receipt_kind_mismatch",
                      self._codes(out))
        self.assertIn("unknown_field_present",
                      self._codes(out))

    def test_forged_claims_are_critical(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        receipt = fixture[self.RECEIPT_KEY]
        clean = self._audit([receipt])
        self.assertEqual(clean["verdict"], "clean", clean)
        for changes, code in (
                ({"deployed": True},
                 "deployed_claim_forged"),
                ({"published": True},
                 "published_claim_forged"),
                ({"publish_status": "published"},
                 "publish_status_claim_forged"),
                ({"live": True}, "fixture_as_live"),
                ({"fixed": True}, "ack_as_fixed_claim"),
                ({"signed": True},
                 "forged_authority_claim")):
            out = self._audit(
                [self._rehashed(receipt, **changes)])
            self.assertEqual(out["verdict"], "critical",
                             (changes, out))
            self.assertIn(code, self._codes(out), changes)
            self.assertFalse(out["deployed"])
            self.assertFalse(out["published"])

    def test_dedupe_cooldown_and_forged_exempt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(suppressed["status"], "suppressed")
        out = self._audit([acked[self.RECEIPT_KEY],
                           suppressed[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        # Same dedupe re-delivered inside cooldown without
        # suppression (rehashed) is a violation.
        forged = self._rehashed(
            acked[self.RECEIPT_KEY],
            prior_delivery_hash=
            acked[self.RECEIPT_KEY][self.HASH_KEY],
            delivery_now=3200)
        out = self._audit([acked[self.RECEIPT_KEY], forged])
        self.assertIn("dedupe_cooldown_violation",
                      self._codes(out))
        # Forged fixture_as_live claim is exempt: repeat
        # delivery inside cooldown audits clean...
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")
        out = self._audit([first[self.RECEIPT_KEY],
                           second[self.RECEIPT_KEY]])
        self.assertNotIn("dedupe_cooldown_violation",
                         self._codes(out))
        # ...and suppressing it is itself critical.
        silenced = self._rehashed(
            second[self.RECEIPT_KEY],
            status="suppressed", reason="dedupe_cooldown",
            attempts=[], attempt_chain_hash=None,
            target_statuses=[])
        out = self._audit([first[self.RECEIPT_KEY],
                           silenced])
        self.assertIn("forged_claim_suppressed",
                      self._codes(out))
        self.assertEqual(out["verdict"], "critical")

    def test_ack_nack_partial_dead_letter_completeness(self):
        watch = self._watch_receipt()
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            prior_delivery=dead[self.RECEIPT_KEY],
            delivery_now=3100)
        rung = self._deliver(
            {"kind": "tampered"}, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=partial[self.RECEIPT_KEY],
            delivery_now=3200)
        self.assertEqual(rung["status"], "rung_down")
        out = self._audit([dead[self.RECEIPT_KEY],
                           partial[self.RECEIPT_KEY],
                           rung[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        self.assertEqual(
            out["status_counts"],
            {"dead_letter": 1, "partial": 1,
             "rung_down": 1})
        # Retryable nack with no retry row: incomplete.
        flaky = {"n": 0}

        def sender(env):
            flaky["n"] += 1
            return {"status": "nack", "retryable": True}
        retried = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=3000)
        self.assertEqual(retried["status"], "dead_letter")
        truncated = json.loads(
            json.dumps(retried[self.RECEIPT_KEY]))
        truncated["attempts"] = truncated["attempts"][:1]
        truncated["attempt_chain_hash"] = \
            truncated["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(truncated)])
        self.assertIn("retry_missing", self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))

    def test_empty_secret_path_and_watch_binding(self):
        out = self._audit([])
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipts_"
            "missing",
            self._codes(out))
        out = world_render(action=self.VERIFY)
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        for poison in ({"label": "token=supersecretvalue"},
                       {"label": "/etc/passwd"}):
            bad = json.loads(json.dumps(receipt))
            bad.update(poison)
            out = self._audit([bad])
            self.assertFalse(out["ok"], poison)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        # Tampered watch riding along: delivery was not
        # rung_down, so the audit names it.
        tampered_watch = json.loads(json.dumps(watch))
        tampered_watch["alert"] = True
        out = self._audit(
            [receipt],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            tampered_watch)
        self.assertIn("watch_receipt_unverifiable",
                      self._codes(out))
        # Over-cap sequence refused named, never truncated.
        out = self._audit([receipt] * 51)
        self.assertFalse(out["ok"])
        self.assertIn("exceeds", out["error"])

    def test_verify_refuses_forged_audit_receipt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        out = self._audit([acked[self.RECEIPT_KEY]])
        audit_receipt = out[self.AUDIT_KEY]
        forged = json.loads(json.dumps(audit_receipt))
        forged["deployed"] = True
        core = {k: v for k, v in forged.items()
                if k != self.AUDIT_HASH_KEY}
        forged[self.AUDIT_HASH_KEY] = _hash(core)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("deployed_claim_forged",
                      verified["findings"])
        tampered = json.loads(json.dumps(audit_receipt))
        tampered["verdict"] = "critical"
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: tampered})
        self.assertFalse(verified["valid"])
        self.assertTrue(any(
            name.endswith("hash_mismatch")
            for name in verified["findings"]), verified)

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "receipts")
            ["action"], self.AUDIT)
        self.assertEqual(
            parse_ask("verify gallery delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery receipts")
            ["action"], self.VERIFY)
        self.assertEqual(
            parse_ask("deliver gallery delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery audit watch delivery audit watch")
            ["action"], self.DELIVER)
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery receipts")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit",
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_max_receipts"], 50)
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        # Inapplicable params refuse named.
        out = world_render(
            action=self.DELIVER,
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertFalse(out["ok"])
        out = world_render(
            action=self.AUDIT,
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log"})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="audit gallery delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "receipts",
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertEqual(out["verdict"], "clean", out)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipts=",
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.AUDIT_KEY: out[self.AUDIT_KEY],
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_receipt":
                        watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for act in (self.AUDIT, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": act}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["deployed"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.AUDIT,
                 self.RECEIPTS_KEY: "[]"},
                {"action": self.VERIFY,
                 self.AUDIT_KEY: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name)
                 for name in ("nomorals.core",
                              "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.AUDIT, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn(self.RECEIPTS_KEY,
                      captured["parameters"])
        self.assertIn(self.AUDIT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: json.dumps(
                [acked[self.RECEIPT_KEY]])})
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(  # noqa: E501
        unittest.TestCase):
    """Delivery audit watch successor: sealed-threshold diff
    over PR #475 delivery-audit receipts, receipt-only."""

    WATCH = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch")
    VERIFY = WATCH + "_verify"
    AUDIT = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit")
    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "deliver")
    CROSS_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_receipt")
    RECEIPTS_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_receipts")
    DELIVERY_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_hash")
    AUDIT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_receipt")
    AUDIT_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_hash")
    PREV_KEY = ("previous_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_receipt")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "receipt")
    WATCH_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "hash")
    WATCH_PARAM_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_receipt")
    THR = ("audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_")

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _watch_receipt(self, fixture_live=False):
        # PR456 watch receipt via PR462 delivery class helper
        return TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt(  # noqa: E501
            fixture_live=fixture_live)

    def _cross_watch(self):
        return self._watch_receipt()

    def _deliver(self, watch, sender, now=3000,
                 prior=None, **spec):
        base = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        base.update(spec)
        out = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: watch},
            delivery_spec=base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=now,
            prior_delivery=prior)
        self.assertTrue(out["ok"], out)
        return out[self.RECEIPT_KEY]

    def _audit_receipt(self, receipts, watch=None):
        out = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: receipts,
               self.CROSS_KEY: watch})
        self.assertTrue(out["ok"], out)
        return out[self.AUDIT_KEY]

    def _clean_audit(self, watch=None):
        watch = watch or self._cross_watch()
        receipt = self._deliver(
            watch, lambda env: {"status": "ack"})
        return self._audit_receipt([receipt], watch), \
            receipt, watch

    def _watch(self, previous=None, current=None,
               receipts=None, **kw):
        kwargs = dict(
            action=self.WATCH,
            **{self.PREV_KEY: previous,
               self.AUDIT_KEY: current,
               self.RECEIPTS_KEY: receipts})
        for short, long in (
                ("label", "label"),
                ("floor", "ack_rate_floor"),
                ("drop", "ack_rate_drop"),
                ("dead", "dead_letter_growth"),
                ("severities", "finding_severities")):
            if short in kw:
                kwargs[self.THR + long] = kw.pop(short)
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(
            action=self.VERIFY,
            **{self.WATCH_PARAM_KEY: receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    @staticmethod
    def _rehash(receipt, hash_key):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != hash_key}
        receipt[hash_key] = kernel._hash(core)
        return receipt

    def test_baseline_no_change_verify_chain(self):
        audit, receipt, cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["primary_event"], "baseline")
        self.assertFalse(out["alert"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        watch = out[self.WATCH_KEY]
        self.assertEqual(
            watch["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch/1")
        self.assertEqual(out["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            out["snapshot"]["dead_letter_count"], 0)
        verified = self._verify(watch)
        self.assertTrue(verified["valid"], verified)
        rew = self._verify(
            watch,
            **{self.AUDIT_KEY: audit,
               self.THR + "label": "nightly"})
        self.assertTrue(rew["valid"], rew)
        self.assertEqual(rew["rewatch_hash"],
                         out[self.WATCH_HASH_KEY])
        chained = self._watch(previous=watch, current=audit,
                              label="nightly")
        self.assertEqual(chained["event_names"],
                         ["no_change"])
        self.assertFalse(chained["spec_changed"])
        changed = self._watch(previous=watch, current=audit,
                              label="other")
        self.assertTrue(changed["spec_changed"])
        from_audit = self._watch(previous=audit,
                                 current=audit)
        self.assertEqual(from_audit["event_names"],
                         ["no_change"])
        fresh = self._watch(
            receipts=[receipt],
            **{self.CROSS_KEY: cross})
        self.assertEqual(fresh["event_names"], ["baseline"])
        self.assertEqual(
            fresh["snapshot"][self.AUDIT_HASH_KEY],
            audit[self.AUDIT_HASH_KEY])

    def test_new_resolved_recovered_and_gating(self):
        audit, receipt, _cross = self._clean_audit()
        forged = json.loads(json.dumps(receipt))
        forged["deployed"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertEqual(bad_audit["verdict"], "critical")
        out = self._watch(previous=audit, current=bad_audit)
        self.assertIn("new_finding", out["event_names"])
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        new = [row for row in out["events"]
               if row["event"] == "new_finding"][0]
        self.assertIn(
            "deployed_claim_forged",
            [row["code"] for row in new["findings"]])
        gated = self._watch(previous=audit,
                            current=bad_audit,
                            severities=["medium"])
        self.assertEqual(gated["event_names"], ["no_change"])
        self.assertTrue(
            gated["events"][0]["below_severity_new"])
        back = self._watch(
            previous=out[self.WATCH_KEY], current=audit)
        self.assertIn("finding_resolved",
                      back["event_names"])
        self.assertIn("recovered", back["event_names"])
        self.assertTrue(back["valid"])

    def test_dead_letter_ack_rate_sealed_thresholds(self):
        cross = self._cross_watch()
        acked = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000)
        dead = self._deliver(
            cross, lambda env: {"status": "fail",
                                "retryable": True},
            now=4000, prior=acked, channel="log",
            target_ref="audit-log", max_attempts=2)
        self.assertEqual(dead["status"], "dead_letter")
        prev = self._audit_receipt([acked])
        current = self._audit_receipt([dead])
        out = self._watch(previous=prev, current=current)
        self.assertIn("dead_letter_growth",
                      out["event_names"])
        self.assertIn("ack_rate_drop", out["event_names"])
        self.assertEqual(out["primary_event"],
                         "dead_letter_growth")
        self.assertTrue(out["alert"])
        mixed = self._audit_receipt([acked, dead])
        calm = self._watch(previous=mixed, current=current,
                           dead=2, drop=0.9)
        self.assertEqual(calm["event_names"], ["no_change"],
                         calm)
        floored = self._watch(previous=mixed,
                              current=current,
                              dead=2, drop=0.9, floor=0.5)
        self.assertIn("ack_rate_drop",
                      floored["event_names"])
        drop_row = [row for row in floored["events"]
                    if row["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop_row["triggers"], ["floor"])
        for kw in ({"floor": 1.5}, {"drop": True},
                   {"dead": 0}, {"dead": 51},
                   {"severities": ["bogus"]},
                   {"severities": "critical,critical"},
                   {"label": "x" * 81}):
            refused = self._watch(current=current, **kw)
            self.assertFalse(refused["ok"], kw)

    def test_fixture_rung_down_recovered_previous(self):
        cross = self._cross_watch()
        fixture = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000,
            channel="log", target_ref="audit-log",
            fixture=True)
        forged = json.loads(json.dumps(fixture))
        forged["live"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertIn(
            "fixture_as_live",
            [row["code"] for row in bad_audit["findings"]])
        out = self._watch(current=bad_audit)
        self.assertEqual(out["primary_event"],
                         "fixture_as_live")
        self.assertEqual(out["severity"], "critical")
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        self.assertFalse(out["live"])
        clean, _receipt, _cross = self._clean_audit(cross)
        base = self._watch(current=clean)
        rung = self._watch(previous=base[self.WATCH_KEY])
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertEqual(rung["status"], "rung_down")
        self.assertFalse(rung["valid"])
        self.assertEqual(rung["snapshot"], base["snapshot"])
        verified = self._verify(rung[self.WATCH_KEY])
        self.assertTrue(verified["valid"], verified)
        back = self._watch(
            previous=rung[self.WATCH_KEY], current=clean)
        self.assertIn("recovered", back["event_names"])
        tampered = json.loads(json.dumps(clean))
        tampered["verdict"] = "critical"
        refused = self._watch(previous=tampered,
                              current=clean)
        self.assertFalse(refused["ok"])
        self.assertIn("hash verification",
                      refused["error"])
        down = self._watch(current=tampered)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertFalse(down["valid"])

    def test_secret_refusals_inapplicable(self):
        audit, receipt, _cross = self._clean_audit()
        secret = "token=" + "supersecretvalue"
        for kw in ({"previous": {"note": secret},
                    "current": audit},
                   {"current": audit, "label": secret},
                   {"current": audit,
                    "label": "/etc/passwd"}):
            refused = self._watch(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("supersecretvalue",
                             json.dumps(refused))
            self.assertNotIn("/etc/passwd",
                             json.dumps(refused))
        both = self._watch(current=audit, receipts=[receipt])
        self.assertFalse(both["ok"])
        prior = self._watch(
            current=audit, prior_delivery=receipt)
        self.assertFalse(prior["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.PREV_KEY: audit})
        self.assertFalse(refused["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])
        watch = self._watch(current=audit)[self.WATCH_KEY]
        refused = self._verify(
            watch, **{self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        audit, _receipt, _cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        watch = out[self.WATCH_KEY]
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(fixed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(
                    event_names=["recovered"]),
                 "event_names_mismatch"),
                (lambda r: r["spec"].update(label="forged"),
                 "spec_seal_mismatch"),
                (lambda r: r.update(alert=True),
                 "alert_mismatch"),
                (lambda r: r.update(surprise=True),
                 "unknown_field_present")):
            forged = json.loads(json.dumps(watch))
            mutate(forged)
            forged = self._rehash(forged,
                                  self.WATCH_HASH_KEY)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])
        forged = json.loads(json.dumps(watch))
        forged["primary_event"] = "recovered"
        verified = self._verify(forged)
        self.assertIn(self.WATCH_HASH_KEY + "_mismatch",
                      verified["findings"])
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])

    def test_wrapper_json_and_ack_rate_unknown(self):
        audit, receipt, cross = self._clean_audit()
        wrapped = self._watch(
            previous={self.AUDIT_KEY: audit},
            current=json.dumps(audit))
        self.assertEqual(wrapped["event_names"],
                         ["no_change"], wrapped)
        watch = wrapped[self.WATCH_KEY]
        verified = self._verify({self.WATCH_KEY: watch})
        self.assertTrue(verified["valid"], verified)
        planned = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: cross},
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_now=5000)
        planned_audit = self._audit_receipt(
            [planned[self.RECEIPT_KEY]])
        out = self._watch(previous=planned_audit,
                          current=planned_audit)
        self.assertEqual(out["event_names"], ["no_change"])
        self.assertIsNone(out["snapshot"]["ack_rate"])
        self.assertTrue(
            out["events"][0]["ack_rate_unknown"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])

    def test_plain_describe_register_endpoint(self):
        phrase = ("watch gallery delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.WATCH)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        self.assertEqual(
            parse_ask("watch gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "receipts")["action"], self.AUDIT)
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(self.WATCH, described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "events"],
            list(kernel
                 .AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))  # noqa: E501
        audit, _receipt, _cross = self._clean_audit()
        out = world_render(
            action="ask", text=phrase,
            **{self.AUDIT_KEY: audit})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_KEY: audit,
                    self.THR + "label": "nightly",
                    self.THR + "ack_rate_floor": 0.5,
                    self.THR + "dead_letter_growth": 2}))
        self.assertEqual(status, 200)
        watched = json.loads(payload)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertFalse(watched["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.WATCH_PARAM_KEY:
                        watched[self.WATCH_KEY],
                    self.AUDIT_KEY: audit}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for action in (self.WATCH, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["published"])
        for query in (
                {"action": self.WATCH,
                 self.PREV_KEY: "{}"},
                {"action": self.VERIFY,
                 self.WATCH_PARAM_KEY: "{}"},
                {"action": self.WATCH,
                 self.THR + "label": "nightly"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.WATCH, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (self.PREV_KEY, self.WATCH_PARAM_KEY,
                      self.THR + "label"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.WATCH,
            **{self.AUDIT_KEY: json.dumps(audit),
               self.THR + "label": "nightly"})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery successor: deliver the
    hash-verified PR500 audit-watch receipt through an
    injected sender only; tool/endpoint plan-only."""

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"  # noqa: E501
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"  # noqa: E501
    WATCH_PARAM = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    RECEIPT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"  # noqa: E501
    HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"  # noqa: E501
    H_DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"  # noqa: E501
    H_AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"  # noqa: E501
    H_WATCH = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"  # noqa: E501
    H_CROSS_KEY = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    H_RECEIPT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"  # noqa: E501
    H_RECEIPTS_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts"  # noqa: E501
    H_HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"  # noqa: E501
    H_AUDIT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"  # noqa: E501
    H_WATCH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    H_THR = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"  # noqa: E501
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        # PR456 watch via the predecessor delivery class
        # helper, then PR462 deliver -> delivery audit ->
        # PR500 watch, all through public actions.
        cross = TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt()  # noqa: E501
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered = world_render(
            action=self.H_DELIVER,
            **{self.H_CROSS_KEY: cross},
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        self.assertEqual(delivered["status"], "acked",
                         delivered)
        receipt = delivered[self.H_RECEIPT_KEY]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != self.H_HASH_KEY}
            receipt[self.H_HASH_KEY] = _hash(core)
        audit_out = world_render(
            action=self.H_AUDIT,
            **{self.H_RECEIPTS_KEY: [receipt],
               self.H_CROSS_KEY: cross})
        self.assertTrue(audit_out["ok"], audit_out)
        out = world_render(
            action=self.H_WATCH,
            **{self.H_AUDIT_KEY:
               audit_out[self.H_AUDIT_KEY],
               self.H_THR + "label": "nightly"})
        self.assertTrue(out["ok"], out)
        return out[self.H_WATCH_KEY]

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(action=self.VERIFY)
        kwargs[self.RECEIPT_KEY] = receipt
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_planned_acked_verify_cross_bound(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        self.assertTrue(planned["ok"], planned)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["reason"],
                         "not_authorized")
        self.assertEqual(
            planned["classification"]["events"],
            ["baseline"])
        self.assertNotIn("oncall-primary",
                         json.dumps(planned))
        self.assertFalse(planned["live"])
        self.assertFalse(planned["deployed"])
        self.assertFalse(planned["published"])
        seen = []
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: seen.append(env)
            or {"status": "ack", "ack_ref": "ack-1"},
            delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["ack_is_not_fixed"])
        self.assertFalse(seen[0]["deployed"])
        self.assertFalse(seen[0]["published"])
        receipt = acked[self.RECEIPT_KEY]
        self.assertEqual(
            receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")  # noqa: E501
        verified = self._verify(
            receipt, **{self.WATCH_PARAM: watch})
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        wrapped = self._verify(acked)
        self.assertTrue(wrapped["valid"], wrapped)

    def test_tampered_watch_rung_down_prior_carried(self):
        watch = self._watch_receipt()
        prior = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        calls = []
        out = self._deliver(
            tampered, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=prior, delivery_now=3100)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        self.assertEqual(
            out[self.RECEIPT_KEY]
            ["carried_prior_delivery_hash"],
            prior[self.HASH_KEY])
        self.assertTrue(
            self._verify(out[self.RECEIPT_KEY])["valid"])
        missing = self._deliver(
            None, delivery_authorize=True,
            delivery_sender=lambda e: {"status": "ack"})
        self.assertEqual(missing["status"], "rung_down")

    def test_strict_authorize_spec_secret_refusal(self):
        watch = self._watch_receipt()
        for bad in ("yes", 1, []):
            self.assertFalse(self._deliver(
                watch, delivery_authorize=bad)["ok"], bad)
        out = self._deliver(
            watch, delivery_spec={
                "channel": "smoke-signal",
                "target_ref": "oncall-primary"})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        secret = "token=supersecretvalue"
        for spec in ({"channel": "log",
                      "target_ref": secret},
                     {"channel": "log",
                      "target_ref": "audit-log",
                      "label": secret},
                     {"channel": "log",
                      "target_ref": "/etc/passwd"}):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"], spec)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        forged = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        forged = json.loads(json.dumps(forged))
        forged["status"] = "acked"
        out = self._deliver(watch, prior_delivery=forged)
        self.assertFalse(out["ok"])
        self.assertIn("hash verification", out["error"])

    def test_severity_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        calls = []
        gated = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            delivery_spec={**self.SPEC,
                           "min_severity": "high"},
            delivery_now=3000)
        self.assertEqual(gated["status"], "suppressed")
        self.assertEqual(gated["reason"],
                         "below_min_severity")
        self.assertEqual(calls, [])
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        again = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(again["status"], "suppressed")
        self.assertEqual(again["reason"],
                         "dedupe_cooldown")
        self.assertEqual(calls, [])
        later = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(later["status"], "acked")
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        self.assertEqual(first["status"], "acked",
                         first)
        self.assertTrue(
            first[self.RECEIPT_KEY]
            ["forged_dedupe_exempt"])
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")

    def test_retry_partial_dead_letter_fixture(self):
        watch = self._watch_receipt()
        no_sender = self._deliver(
            watch, delivery_authorize=True,
            delivery_now=3000)
        self.assertEqual(no_sender["status"], "rung_down")
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected")
        attempts = {"n": 0}

        def flaky(env):
            attempts["n"] += 1
            if attempts["n"] < 3:
                return {"status": "nack",
                        "retryable": True}
            return {"status": "ack"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(acked["attempts"]), 3)
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        self.assertEqual(dead["status"], "dead_letter")
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            delivery_now=3000)
        self.assertEqual(partial["status"], "partial")
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        self.assertEqual(fixture["status"], "acked")
        self.assertEqual(fixture["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(fixture["fixture"])
        self.assertFalse(fixture["live"])
        for out in (acked, dead, partial, fixture):
            self.assertTrue(self._verify(
                out[self.RECEIPT_KEY])["valid"], out)

    def test_verify_forgery_plain_register_endpoint(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(live=True),
                lambda r: r.update(fixed=True),
                lambda r: r["attempts"][0].update(
                    outcome="nacked"),
                lambda r: r["spec"].update(
                    min_severity="critical")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != self.HASH_KEY}
            forged[self.HASH_KEY] = _hash(core)
            self.assertFalse(
                self._verify(forged)["valid"], forged)
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        self.assertFalse(self._verify(
            receipt, **{self.WATCH_PARAM: tampered}
        )["valid"])
        # Plain words: longest phrase wins, shorter
        # predecessor phrases still route to themselves.
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.DELIVER)
        self.assertEqual(parse_ask(
            "verify gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            self.VERIFY)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.DELIVER)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.H_DELIVER)
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",  # noqa: E501
            described["contracts"])  # noqa: E501
        self.assertEqual(
            described["caps"]["delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_channels"],  # noqa: E501
            ["webhook", "email", "chat", "log", "pager"])
        out = world_render(
            action=self.H_WATCH,
            **{self.RECEIPT_KEY: {}})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",  # noqa: E501
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "min_severity": "info"},
            **{self.WATCH_PARAM: watch})
        self.assertEqual(out["status"], "planned")
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.RECEIPT_KEY + "=", endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.DELIVER,
                self.WATCH_PARAM: watch,
                "delivery_spec": {
                    "channel": "log",
                    "target_ref": "audit-log",
                    "min_severity": "info"},
                "delivery_authorize": True}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "no_sender_injected")
        self.assertFalse(out["published"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.VERIFY,
                self.RECEIPT_KEY: out[self.RECEIPT_KEY],
                self.WATCH_PARAM: watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("GET", {"action": self.VERIFY}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in ({"action": self.DELIVER},
                      {"action": self.VERIFY,
                       self.RECEIPT_KEY: "{}"},
                      {"action": self.DELIVER,
                       self.WATCH_PARAM: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch,
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.DELIVER, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        self.assertIn(self.RECEIPT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
            captured["metadata"]["graph"]["outputs"])  # noqa: E501
        out = captured["func"](
            action=self.DELIVER,
            delivery_spec=json.dumps({
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info"}),
            delivery_authorize=True,
            **{self.WATCH_PARAM: json.dumps(watch)})
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery-audit-watch
    delivery-audit-watch delivery-audit-watch
    delivery-audit-watch delivery audit successor:
    read-only audit over PR #506 delivery receipts, hash
    chains and expected envelopes re-derived, no sender
    called."""

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"  # noqa: E501
    AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"  # noqa: E501
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify"  # noqa: E501
    WATCH_PARAM = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    WATCH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    RECEIPT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"  # noqa: E501
    HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"  # noqa: E501
    RECEIPTS_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts"  # noqa: E501
    AUDIT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"  # noqa: E501
    AUDIT_HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"  # noqa: E501
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        # PR500 watch via the PR506 delivery class helper
        # (gallery -> ... -> PR475 audit -> PR500 watch,
        # all through public actions).
        return TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt(  # noqa: E501
            fixture_live=fixture_live)

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _audit(self, receipts, **kw):
        kwargs = dict(action=self.AUDIT,
                      **{self.RECEIPTS_KEY: receipts})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _codes(self, out):
        return [row["code"] for row in out["findings"]]

    def _rehashed(self, receipt, **changes):
        forged = json.loads(json.dumps(receipt))
        forged.update(changes)
        core = {k: v for k, v in forged.items()
                if k != self.HASH_KEY}
        forged[self.HASH_KEY] = _hash(core)
        return forged

    def test_clean_sequence_envelopes_verify_reaudit(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "ack", "ack_ref": "ack-1"},
            prior_delivery=planned[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(acked["status"], "acked")
        receipts = [planned[self.RECEIPT_KEY],
                    acked[self.RECEIPT_KEY]]
        out = self._audit(
            receipts,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertTrue(out["valid"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["receipts_checked"], 2)
        self.assertEqual(out["attempts_checked"], 1)
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        self.assertNotIn("oncall-primary", json.dumps(out))
        audit_receipt = out[self.AUDIT_KEY]
        self.assertEqual(
            audit_receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1")  # noqa: E501
        envelopes = out["expected_envelopes"]
        self.assertEqual(len(envelopes), 2)
        self.assertEqual(
            len(envelopes[1]["envelope_hashes"]), 1)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: audit_receipt,
               self.RECEIPTS_KEY: receipts},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        # Wrapper form re-audits too.
        wrapped = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: {
                self.AUDIT_KEY: audit_receipt,
                self.RECEIPTS_KEY: receipts}},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(wrapped["valid"], wrapped)
        # JSON text receipts audit identically.
        again = self._audit(json.dumps(receipts))
        self.assertEqual(again["verdict"], "clean", again)

    def test_tamper_and_rehashed_forgery_findings(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(receipt))
        tampered["status"] = "partial"
        out = self._audit([tampered])
        self.assertIn("delivery_hash_mismatch",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        self.assertFalse(out["valid"])
        # Rehashed forgery: hash passes, re-derivation bites.
        forged = self._rehashed(receipt, status="partial")
        out = self._audit([forged])
        self.assertNotIn("delivery_hash_mismatch",
                         self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))
        # Broken attempt chain, rehashed at receipt level.
        broken = json.loads(json.dumps(receipt))
        broken["attempts"][0]["prev_attempt_hash"] = \
            "0" * 64
        broken["attempts"][0]["attempt_hash"] = _hash(
            {k: v for k, v in broken["attempts"][0].items()
             if k != "attempt_hash"})
        broken["attempt_chain_hash"] = \
            broken["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(broken)])
        self.assertIn("attempt_chain_mismatch",
                      self._codes(out))
        # Unknown field + wrong kind named, never laundered.
        weird = self._rehashed(
            receipt, kind="world-elsewhere/1",
            surprise=True)
        out = self._audit([weird])
        self.assertIn("receipt_kind_mismatch",
                      self._codes(out))
        self.assertIn("unknown_field_present",
                      self._codes(out))

    def test_forged_claims_are_critical(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        receipt = fixture[self.RECEIPT_KEY]
        clean = self._audit([receipt])
        self.assertEqual(clean["verdict"], "clean", clean)
        for changes, code in (
                ({"deployed": True},
                 "deployed_claim_forged"),
                ({"published": True},
                 "published_claim_forged"),
                ({"publish_status": "published"},
                 "publish_status_claim_forged"),
                ({"live": True}, "fixture_as_live"),
                ({"fixed": True}, "ack_as_fixed_claim"),
                ({"signed": True},
                 "forged_authority_claim")):
            out = self._audit(
                [self._rehashed(receipt, **changes)])
            self.assertEqual(out["verdict"], "critical",
                             (changes, out))
            self.assertIn(code, self._codes(out), changes)
            self.assertFalse(out["deployed"])
            self.assertFalse(out["published"])

    def test_dedupe_cooldown_and_forged_exempt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(suppressed["status"], "suppressed")
        out = self._audit([acked[self.RECEIPT_KEY],
                           suppressed[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        # Same dedupe re-delivered inside cooldown without
        # suppression (rehashed) is a violation.
        forged = self._rehashed(
            acked[self.RECEIPT_KEY],
            prior_delivery_hash=
            acked[self.RECEIPT_KEY][self.HASH_KEY],
            delivery_now=3200)
        out = self._audit([acked[self.RECEIPT_KEY], forged])
        self.assertIn("dedupe_cooldown_violation",
                      self._codes(out))
        # Forged fixture_as_live claim is exempt: repeat
        # delivery inside cooldown audits clean...
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")
        out = self._audit([first[self.RECEIPT_KEY],
                           second[self.RECEIPT_KEY]])
        self.assertNotIn("dedupe_cooldown_violation",
                         self._codes(out))
        # ...and suppressing it is itself critical.
        silenced = self._rehashed(
            second[self.RECEIPT_KEY],
            status="suppressed", reason="dedupe_cooldown",
            attempts=[], attempt_chain_hash=None,
            target_statuses=[])
        out = self._audit([first[self.RECEIPT_KEY],
                           silenced])
        self.assertIn("forged_claim_suppressed",
                      self._codes(out))
        self.assertEqual(out["verdict"], "critical")

    def test_ack_nack_partial_dead_letter_completeness(self):
        watch = self._watch_receipt()
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            prior_delivery=dead[self.RECEIPT_KEY],
            delivery_now=3100)
        rung = self._deliver(
            {"kind": "tampered"}, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=partial[self.RECEIPT_KEY],
            delivery_now=3200)
        self.assertEqual(rung["status"], "rung_down")
        out = self._audit([dead[self.RECEIPT_KEY],
                           partial[self.RECEIPT_KEY],
                           rung[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        self.assertEqual(
            out["status_counts"],
            {"dead_letter": 1, "partial": 1,
             "rung_down": 1})
        # Retryable nack with no retry row: incomplete.
        flaky = {"n": 0}

        def sender(env):
            flaky["n"] += 1
            return {"status": "nack", "retryable": True}
        retried = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=3000)
        self.assertEqual(retried["status"], "dead_letter")
        truncated = json.loads(
            json.dumps(retried[self.RECEIPT_KEY]))
        truncated["attempts"] = truncated["attempts"][:1]
        truncated["attempt_chain_hash"] = \
            truncated["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(truncated)])
        self.assertIn("retry_missing", self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))

    def test_empty_secret_path_and_watch_binding(self):
        out = self._audit([])
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts_missing",  # noqa: E501
            self._codes(out))
        out = world_render(action=self.VERIFY)
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        for poison in ({"label": "token=supersecretvalue"},
                       {"label": "/etc/passwd"}):
            bad = json.loads(json.dumps(receipt))
            bad.update(poison)
            out = self._audit([bad])
            self.assertFalse(out["ok"], poison)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        # Tampered watch riding along: delivery was not
        # rung_down, so the audit names it.
        tampered_watch = json.loads(json.dumps(watch))
        tampered_watch["alert"] = True
        out = self._audit(
            [receipt],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            tampered_watch)
        self.assertIn("watch_receipt_unverifiable",
                      self._codes(out))
        # Over-cap sequence refused named, never truncated.
        out = self._audit([receipt] * 51)
        self.assertFalse(out["ok"])
        self.assertIn("exceeds", out["error"])

    def test_verify_refuses_forged_audit_receipt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        out = self._audit([acked[self.RECEIPT_KEY]])
        audit_receipt = out[self.AUDIT_KEY]
        forged = json.loads(json.dumps(audit_receipt))
        forged["deployed"] = True
        core = {k: v for k, v in forged.items()
                if k != self.AUDIT_HASH_KEY}
        forged[self.AUDIT_HASH_KEY] = _hash(core)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("deployed_claim_forged",
                      verified["findings"])
        tampered = json.loads(json.dumps(audit_receipt))
        tampered["verdict"] = "critical"
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: tampered})
        self.assertFalse(verified["valid"])
        self.assertTrue(any(
            name.endswith("hash_mismatch")
            for name in verified["findings"]), verified)

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipts")  # noqa: E501
            ["action"], self.AUDIT)
        self.assertEqual(
            parse_ask("verify gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipts")  # noqa: E501
            ["action"], self.VERIFY)
        self.assertEqual(
            parse_ask("deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")  # noqa: E501
            ["action"], self.DELIVER)
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipts")  # noqa: E501
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_max_receipts"], 50)  # noqa: E501
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        # Inapplicable params refuse named.
        out = world_render(
            action=self.DELIVER,
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertFalse(out["ok"])
        out = world_render(
            action=self.AUDIT,
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log"})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipts",  # noqa: E501
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertEqual(out["verdict"], "clean", out)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts=",  # noqa: E501
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        watch}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.AUDIT_KEY: out[self.AUDIT_KEY],
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for act in (self.AUDIT, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": act}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["deployed"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.AUDIT,
                 self.RECEIPTS_KEY: "[]"},
                {"action": self.VERIFY,
                 self.AUDIT_KEY: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name)
                 for name in ("nomorals.core",
                              "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.AUDIT, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn(self.RECEIPTS_KEY,
                      captured["parameters"])
        self.assertIn(self.AUDIT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt",  # noqa: E501
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: json.dumps(
                [acked[self.RECEIPT_KEY]])})
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(  # noqa: E501
        unittest.TestCase):
    """Delivery audit watch successor: sealed-threshold diff
    over PR #519 delivery-audit receipts, receipt-only."""

    WATCH = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch")
    VERIFY = WATCH + "_verify"
    AUDIT = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit")
    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_deliver")
    CROSS_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_receipt")
    RECEIPTS_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_receipts")
    DELIVERY_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_hash")
    AUDIT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_receipt")
    AUDIT_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_hash")
    PREV_KEY = ("previous_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_receipt")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_receipt")
    WATCH_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_hash")
    WATCH_PARAM_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_receipt")
    THR = ("audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_")

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _watch_receipt(self, fixture_live=False):
        # PR500 watch receipt via PR506 delivery class helper
        return TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt(  # noqa: E501
            fixture_live=fixture_live)

    def _cross_watch(self):
        return self._watch_receipt()

    def _deliver(self, watch, sender, now=3000,
                 prior=None, **spec):
        base = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        base.update(spec)
        out = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: watch},
            delivery_spec=base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=now,
            prior_delivery=prior)
        self.assertTrue(out["ok"], out)
        return out[self.RECEIPT_KEY]

    def _audit_receipt(self, receipts, watch=None):
        out = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: receipts,
               self.CROSS_KEY: watch})
        self.assertTrue(out["ok"], out)
        return out[self.AUDIT_KEY]

    def _clean_audit(self, watch=None):
        watch = watch or self._cross_watch()
        receipt = self._deliver(
            watch, lambda env: {"status": "ack"})
        return self._audit_receipt([receipt], watch), \
            receipt, watch

    def _watch(self, previous=None, current=None,
               receipts=None, **kw):
        kwargs = dict(
            action=self.WATCH,
            **{self.PREV_KEY: previous,
               self.AUDIT_KEY: current,
               self.RECEIPTS_KEY: receipts})
        for short, long in (
                ("label", "label"),
                ("floor", "ack_rate_floor"),
                ("drop", "ack_rate_drop"),
                ("dead", "dead_letter_growth"),
                ("severities", "finding_severities")):
            if short in kw:
                kwargs[self.THR + long] = kw.pop(short)
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(
            action=self.VERIFY,
            **{self.WATCH_PARAM_KEY: receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    @staticmethod
    def _rehash(receipt, hash_key):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != hash_key}
        receipt[hash_key] = kernel._hash(core)
        return receipt

    def test_baseline_no_change_verify_chain(self):
        audit, receipt, cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["primary_event"], "baseline")
        self.assertFalse(out["alert"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        watch = out[self.WATCH_KEY]
        self.assertEqual(
            watch["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch/1")
        self.assertEqual(out["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            out["snapshot"]["dead_letter_count"], 0)
        verified = self._verify(watch)
        self.assertTrue(verified["valid"], verified)
        rew = self._verify(
            watch,
            **{self.AUDIT_KEY: audit,
               self.THR + "label": "nightly"})
        self.assertTrue(rew["valid"], rew)
        self.assertEqual(rew["rewatch_hash"],
                         out[self.WATCH_HASH_KEY])
        chained = self._watch(previous=watch, current=audit,
                              label="nightly")
        self.assertEqual(chained["event_names"],
                         ["no_change"])
        self.assertFalse(chained["spec_changed"])
        changed = self._watch(previous=watch, current=audit,
                              label="other")
        self.assertTrue(changed["spec_changed"])
        from_audit = self._watch(previous=audit,
                                 current=audit)
        self.assertEqual(from_audit["event_names"],
                         ["no_change"])
        fresh = self._watch(
            receipts=[receipt],
            **{self.CROSS_KEY: cross})
        self.assertEqual(fresh["event_names"], ["baseline"])
        self.assertEqual(
            fresh["snapshot"][self.AUDIT_HASH_KEY],
            audit[self.AUDIT_HASH_KEY])

    def test_new_resolved_recovered_and_gating(self):
        audit, receipt, _cross = self._clean_audit()
        forged = json.loads(json.dumps(receipt))
        forged["deployed"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertEqual(bad_audit["verdict"], "critical")
        out = self._watch(previous=audit, current=bad_audit)
        self.assertIn("new_finding", out["event_names"])
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        new = [row for row in out["events"]
               if row["event"] == "new_finding"][0]
        self.assertIn(
            "deployed_claim_forged",
            [row["code"] for row in new["findings"]])
        gated = self._watch(previous=audit,
                            current=bad_audit,
                            severities=["medium"])
        self.assertEqual(gated["event_names"], ["no_change"])
        self.assertTrue(
            gated["events"][0]["below_severity_new"])
        back = self._watch(
            previous=out[self.WATCH_KEY], current=audit)
        self.assertIn("finding_resolved",
                      back["event_names"])
        self.assertIn("recovered", back["event_names"])
        self.assertTrue(back["valid"])

    def test_dead_letter_ack_rate_sealed_thresholds(self):
        cross = self._cross_watch()
        acked = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000)
        dead = self._deliver(
            cross, lambda env: {"status": "fail",
                                "retryable": True},
            now=4000, prior=acked, channel="log",
            target_ref="audit-log", max_attempts=2)
        self.assertEqual(dead["status"], "dead_letter")
        prev = self._audit_receipt([acked])
        current = self._audit_receipt([dead])
        out = self._watch(previous=prev, current=current)
        self.assertIn("dead_letter_growth",
                      out["event_names"])
        self.assertIn("ack_rate_drop", out["event_names"])
        self.assertEqual(out["primary_event"],
                         "dead_letter_growth")
        self.assertTrue(out["alert"])
        mixed = self._audit_receipt([acked, dead])
        calm = self._watch(previous=mixed, current=current,
                           dead=2, drop=0.9)
        self.assertEqual(calm["event_names"], ["no_change"],
                         calm)
        floored = self._watch(previous=mixed,
                              current=current,
                              dead=2, drop=0.9, floor=0.5)
        self.assertIn("ack_rate_drop",
                      floored["event_names"])
        drop_row = [row for row in floored["events"]
                    if row["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop_row["triggers"], ["floor"])
        for kw in ({"floor": 1.5}, {"drop": True},
                   {"dead": 0}, {"dead": 51},
                   {"severities": ["bogus"]},
                   {"severities": "critical,critical"},
                   {"label": "x" * 81}):
            refused = self._watch(current=current, **kw)
            self.assertFalse(refused["ok"], kw)

    def test_fixture_rung_down_recovered_previous(self):
        cross = self._cross_watch()
        fixture = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000,
            channel="log", target_ref="audit-log",
            fixture=True)
        forged = json.loads(json.dumps(fixture))
        forged["live"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertIn(
            "fixture_as_live",
            [row["code"] for row in bad_audit["findings"]])
        out = self._watch(current=bad_audit)
        self.assertEqual(out["primary_event"],
                         "fixture_as_live")
        self.assertEqual(out["severity"], "critical")
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        self.assertFalse(out["live"])
        clean, _receipt, _cross = self._clean_audit(cross)
        base = self._watch(current=clean)
        rung = self._watch(previous=base[self.WATCH_KEY])
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertEqual(rung["status"], "rung_down")
        self.assertFalse(rung["valid"])
        self.assertEqual(rung["snapshot"], base["snapshot"])
        verified = self._verify(rung[self.WATCH_KEY])
        self.assertTrue(verified["valid"], verified)
        back = self._watch(
            previous=rung[self.WATCH_KEY], current=clean)
        self.assertIn("recovered", back["event_names"])
        tampered = json.loads(json.dumps(clean))
        tampered["verdict"] = "critical"
        refused = self._watch(previous=tampered,
                              current=clean)
        self.assertFalse(refused["ok"])
        self.assertIn("hash verification",
                      refused["error"])
        down = self._watch(current=tampered)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertFalse(down["valid"])

    def test_secret_refusals_inapplicable(self):
        audit, receipt, _cross = self._clean_audit()
        secret = "token=" + "supersecretvalue"
        for kw in ({"previous": {"note": secret},
                    "current": audit},
                   {"current": audit, "label": secret},
                   {"current": audit,
                    "label": "/etc/passwd"}):
            refused = self._watch(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("supersecretvalue",
                             json.dumps(refused))
            self.assertNotIn("/etc/passwd",
                             json.dumps(refused))
        both = self._watch(current=audit, receipts=[receipt])
        self.assertFalse(both["ok"])
        prior = self._watch(
            current=audit, prior_delivery=receipt)
        self.assertFalse(prior["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.PREV_KEY: audit})
        self.assertFalse(refused["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])
        watch = self._watch(current=audit)[self.WATCH_KEY]
        refused = self._verify(
            watch, **{self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        audit, _receipt, _cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        watch = out[self.WATCH_KEY]
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(fixed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(
                    event_names=["recovered"]),
                 "event_names_mismatch"),
                (lambda r: r["spec"].update(label="forged"),
                 "spec_seal_mismatch"),
                (lambda r: r.update(alert=True),
                 "alert_mismatch"),
                (lambda r: r.update(surprise=True),
                 "unknown_field_present")):
            forged = json.loads(json.dumps(watch))
            mutate(forged)
            forged = self._rehash(forged,
                                  self.WATCH_HASH_KEY)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])
        forged = json.loads(json.dumps(watch))
        forged["primary_event"] = "recovered"
        verified = self._verify(forged)
        self.assertIn(self.WATCH_HASH_KEY + "_mismatch",
                      verified["findings"])
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])

    def test_wrapper_json_and_ack_rate_unknown(self):
        audit, receipt, cross = self._clean_audit()
        wrapped = self._watch(
            previous={self.AUDIT_KEY: audit},
            current=json.dumps(audit))
        self.assertEqual(wrapped["event_names"],
                         ["no_change"], wrapped)
        watch = wrapped[self.WATCH_KEY]
        verified = self._verify({self.WATCH_KEY: watch})
        self.assertTrue(verified["valid"], verified)
        planned = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: cross},
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_now=5000)
        planned_audit = self._audit_receipt(
            [planned[self.RECEIPT_KEY]])
        out = self._watch(previous=planned_audit,
                          current=planned_audit)
        self.assertEqual(out["event_names"], ["no_change"])
        self.assertIsNone(out["snapshot"]["ack_rate"])
        self.assertTrue(
            out["events"][0]["ack_rate_unknown"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])

    def test_plain_describe_register_endpoint(self):
        phrase = ("watch gallery delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.WATCH)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        self.assertEqual(
            parse_ask("watch gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery receipts")["action"], self.AUDIT)
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(self.WATCH, described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_events"],
            list(kernel
                 .AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))  # noqa: E501
        audit, _receipt, _cross = self._clean_audit()
        out = world_render(
            action="ask", text=phrase,
            **{self.AUDIT_KEY: audit})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_KEY: audit,
                    self.THR + "label": "nightly",
                    self.THR + "ack_rate_floor": 0.5,
                    self.THR + "dead_letter_growth": 2}))
        self.assertEqual(status, 200)
        watched = json.loads(payload)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertFalse(watched["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.WATCH_PARAM_KEY:
                        watched[self.WATCH_KEY],
                    self.AUDIT_KEY: audit}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for action in (self.WATCH, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["published"])
        for query in (
                {"action": self.WATCH,
                 self.PREV_KEY: "{}"},
                {"action": self.VERIFY,
                 self.WATCH_PARAM_KEY: "{}"},
                {"action": self.WATCH,
                 self.THR + "label": "nightly"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.WATCH, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (self.PREV_KEY, self.WATCH_PARAM_KEY,
                      self.THR + "label"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.WATCH,
            **{self.AUDIT_KEY: json.dumps(audit),
               self.THR + "label": "nightly"})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery successor: deliver the
    hash-verified PR534 audit-watch receipt through an
    injected sender only; tool/endpoint plan-only."""

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"  # noqa: E501
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"  # noqa: E501
    WATCH_PARAM = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    RECEIPT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"  # noqa: E501
    HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"  # noqa: E501
    H_DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"  # noqa: E501
    H_AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"  # noqa: E501
    H_WATCH = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"  # noqa: E501
    H_CROSS_KEY = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    H_RECEIPT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"  # noqa: E501
    H_RECEIPTS_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts"  # noqa: E501
    H_HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"  # noqa: E501
    H_AUDIT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"  # noqa: E501
    H_WATCH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    H_THR = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"  # noqa: E501
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        # PR500 watch via the predecessor delivery class
        # helper, then PR506 deliver -> delivery audit ->
        # PR534 watch, all through public actions.
        cross = TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt()  # noqa: E501
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered = world_render(
            action=self.H_DELIVER,
            **{self.H_CROSS_KEY: cross},
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        self.assertEqual(delivered["status"], "acked",
                         delivered)
        receipt = delivered[self.H_RECEIPT_KEY]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != self.H_HASH_KEY}
            receipt[self.H_HASH_KEY] = _hash(core)
        audit_out = world_render(
            action=self.H_AUDIT,
            **{self.H_RECEIPTS_KEY: [receipt],
               self.H_CROSS_KEY: cross})
        self.assertTrue(audit_out["ok"], audit_out)
        out = world_render(
            action=self.H_WATCH,
            **{self.H_AUDIT_KEY:
               audit_out[self.H_AUDIT_KEY],
               self.H_THR + "label": "nightly"})
        self.assertTrue(out["ok"], out)
        return out[self.H_WATCH_KEY]

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(action=self.VERIFY)
        kwargs[self.RECEIPT_KEY] = receipt
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_planned_acked_verify_cross_bound(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        self.assertTrue(planned["ok"], planned)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["reason"],
                         "not_authorized")
        self.assertEqual(
            planned["classification"]["events"],
            ["baseline"])
        self.assertNotIn("oncall-primary",
                         json.dumps(planned))
        self.assertFalse(planned["live"])
        self.assertFalse(planned["deployed"])
        self.assertFalse(planned["published"])
        seen = []
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: seen.append(env)
            or {"status": "ack", "ack_ref": "ack-1"},
            delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["ack_is_not_fixed"])
        self.assertFalse(seen[0]["deployed"])
        self.assertFalse(seen[0]["published"])
        receipt = acked[self.RECEIPT_KEY]
        self.assertEqual(
            receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")  # noqa: E501
        verified = self._verify(
            receipt, **{self.WATCH_PARAM: watch})
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        wrapped = self._verify(acked)
        self.assertTrue(wrapped["valid"], wrapped)

    def test_tampered_watch_rung_down_prior_carried(self):
        watch = self._watch_receipt()
        prior = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        calls = []
        out = self._deliver(
            tampered, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=prior, delivery_now=3100)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        self.assertEqual(
            out[self.RECEIPT_KEY]
            ["carried_prior_delivery_hash"],
            prior[self.HASH_KEY])
        self.assertTrue(
            self._verify(out[self.RECEIPT_KEY])["valid"])
        missing = self._deliver(
            None, delivery_authorize=True,
            delivery_sender=lambda e: {"status": "ack"})
        self.assertEqual(missing["status"], "rung_down")

    def test_strict_authorize_spec_secret_refusal(self):
        watch = self._watch_receipt()
        for bad in ("yes", 1, []):
            self.assertFalse(self._deliver(
                watch, delivery_authorize=bad)["ok"], bad)
        out = self._deliver(
            watch, delivery_spec={
                "channel": "smoke-signal",
                "target_ref": "oncall-primary"})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        secret = "token=supersecretvalue"
        for spec in ({"channel": "log",
                      "target_ref": secret},
                     {"channel": "log",
                      "target_ref": "audit-log",
                      "label": secret},
                     {"channel": "log",
                      "target_ref": "/etc/passwd"}):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"], spec)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        forged = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        forged = json.loads(json.dumps(forged))
        forged["status"] = "acked"
        out = self._deliver(watch, prior_delivery=forged)
        self.assertFalse(out["ok"])
        self.assertIn("hash verification", out["error"])

    def test_severity_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        calls = []
        gated = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            delivery_spec={**self.SPEC,
                           "min_severity": "high"},
            delivery_now=3000)
        self.assertEqual(gated["status"], "suppressed")
        self.assertEqual(gated["reason"],
                         "below_min_severity")
        self.assertEqual(calls, [])
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        again = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(again["status"], "suppressed")
        self.assertEqual(again["reason"],
                         "dedupe_cooldown")
        self.assertEqual(calls, [])
        later = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(later["status"], "acked")
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        self.assertEqual(first["status"], "acked",
                         first)
        self.assertTrue(
            first[self.RECEIPT_KEY]
            ["forged_dedupe_exempt"])
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")

    def test_retry_partial_dead_letter_fixture(self):
        watch = self._watch_receipt()
        no_sender = self._deliver(
            watch, delivery_authorize=True,
            delivery_now=3000)
        self.assertEqual(no_sender["status"], "rung_down")
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected")
        attempts = {"n": 0}

        def flaky(env):
            attempts["n"] += 1
            if attempts["n"] < 3:
                return {"status": "nack",
                        "retryable": True}
            return {"status": "ack"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(acked["attempts"]), 3)
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        self.assertEqual(dead["status"], "dead_letter")
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            delivery_now=3000)
        self.assertEqual(partial["status"], "partial")
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        self.assertEqual(fixture["status"], "acked")
        self.assertEqual(fixture["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(fixture["fixture"])
        self.assertFalse(fixture["live"])
        for out in (acked, dead, partial, fixture):
            self.assertTrue(self._verify(
                out[self.RECEIPT_KEY])["valid"], out)

    def test_verify_forgery_plain_register_endpoint(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(live=True),
                lambda r: r.update(fixed=True),
                lambda r: r["attempts"][0].update(
                    outcome="nacked"),
                lambda r: r["spec"].update(
                    min_severity="critical")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != self.HASH_KEY}
            forged[self.HASH_KEY] = _hash(core)
            self.assertFalse(
                self._verify(forged)["valid"], forged)
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        self.assertFalse(self._verify(
            receipt, **{self.WATCH_PARAM: tampered}
        )["valid"])
        # Plain words: longest phrase wins, shorter
        # predecessor phrases still route to themselves.
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.DELIVER)
        self.assertEqual(parse_ask(
            "verify gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            self.VERIFY)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.DELIVER)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.H_DELIVER)
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",  # noqa: E501
            described["contracts"])  # noqa: E501
        self.assertEqual(
            described["caps"]["delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_channels"],  # noqa: E501
            ["webhook", "email", "chat", "log", "pager"])
        out = world_render(
            action=self.H_WATCH,
            **{self.RECEIPT_KEY: {}})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",  # noqa: E501
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "min_severity": "info"},
            **{self.WATCH_PARAM: watch})
        self.assertEqual(out["status"], "planned")
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.RECEIPT_KEY + "=", endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.DELIVER,
                self.WATCH_PARAM: watch,
                "delivery_spec": {
                    "channel": "log",
                    "target_ref": "audit-log",
                    "min_severity": "info"},
                "delivery_authorize": True}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "no_sender_injected")
        self.assertFalse(out["published"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.VERIFY,
                self.RECEIPT_KEY: out[self.RECEIPT_KEY],
                self.WATCH_PARAM: watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("GET", {"action": self.VERIFY}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in ({"action": self.DELIVER},
                      {"action": self.VERIFY,
                       self.RECEIPT_KEY: "{}"},
                      {"action": self.DELIVER,
                       self.WATCH_PARAM: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch,
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.DELIVER, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        self.assertIn(self.RECEIPT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
            captured["metadata"]["graph"]["outputs"])  # noqa: E501
        out = captured["func"](
            action=self.DELIVER,
            delivery_spec=json.dumps({
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info"}),
            delivery_authorize=True,
            **{self.WATCH_PARAM: json.dumps(watch)})
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["published"])
class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery-audit-watch delivery-audit-watch
    delivery-audit-watch delivery-audit-watch
    delivery-audit-watch delivery audit successor:
    read-only audit over PR #544 delivery receipts, hash
    chains and expected envelopes re-derived, no sender
    called."""

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"  # noqa: E501
    AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"  # noqa: E501
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify"  # noqa: E501
    WATCH_PARAM = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    WATCH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    RECEIPT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"  # noqa: E501
    HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"  # noqa: E501
    RECEIPTS_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts"  # noqa: E501
    AUDIT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"  # noqa: E501
    AUDIT_HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"  # noqa: E501
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        # PR534 watch via the PR544 delivery class helper
        # (gallery -> ... -> PR519 audit -> PR534 watch,
        # all through public actions).
        return TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt(  # noqa: E501
            fixture_live=fixture_live)

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _audit(self, receipts, **kw):
        kwargs = dict(action=self.AUDIT,
                      **{self.RECEIPTS_KEY: receipts})
        kwargs.update(kw)
        return world_render(**kwargs)

    def _codes(self, out):
        return [row["code"] for row in out["findings"]]

    def _rehashed(self, receipt, **changes):
        forged = json.loads(json.dumps(receipt))
        forged.update(changes)
        core = {k: v for k, v in forged.items()
                if k != self.HASH_KEY}
        forged[self.HASH_KEY] = _hash(core)
        return forged

    def test_clean_sequence_envelopes_verify_reaudit(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "ack", "ack_ref": "ack-1"},
            prior_delivery=planned[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(acked["status"], "acked")
        receipts = [planned[self.RECEIPT_KEY],
                    acked[self.RECEIPT_KEY]]
        out = self._audit(
            receipts,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertTrue(out["valid"])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["receipts_checked"], 2)
        self.assertEqual(out["attempts_checked"], 1)
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        self.assertNotIn("oncall-primary", json.dumps(out))
        audit_receipt = out[self.AUDIT_KEY]
        self.assertEqual(
            audit_receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit/1")  # noqa: E501
        envelopes = out["expected_envelopes"]
        self.assertEqual(len(envelopes), 2)
        self.assertEqual(
            len(envelopes[1]["envelope_hashes"]), 1)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: audit_receipt,
               self.RECEIPTS_KEY: receipts},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        # Wrapper form re-audits too.
        wrapped = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: {
                self.AUDIT_KEY: audit_receipt,
                self.RECEIPTS_KEY: receipts}},
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            watch)
        self.assertTrue(wrapped["valid"], wrapped)
        # JSON text receipts audit identically.
        again = self._audit(json.dumps(receipts))
        self.assertEqual(again["verdict"], "clean", again)

    def test_tamper_and_rehashed_forgery_findings(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(receipt))
        tampered["status"] = "partial"
        out = self._audit([tampered])
        self.assertIn("delivery_hash_mismatch",
                      self._codes(out))
        self.assertEqual(out["verdict"], "failed")
        self.assertFalse(out["valid"])
        # Rehashed forgery: hash passes, re-derivation bites.
        forged = self._rehashed(receipt, status="partial")
        out = self._audit([forged])
        self.assertNotIn("delivery_hash_mismatch",
                         self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))
        # Broken attempt chain, rehashed at receipt level.
        broken = json.loads(json.dumps(receipt))
        broken["attempts"][0]["prev_attempt_hash"] = \
            "0" * 64
        broken["attempts"][0]["attempt_hash"] = _hash(
            {k: v for k, v in broken["attempts"][0].items()
             if k != "attempt_hash"})
        broken["attempt_chain_hash"] = \
            broken["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(broken)])
        self.assertIn("attempt_chain_mismatch",
                      self._codes(out))
        # Unknown field + wrong kind named, never laundered.
        weird = self._rehashed(
            receipt, kind="world-elsewhere/1",
            surprise=True)
        out = self._audit([weird])
        self.assertIn("receipt_kind_mismatch",
                      self._codes(out))
        self.assertIn("unknown_field_present",
                      self._codes(out))

    def test_forged_claims_are_critical(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        receipt = fixture[self.RECEIPT_KEY]
        clean = self._audit([receipt])
        self.assertEqual(clean["verdict"], "clean", clean)
        for changes, code in (
                ({"deployed": True},
                 "deployed_claim_forged"),
                ({"published": True},
                 "published_claim_forged"),
                ({"publish_status": "published"},
                 "publish_status_claim_forged"),
                ({"live": True}, "fixture_as_live"),
                ({"fixed": True}, "ack_as_fixed_claim"),
                ({"signed": True},
                 "forged_authority_claim")):
            out = self._audit(
                [self._rehashed(receipt, **changes)])
            self.assertEqual(out["verdict"], "critical",
                             (changes, out))
            self.assertIn(code, self._codes(out), changes)
            self.assertFalse(out["deployed"])
            self.assertFalse(out["published"])

    def test_dedupe_cooldown_and_forged_exempt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        suppressed = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(suppressed["status"], "suppressed")
        out = self._audit([acked[self.RECEIPT_KEY],
                           suppressed[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        # Same dedupe re-delivered inside cooldown without
        # suppression (rehashed) is a violation.
        forged = self._rehashed(
            acked[self.RECEIPT_KEY],
            prior_delivery_hash=
            acked[self.RECEIPT_KEY][self.HASH_KEY],
            delivery_now=3200)
        out = self._audit([acked[self.RECEIPT_KEY], forged])
        self.assertIn("dedupe_cooldown_violation",
                      self._codes(out))
        # Forged fixture_as_live claim is exempt: repeat
        # delivery inside cooldown audits clean...
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")
        out = self._audit([first[self.RECEIPT_KEY],
                           second[self.RECEIPT_KEY]])
        self.assertNotIn("dedupe_cooldown_violation",
                         self._codes(out))
        # ...and suppressing it is itself critical.
        silenced = self._rehashed(
            second[self.RECEIPT_KEY],
            status="suppressed", reason="dedupe_cooldown",
            attempts=[], attempt_chain_hash=None,
            target_statuses=[])
        out = self._audit([first[self.RECEIPT_KEY],
                           silenced])
        self.assertIn("forged_claim_suppressed",
                      self._codes(out))
        self.assertEqual(out["verdict"], "critical")

    def test_ack_nack_partial_dead_letter_completeness(self):
        watch = self._watch_receipt()
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            prior_delivery=dead[self.RECEIPT_KEY],
            delivery_now=3100)
        rung = self._deliver(
            {"kind": "tampered"}, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=partial[self.RECEIPT_KEY],
            delivery_now=3200)
        self.assertEqual(rung["status"], "rung_down")
        out = self._audit([dead[self.RECEIPT_KEY],
                           partial[self.RECEIPT_KEY],
                           rung[self.RECEIPT_KEY]])
        self.assertEqual(out["verdict"], "clean", out)
        self.assertEqual(
            out["status_counts"],
            {"dead_letter": 1, "partial": 1,
             "rung_down": 1})
        # Retryable nack with no retry row: incomplete.
        flaky = {"n": 0}

        def sender(env):
            flaky["n"] += 1
            return {"status": "nack", "retryable": True}
        retried = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=sender, delivery_now=3000)
        self.assertEqual(retried["status"], "dead_letter")
        truncated = json.loads(
            json.dumps(retried[self.RECEIPT_KEY]))
        truncated["attempts"] = truncated["attempts"][:1]
        truncated["attempt_chain_hash"] = \
            truncated["attempts"][0]["attempt_hash"]
        out = self._audit([self._rehashed(truncated)])
        self.assertIn("retry_missing", self._codes(out))
        self.assertIn("status_inconsistent",
                      self._codes(out))

    def test_empty_secret_path_and_watch_binding(self):
        out = self._audit([])
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipts_"
            "missing",  # noqa: E501
            self._codes(out))
        out = world_render(action=self.VERIFY)
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["valid"])
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        for poison in ({"label": "token=supersecretvalue"},
                       {"label": "/etc/passwd"}):
            bad = json.loads(json.dumps(receipt))
            bad.update(poison)
            out = self._audit([bad])
            self.assertFalse(out["ok"], poison)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        # Tampered watch riding along: delivery was not
        # rung_down, so the audit names it.
        tampered_watch = json.loads(json.dumps(watch))
        tampered_watch["alert"] = True
        out = self._audit(
            [receipt],
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt=  # noqa: E501
            tampered_watch)
        self.assertIn("watch_receipt_unverifiable",
                      self._codes(out))
        # Over-cap sequence refused named, never truncated.
        out = self._audit([receipt] * 51)
        self.assertFalse(out["ok"])
        self.assertIn("exceeds", out["error"])

    def test_verify_refuses_forged_audit_receipt(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        out = self._audit([acked[self.RECEIPT_KEY]])
        audit_receipt = out[self.AUDIT_KEY]
        forged = json.loads(json.dumps(audit_receipt))
        forged["deployed"] = True
        core = {k: v for k, v in forged.items()
                if k != self.AUDIT_HASH_KEY}
        forged[self.AUDIT_HASH_KEY] = _hash(core)
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("deployed_claim_forged",
                      verified["findings"])
        tampered = json.loads(json.dumps(audit_receipt))
        tampered["verdict"] = "critical"
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_KEY: tampered})
        self.assertFalse(verified["valid"])
        self.assertTrue(any(
            name.endswith("hash_mismatch")
            for name in verified["findings"]), verified)

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "receipts")  # noqa: E501
            ["action"], self.AUDIT)
        self.assertEqual(
            parse_ask("verify gallery delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery receipts")  # noqa: E501
            ["action"], self.VERIFY)
        self.assertEqual(
            parse_ask("deliver gallery delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery audit watch delivery audit watch "
                      "delivery audit watch delivery audit watch")  # noqa: E501
            ["action"], self.DELIVER)
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery receipts")  # noqa: E501
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")  # noqa: E501
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit",  # noqa: E501
            described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_max_receipts"], 50)  # noqa: E501
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        # Inapplicable params refuse named.
        out = world_render(
            action=self.DELIVER,
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertFalse(out["ok"])
        out = world_render(
            action=self.AUDIT,
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log"})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="audit gallery delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "audit watch delivery audit watch delivery "
                 "receipts",  # noqa: E501
            **{self.RECEIPTS_KEY:
               [acked[self.RECEIPT_KEY]]})
        self.assertEqual(out["verdict"], "clean", out)
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipts=",  # noqa: E501
            endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        watch}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.AUDIT_KEY: out[self.AUDIT_KEY],
                    self.RECEIPTS_KEY:
                        [acked[self.RECEIPT_KEY]],
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_receipt":  # noqa: E501
                        watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for act in (self.AUDIT, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": act}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["valid"])
            self.assertFalse(pure["deployed"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.AUDIT,
                 self.RECEIPTS_KEY: "[]"},
                {"action": self.VERIFY,
                 self.AUDIT_KEY: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name)
                 for name in ("nomorals.core",
                              "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.AUDIT, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn(self.RECEIPTS_KEY,
                      captured["parameters"])
        self.assertIn(self.AUDIT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_receipt",  # noqa: E501
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: json.dumps(
                [acked[self.RECEIPT_KEY]])})
        self.assertEqual(out["verdict"], "clean", out)
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(  # noqa: E501
        unittest.TestCase):
    """Delivery audit watch successor: sealed-threshold diff
    over PR #549 delivery-audit receipts, receipt-only."""

    WATCH = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch")
    VERIFY = WATCH + "_verify"
    AUDIT = ("gallery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit")
    DELIVER = ("gallery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_watch_"
               "deliver")
    CROSS_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_delivery_"
                 "audit_watch_delivery_audit_watch_receipt")
    RECEIPT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_receipt")
    RECEIPTS_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_receipts")
    DELIVERY_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_hash")
    AUDIT_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_receipt")
    AUDIT_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_hash")
    PREV_KEY = ("previous_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_receipt")
    WATCH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "delivery_audit_watch_delivery_audit_watch_"
                 "receipt")
    WATCH_HASH_KEY = ("delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch_"
                      "hash")
    WATCH_PARAM_KEY = ("audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_delivery_audit_watch_delivery_"
                       "audit_watch_receipt")
    THR = ("audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_delivery_audit_watch_delivery_"
           "audit_watch_")

    def _gallery(self):
        out = world_render(
            action="gallery", scene=BALL_SCENE,
            frame_count=6, stride=20, fps=6,
            pixel_width=96, pixel_height=72,
            thumbnail_width=48, thumbnail_height=36,
            gallery_formats=["gif", "avi"],
            publish_title="drop gallery")
        self.assertTrue(out["ok"], out)
        return out

    def _watch_receipt(self, fixture_live=False):
        # PR534 watch receipt via PR544 delivery class helper
        return TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt(  # noqa: E501
            fixture_live=fixture_live)

    def _cross_watch(self):
        return self._watch_receipt()

    def _deliver(self, watch, sender, now=3000,
                 prior=None, **spec):
        base = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        base.update(spec)
        out = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: watch},
            delivery_spec=base, delivery_authorize=True,
            delivery_sender=sender, delivery_now=now,
            prior_delivery=prior)
        self.assertTrue(out["ok"], out)
        return out[self.RECEIPT_KEY]

    def _audit_receipt(self, receipts, watch=None):
        out = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: receipts,
               self.CROSS_KEY: watch})
        self.assertTrue(out["ok"], out)
        return out[self.AUDIT_KEY]

    def _clean_audit(self, watch=None):
        watch = watch or self._cross_watch()
        receipt = self._deliver(
            watch, lambda env: {"status": "ack"})
        return self._audit_receipt([receipt], watch), \
            receipt, watch

    def _watch(self, previous=None, current=None,
               receipts=None, **kw):
        kwargs = dict(
            action=self.WATCH,
            **{self.PREV_KEY: previous,
               self.AUDIT_KEY: current,
               self.RECEIPTS_KEY: receipts})
        for short, long in (
                ("label", "label"),
                ("floor", "ack_rate_floor"),
                ("drop", "ack_rate_drop"),
                ("dead", "dead_letter_growth"),
                ("severities", "finding_severities")):
            if short in kw:
                kwargs[self.THR + long] = kw.pop(short)
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(
            action=self.VERIFY,
            **{self.WATCH_PARAM_KEY: receipt})
        kwargs.update(kw)
        return world_render(**kwargs)

    @staticmethod
    def _rehash(receipt, hash_key):
        receipt = json.loads(json.dumps(receipt))
        core = {k: v for k, v in receipt.items()
                if k != hash_key}
        receipt[hash_key] = kernel._hash(core)
        return receipt

    def test_baseline_no_change_verify_chain(self):
        audit, receipt, cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(out["primary_event"], "baseline")
        self.assertFalse(out["alert"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["live"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])
        watch = out[self.WATCH_KEY]
        self.assertEqual(
            watch["kind"],
            "world-gallery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch-delivery-audit-"
            "watch-delivery-audit-watch/1")
        self.assertEqual(out["snapshot"]["ack_rate"], 1.0)
        self.assertEqual(
            out["snapshot"]["dead_letter_count"], 0)
        verified = self._verify(watch)
        self.assertTrue(verified["valid"], verified)
        rew = self._verify(
            watch,
            **{self.AUDIT_KEY: audit,
               self.THR + "label": "nightly"})
        self.assertTrue(rew["valid"], rew)
        self.assertEqual(rew["rewatch_hash"],
                         out[self.WATCH_HASH_KEY])
        chained = self._watch(previous=watch, current=audit,
                              label="nightly")
        self.assertEqual(chained["event_names"],
                         ["no_change"])
        self.assertFalse(chained["spec_changed"])
        changed = self._watch(previous=watch, current=audit,
                              label="other")
        self.assertTrue(changed["spec_changed"])
        from_audit = self._watch(previous=audit,
                                 current=audit)
        self.assertEqual(from_audit["event_names"],
                         ["no_change"])
        fresh = self._watch(
            receipts=[receipt],
            **{self.CROSS_KEY: cross})
        self.assertEqual(fresh["event_names"], ["baseline"])
        self.assertEqual(
            fresh["snapshot"][self.AUDIT_HASH_KEY],
            audit[self.AUDIT_HASH_KEY])

    def test_new_resolved_recovered_and_gating(self):
        audit, receipt, _cross = self._clean_audit()
        forged = json.loads(json.dumps(receipt))
        forged["deployed"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertEqual(bad_audit["verdict"], "critical")
        out = self._watch(previous=audit, current=bad_audit)
        self.assertIn("new_finding", out["event_names"])
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        new = [row for row in out["events"]
               if row["event"] == "new_finding"][0]
        self.assertIn(
            "deployed_claim_forged",
            [row["code"] for row in new["findings"]])
        gated = self._watch(previous=audit,
                            current=bad_audit,
                            severities=["medium"])
        self.assertEqual(gated["event_names"], ["no_change"])
        self.assertTrue(
            gated["events"][0]["below_severity_new"])
        back = self._watch(
            previous=out[self.WATCH_KEY], current=audit)
        self.assertIn("finding_resolved",
                      back["event_names"])
        self.assertIn("recovered", back["event_names"])
        self.assertTrue(back["valid"])

    def test_dead_letter_ack_rate_sealed_thresholds(self):
        cross = self._cross_watch()
        acked = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000)
        dead = self._deliver(
            cross, lambda env: {"status": "fail",
                                "retryable": True},
            now=4000, prior=acked, channel="log",
            target_ref="audit-log", max_attempts=2)
        self.assertEqual(dead["status"], "dead_letter")
        prev = self._audit_receipt([acked])
        current = self._audit_receipt([dead])
        out = self._watch(previous=prev, current=current)
        self.assertIn("dead_letter_growth",
                      out["event_names"])
        self.assertIn("ack_rate_drop", out["event_names"])
        self.assertEqual(out["primary_event"],
                         "dead_letter_growth")
        self.assertTrue(out["alert"])
        mixed = self._audit_receipt([acked, dead])
        calm = self._watch(previous=mixed, current=current,
                           dead=2, drop=0.9)
        self.assertEqual(calm["event_names"], ["no_change"],
                         calm)
        floored = self._watch(previous=mixed,
                              current=current,
                              dead=2, drop=0.9, floor=0.5)
        self.assertIn("ack_rate_drop",
                      floored["event_names"])
        drop_row = [row for row in floored["events"]
                    if row["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop_row["triggers"], ["floor"])
        for kw in ({"floor": 1.5}, {"drop": True},
                   {"dead": 0}, {"dead": 51},
                   {"severities": ["bogus"]},
                   {"severities": "critical,critical"},
                   {"label": "x" * 81}):
            refused = self._watch(current=current, **kw)
            self.assertFalse(refused["ok"], kw)

    def test_fixture_rung_down_recovered_previous(self):
        cross = self._cross_watch()
        fixture = self._deliver(
            cross, lambda env: {"status": "ack"}, now=3000,
            channel="log", target_ref="audit-log",
            fixture=True)
        forged = json.loads(json.dumps(fixture))
        forged["live"] = True
        forged = self._rehash(forged,
                              self.DELIVERY_HASH_KEY)
        bad_audit = self._audit_receipt([forged])
        self.assertIn(
            "fixture_as_live",
            [row["code"] for row in bad_audit["findings"]])
        out = self._watch(current=bad_audit)
        self.assertEqual(out["primary_event"],
                         "fixture_as_live")
        self.assertEqual(out["severity"], "critical")
        self.assertTrue(out["alert"])
        self.assertFalse(out["valid"])
        self.assertFalse(out["live"])
        clean, _receipt, _cross = self._clean_audit(cross)
        base = self._watch(current=clean)
        rung = self._watch(previous=base[self.WATCH_KEY])
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertEqual(rung["status"], "rung_down")
        self.assertFalse(rung["valid"])
        self.assertEqual(rung["snapshot"], base["snapshot"])
        verified = self._verify(rung[self.WATCH_KEY])
        self.assertTrue(verified["valid"], verified)
        back = self._watch(
            previous=rung[self.WATCH_KEY], current=clean)
        self.assertIn("recovered", back["event_names"])
        tampered = json.loads(json.dumps(clean))
        tampered["verdict"] = "critical"
        refused = self._watch(previous=tampered,
                              current=clean)
        self.assertFalse(refused["ok"])
        self.assertIn("hash verification",
                      refused["error"])
        down = self._watch(current=tampered)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertFalse(down["valid"])

    def test_secret_refusals_inapplicable(self):
        audit, receipt, _cross = self._clean_audit()
        secret = "token=" + "supersecretvalue"
        for kw in ({"previous": {"note": secret},
                    "current": audit},
                   {"current": audit, "label": secret},
                   {"current": audit,
                    "label": "/etc/passwd"}):
            refused = self._watch(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("supersecretvalue",
                             json.dumps(refused))
            self.assertNotIn("/etc/passwd",
                             json.dumps(refused))
        both = self._watch(current=audit, receipts=[receipt])
        self.assertFalse(both["ok"])
        prior = self._watch(
            current=audit, prior_delivery=receipt)
        self.assertFalse(prior["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.PREV_KEY: audit})
        self.assertFalse(refused["ok"])
        refused = world_render(
            action=self.AUDIT,
            **{self.RECEIPTS_KEY: [receipt],
               self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])
        watch = self._watch(current=audit)[self.WATCH_KEY]
        refused = self._verify(
            watch, **{self.THR + "label": "nightly"})
        self.assertFalse(refused["ok"])

    def test_verify_rederives_and_refuses_forgery(self):
        audit, _receipt, _cross = self._clean_audit()
        out = self._watch(current=audit, label="nightly")
        watch = out[self.WATCH_KEY]
        for mutate, finding in (
                (lambda r: r.update(deployed=True),
                 "deployed_claim_forged"),
                (lambda r: r.update(published=True),
                 "published_claim_forged"),
                (lambda r: r.update(live=True),
                 "live_claim_forged"),
                (lambda r: r.update(signed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(fixed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(
                    event_names=["recovered"]),
                 "event_names_mismatch"),
                (lambda r: r["spec"].update(label="forged"),
                 "spec_seal_mismatch"),
                (lambda r: r.update(alert=True),
                 "alert_mismatch"),
                (lambda r: r.update(surprise=True),
                 "unknown_field_present")):
            forged = json.loads(json.dumps(watch))
            mutate(forged)
            forged = self._rehash(forged,
                                  self.WATCH_HASH_KEY)
            verified = self._verify(forged)
            self.assertFalse(verified["valid"], finding)
            self.assertIn(finding, verified["findings"])
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])
        forged = json.loads(json.dumps(watch))
        forged["primary_event"] = "recovered"
        verified = self._verify(forged)
        self.assertIn(self.WATCH_HASH_KEY + "_mismatch",
                      verified["findings"])
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])

    def test_wrapper_json_and_ack_rate_unknown(self):
        audit, receipt, cross = self._clean_audit()
        wrapped = self._watch(
            previous={self.AUDIT_KEY: audit},
            current=json.dumps(audit))
        self.assertEqual(wrapped["event_names"],
                         ["no_change"], wrapped)
        watch = wrapped[self.WATCH_KEY]
        verified = self._verify({self.WATCH_KEY: watch})
        self.assertTrue(verified["valid"], verified)
        planned = world_render(
            action=self.DELIVER,
            **{self.CROSS_KEY: cross},
            delivery_spec={"channel": "pager",
                           "target_ref": "oncall-primary",
                           "label": "audit watch",
                           "min_severity": "info"},
            delivery_now=5000)
        planned_audit = self._audit_receipt(
            [planned[self.RECEIPT_KEY]])
        out = self._watch(previous=planned_audit,
                          current=planned_audit)
        self.assertEqual(out["event_names"], ["no_change"])
        self.assertIsNone(out["snapshot"]["ack_rate"])
        self.assertTrue(
            out["events"][0]["ack_rate_unknown"])
        self.assertTrue(out["valid"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])

    def test_plain_describe_register_endpoint(self):
        phrase = ("watch gallery delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit watch delivery audit watch delivery "
                  "audit")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.WATCH)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        self.assertEqual(
            parse_ask("watch gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "audit watch delivery audit watch delivery "
                      "receipts")["action"], self.AUDIT)
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(self.WATCH, described["contracts"])
        self.assertEqual(
            described["caps"][
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch_"
                "events"],
            list(kernel
                 .AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))  # noqa: E501
        audit, _receipt, _cross = self._clean_audit()
        out = world_render(
            action="ask", text=phrase,
            **{self.AUDIT_KEY: audit})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_KEY: audit,
                    self.THR + "label": "nightly",
                    self.THR + "ack_rate_floor": 0.5,
                    self.THR + "dead_letter_growth": 2}))
        self.assertEqual(status, 200)
        watched = json.loads(payload)
        self.assertEqual(watched["event_names"],
                         ["baseline"])
        self.assertFalse(watched["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.WATCH_PARAM_KEY:
                        watched[self.WATCH_KEY],
                    self.AUDIT_KEY: audit}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for action in (self.WATCH, self.VERIFY):
            status, _ctype, payload = \
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action}))
            self.assertEqual(status, 200)
            pure = json.loads(payload)
            self.assertEqual(pure["status"], "rung_down")
            self.assertFalse(pure["published"])
        for query in (
                {"action": self.WATCH,
                 self.PREV_KEY: "{}"},
                {"action": self.VERIFY,
                 self.WATCH_PARAM_KEY: "{}"},
                {"action": self.WATCH,
                 self.THR + "label": "nightly"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(captured["name"], "world_render")
        for action in (self.WATCH, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        for param in (self.PREV_KEY, self.WATCH_PARAM_KEY,
                      self.THR + "label"):
            self.assertIn(param, captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        out = captured["func"](
            action=self.WATCH,
            **{self.AUDIT_KEY: json.dumps(audit),
               self.THR + "label": "nightly"})
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["published"])


class TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(  # noqa: E501
        unittest.TestCase):
    """Audit-watch delivery successor: deliver the
    hash-verified PR563 audit-watch receipt through an
    injected sender only; tool/endpoint plan-only."""

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"  # noqa: E501
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"  # noqa: E501
    WATCH_PARAM = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    RECEIPT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"  # noqa: E501
    HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"  # noqa: E501
    H_DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver"  # noqa: E501
    H_AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"  # noqa: E501
    H_WATCH = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"  # noqa: E501
    H_CROSS_KEY = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    H_RECEIPT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt"  # noqa: E501
    H_RECEIPTS_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts"  # noqa: E501
    H_HASH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"  # noqa: E501
    H_AUDIT_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"  # noqa: E501
    H_WATCH_KEY = "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"  # noqa: E501
    H_THR = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"  # noqa: E501
    SPEC = {"channel": "pager",
            "target_ref": "oncall-primary",
            "label": "audit watch",
            "min_severity": "info"}

    def _watch_receipt(self, fixture_live=False):
        # PR534 watch via the predecessor delivery class
        # helper, then PR544 deliver -> delivery audit ->
        # PR563 watch, all through public actions.
        cross = TestGalleryDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._watch_receipt()  # noqa: E501
        spec = {"channel": "pager",
                "target_ref": "oncall-primary",
                "label": "audit watch",
                "min_severity": "info"}
        if fixture_live:
            spec["fixture"] = True
        delivered = world_render(
            action=self.H_DELIVER,
            **{self.H_CROSS_KEY: cross},
            delivery_spec=spec, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        self.assertEqual(delivered["status"], "acked",
                         delivered)
        receipt = delivered[self.H_RECEIPT_KEY]
        if fixture_live:
            receipt = json.loads(json.dumps(receipt))
            receipt["live"] = True
            core = {k: v for k, v in receipt.items()
                    if k != self.H_HASH_KEY}
            receipt[self.H_HASH_KEY] = _hash(core)
        audit_out = world_render(
            action=self.H_AUDIT,
            **{self.H_RECEIPTS_KEY: [receipt],
               self.H_CROSS_KEY: cross})
        self.assertTrue(audit_out["ok"], audit_out)
        out = world_render(
            action=self.H_WATCH,
            **{self.H_AUDIT_KEY:
               audit_out[self.H_AUDIT_KEY],
               self.H_THR + "label": "nightly"})
        self.assertTrue(out["ok"], out)
        return out[self.H_WATCH_KEY]

    def _deliver(self, watch, **kw):
        kwargs = dict(action=self.DELIVER,
                      delivery_spec=dict(self.SPEC))
        kwargs[self.WATCH_PARAM] = watch
        kwargs.update(kw)
        return world_render(**kwargs)

    def _verify(self, receipt, **kw):
        kwargs = dict(action=self.VERIFY)
        kwargs[self.RECEIPT_KEY] = receipt
        kwargs.update(kw)
        return world_render(**kwargs)

    def test_planned_acked_verify_cross_bound(self):
        watch = self._watch_receipt()
        planned = self._deliver(watch, delivery_now=3000)
        self.assertTrue(planned["ok"], planned)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["reason"],
                         "not_authorized")
        self.assertEqual(
            planned["classification"]["events"],
            ["baseline"])
        self.assertNotIn("oncall-primary",
                         json.dumps(planned))
        self.assertFalse(planned["live"])
        self.assertFalse(planned["deployed"])
        self.assertFalse(planned["published"])
        seen = []
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: seen.append(env)
            or {"status": "ack", "ack_ref": "ack-1"},
            delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["ack_is_not_fixed"])
        self.assertFalse(seen[0]["deployed"])
        self.assertFalse(seen[0]["published"])
        receipt = acked[self.RECEIPT_KEY]
        self.assertEqual(
            receipt["kind"],
            "world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")  # noqa: E501
        verified = self._verify(
            receipt, **{self.WATCH_PARAM: watch})
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["findings"], [])
        wrapped = self._verify(acked)
        self.assertTrue(wrapped["valid"], wrapped)

    def test_tampered_watch_rung_down_prior_carried(self):
        watch = self._watch_receipt()
        prior = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        calls = []
        out = self._deliver(
            tampered, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=prior, delivery_now=3100)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "watch_receipt_unverifiable")
        self.assertEqual(calls, [])
        self.assertEqual(
            out[self.RECEIPT_KEY]
            ["carried_prior_delivery_hash"],
            prior[self.HASH_KEY])
        self.assertTrue(
            self._verify(out[self.RECEIPT_KEY])["valid"])
        missing = self._deliver(
            None, delivery_authorize=True,
            delivery_sender=lambda e: {"status": "ack"})
        self.assertEqual(missing["status"], "rung_down")

    def test_strict_authorize_spec_secret_refusal(self):
        watch = self._watch_receipt()
        for bad in ("yes", 1, []):
            self.assertFalse(self._deliver(
                watch, delivery_authorize=bad)["ok"], bad)
        out = self._deliver(
            watch, delivery_spec={
                "channel": "smoke-signal",
                "target_ref": "oncall-primary"})
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        secret = "token=supersecretvalue"
        for spec in ({"channel": "log",
                      "target_ref": secret},
                     {"channel": "log",
                      "target_ref": "audit-log",
                      "label": secret},
                     {"channel": "log",
                      "target_ref": "/etc/passwd"}):
            out = self._deliver(watch, delivery_spec=spec)
            self.assertFalse(out["ok"], spec)
            self.assertNotIn("supersecretvalue",
                             json.dumps(out))
            self.assertNotIn("/etc/passwd",
                             json.dumps(out))
        forged = self._deliver(
            watch, delivery_now=3000)[self.RECEIPT_KEY]
        forged = json.loads(json.dumps(forged))
        forged["status"] = "acked"
        out = self._deliver(watch, prior_delivery=forged)
        self.assertFalse(out["ok"])
        self.assertIn("hash verification", out["error"])

    def test_severity_dedupe_cooldown_forged_exempt(self):
        watch = self._watch_receipt()
        calls = []
        gated = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            delivery_spec={**self.SPEC,
                           "min_severity": "high"},
            delivery_now=3000)
        self.assertEqual(gated["status"], "suppressed")
        self.assertEqual(gated["reason"],
                         "below_min_severity")
        self.assertEqual(calls, [])
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        again = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: calls.append(env)
            or {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3100)
        self.assertEqual(again["status"], "suppressed")
        self.assertEqual(again["reason"],
                         "dedupe_cooldown")
        self.assertEqual(calls, [])
        later = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=acked[self.RECEIPT_KEY],
            delivery_now=3000 + 7200)
        self.assertEqual(later["status"], "acked")
        forged_watch = self._watch_receipt(
            fixture_live=True)
        first = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=4000)
        self.assertEqual(first["status"], "acked",
                         first)
        self.assertTrue(
            first[self.RECEIPT_KEY]
            ["forged_dedupe_exempt"])
        second = self._deliver(
            forged_watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            prior_delivery=first[self.RECEIPT_KEY],
            delivery_now=4100)
        self.assertEqual(second["status"], "acked")

    def test_retry_partial_dead_letter_fixture(self):
        watch = self._watch_receipt()
        no_sender = self._deliver(
            watch, delivery_authorize=True,
            delivery_now=3000)
        self.assertEqual(no_sender["status"], "rung_down")
        self.assertEqual(no_sender["reason"],
                         "no_sender_injected")
        attempts = {"n": 0}

        def flaky(env):
            attempts["n"] += 1
            if attempts["n"] < 3:
                return {"status": "nack",
                        "retryable": True}
            return {"status": "ack"}

        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=flaky, delivery_now=3000)
        self.assertEqual(acked["status"], "acked")
        self.assertEqual(len(acked["attempts"]), 3)
        dead = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {
                "status": "nack", "retryable": False},
            delivery_now=3000)
        self.assertEqual(dead["status"], "dead_letter")
        partial = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: (
                {"status": "ack"}
                if env["channel"] == "log"
                else {"status": "fail",
                      "retryable": False}),
            delivery_spec={"targets": [
                {"channel": "log",
                 "target_ref": "audit-log"},
                {"channel": "pager",
                 "target_ref": "oncall-primary"}],
                "label": "audit watch",
                "min_severity": "info"},
            delivery_now=3000)
        self.assertEqual(partial["status"], "partial")
        fixture = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "label": "audit watch",
                           "min_severity": "info",
                           "fixture": True},
            delivery_now=3000)
        self.assertEqual(fixture["status"], "acked")
        self.assertEqual(fixture["reason"],
                         "fixture_sender_ack_not_live")
        self.assertTrue(fixture["fixture"])
        self.assertFalse(fixture["live"])
        for out in (acked, dead, partial, fixture):
            self.assertTrue(self._verify(
                out[self.RECEIPT_KEY])["valid"], out)

    def test_verify_forgery_plain_register_endpoint(self):
        watch = self._watch_receipt()
        acked = self._deliver(
            watch, delivery_authorize=True,
            delivery_sender=lambda env: {"status": "ack"},
            delivery_now=3000)
        receipt = acked[self.RECEIPT_KEY]
        missing = self._verify(None)
        self.assertEqual(missing["status"], "rung_down")
        self.assertFalse(missing["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(live=True),
                lambda r: r.update(fixed=True),
                lambda r: r["attempts"][0].update(
                    outcome="nacked"),
                lambda r: r["spec"].update(
                    min_severity="critical")):
            forged = json.loads(json.dumps(receipt))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != self.HASH_KEY}
            forged[self.HASH_KEY] = _hash(core)
            self.assertFalse(
                self._verify(forged)["valid"], forged)
        tampered = json.loads(json.dumps(watch))
        tampered["alert"] = True
        self.assertFalse(self._verify(
            receipt, **{self.WATCH_PARAM: tampered}
        )["valid"])
        # Plain words: longest phrase wins, shorter
        # predecessor phrases still route to themselves.
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.DELIVER)
        self.assertEqual(parse_ask(
            "verify gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            self.VERIFY)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.DELIVER)
        self.assertEqual(parse_ask(
            "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.H_DELIVER)
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",  # noqa: E501
            described["contracts"])  # noqa: E501
        self.assertEqual(
            described["caps"]["delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_channels"],  # noqa: E501
            ["webhook", "email", "chat", "log", "pager"])
        out = world_render(
            action=self.H_WATCH,
            **{self.RECEIPT_KEY: {}})
        self.assertFalse(out["ok"])
        out = world_render(
            action="ask",
            text="deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",  # noqa: E501
            delivery_spec={"channel": "log",
                           "target_ref": "audit-log",
                           "min_severity": "info"},
            **{self.WATCH_PARAM: watch})
        self.assertEqual(out["status"], "planned")
        self.assertFalse(out["published"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.RECEIPT_KEY + "=", endpoint)
        from nomorals.api.devon_endpoints import (
            DevonEndpoints, HttpError)
        handler = DevonEndpoints.__new__(DevonEndpoints)

        class FakeRequest:
            def __init__(self, command, query, body=None):
                self.query = query
                self.handler = type(
                    "H", (), {"command": command})
                self._body = body or {}

            def json(self):
                return self._body

        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.DELIVER,
                self.WATCH_PARAM: watch,
                "delivery_spec": {
                    "channel": "log",
                    "target_ref": "audit-log",
                    "min_severity": "info"},
                "delivery_authorize": True}))
        self.assertEqual(status, 200)
        out = json.loads(payload)
        self.assertEqual(out["status"], "rung_down")
        self.assertEqual(out["reason"],
                         "no_sender_injected")
        self.assertFalse(out["published"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("POST", {}, {
                "action": self.VERIFY,
                self.RECEIPT_KEY: out[self.RECEIPT_KEY],
                self.WATCH_PARAM: watch}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        status, _c, payload = handler.h_devon_world_render(
            FakeRequest("GET", {"action": self.VERIFY}))
        self.assertEqual(status, 200)
        pure = json.loads(payload)
        self.assertEqual(pure["status"], "rung_down")
        self.assertFalse(pure["valid"])
        for query in ({"action": self.DELIVER},
                      {"action": self.VERIFY,
                       self.RECEIPT_KEY: "{}"},
                      {"action": self.DELIVER,
                       self.WATCH_PARAM: "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch,
                    "delivery_authorize": "yes"}))
        self.assertEqual(caught.exception.status, 400)
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        import enum
        import sys
        import types
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.DELIVER, self.VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action]
                .name, "MEM_READ")
        self.assertIn(self.RECEIPT_KEY,
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",  # noqa: E501
            captured["metadata"]["graph"]["outputs"])  # noqa: E501
        out = captured["func"](
            action=self.DELIVER,
            delivery_spec=json.dumps({
                "channel": "log",
                "target_ref": "audit-log",
                "min_severity": "info"}),
            delivery_authorize=True,
            **{self.WATCH_PARAM: json.dumps(watch)})
        self.assertEqual(out["status"], "rung_down")
        self.assertFalse(out["published"])


